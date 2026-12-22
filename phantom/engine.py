"""Phantom engine v2: multi-container headless Chrome with per-container
coherent identities, per-container proxies (geo-aligned), persistent
engine-scoped profiles, layered Cloudflare + captcha handling.

One worker thread owns all Playwright calls (sync API is not thread-safe).
Containers = isolated Chrome profiles with their own fingerprint, proxy,
cookie jar and challenge history.
"""
import base64
import json
import os
import queue
import random
import shutil
import threading
import time

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES = os.path.join(PROJECT, "profiles")
SHOTS = os.path.join(PROJECT, "shots")
os.makedirs(PROFILES, exist_ok=True)
os.makedirs(SHOTS, exist_ok=True)

from . import stealth as ST
from . import identity as ID
from . import proxy as PX
from . import captcha as CAP

CF_STATE_JS = r"""
() => {
  const title = document.title || "";
  const body = document.body ? document.body.innerText.slice(0, 800) : "";
  const hay = title + " " + body;
  if (/sorry, you have been blocked|attention required|access denied/i.test(hay)) return "blocked";
  const interstitial = /just a moment|please wait|verifying you are|checking your browser|enable javascript and cookies/i.test(hay);
  const widget = !!document.querySelector(
    '#challenge-form, #challenge-running, #challenge-stage, #cf-please-wait, #cf-spinner-please-wait');
  if (interstitial || widget) return "challenge";
  if (document.querySelector('iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [class*="cf-turnstile"]'))
    return "pass-with-widget";
  return "pass";
}
"""

TEXT_JS = r"""
() => {
  const c = document.body ? document.body.cloneNode(true) : document.createElement("div");
  c.querySelectorAll("script,style,noscript,svg,link,template").forEach(e => e.remove());
  return c.innerText.replace(/\n{3,}/g, "\n\n").trim();
}
"""


class Worker(threading.Thread):
    """All Playwright calls execute here, serialized."""

    def __init__(self):
        super().__init__(daemon=True, name="phantom-worker")
        self.jobs = queue.Queue()

    def run(self):
        while True:
            fn, args, res_q = self.jobs.get()
            try:
                res_q.put((True, fn(*args)))
            except Exception as e:
                res_q.put((False, e))

    def submit(self, fn, *args, timeout=240):
        res_q = queue.Queue()
        self.jobs.put((fn, args, res_q))
        ok, val = res_q.get(timeout=timeout)
        if not ok:
            raise val
        return val


class Engine:
    def __init__(self, cfg: dict):
        self.cfg = cfg or {}
        self.worker = Worker()
        self.worker.start()
        self.lock = threading.RLock()
        self.containers = {}          # id -> container dict
        self.engine_name = "playwright"
        self.init_scripts_ok = False
        self.max_sessions = int(self.cfg.get("max_sessions", 4))
        self.idle_secs = int(self.cfg.get("idle_close_secs", 240))
        self.solver = CAP.SolverClient(self.cfg.get("captcha_solver", {}))
        self._bootstrap()
        if self.idle_secs > 0:
            threading.Thread(target=self._reaper, daemon=True,
                             name="phantom-reaper").start()

    # ---------------- bootstrap ------------------------------------------
    def _bootstrap(self):
        def boot():
            want = (self.cfg.get("engine") or "patchright").lower()
            mod, name = None, None
            if want in ("patchright", "auto"):
                try:
                    from patchright.sync_api import sync_playwright as sp
                    mod, name = sp, "patchright"
                except Exception:
                    if want == "patchright":
                        raise
            if mod is None:
                from playwright.sync_api import sync_playwright as sp
                mod, name = sp, "playwright"
            self._pw = mod().start()
            self.engine_name = name
            self.init_scripts_ok = (name == "playwright")
            self._bt = self._pw.chromium
            self._browser = self._bt.launch(
                headless=bool(self.cfg.get("headless", True)), channel="chromium",
                args=list(ST.LAUNCH_ARGS),
                ignore_default_args=ST.IGNORE_DEFAULT_ARGS)
            self.version = self._browser.version
            return self.version
        self.version = self.worker.submit(boot, timeout=180)

    def _reaper(self):
        while True:
            time.sleep(45)
            now = time.time()
            for cid, c in list(self.containers.items()):
                if now - c.get("last_used", c["created"]) > self.idle_secs:
                    try:
                        self.close_container(cid)
                    except Exception:
                        pass

    # ---------------- containers ------------------------------------------
    def container_ids(self):
        return list(self.containers)

    def create_container(self, cid=None, engine=None, proxy_str="",
                         country="", stealth_over=None, persistent=True,
                         viewport=None):
        with self.lock:
            cid = cid or ("c" + uuid4hex())
            if cid in self.containers:
                self.close_container(cid)
            while len(self.containers) >= self.max_sessions:
                oldest = min(self.containers,
                             key=lambda k: self.containers[k].get("last_used", 0))
                try:
                    self.close_container(oldest)
                except Exception:
                    self.containers.pop(oldest, None)
            eng = (engine or self.cfg.get("engine") or "patchright").lower()
            ident = ID.generate(f"{cid}|{proxy_str}|{eng}", self.version,
                                country=country, overrides=stealth_over or {})
            pr = PX.parse(proxy_str)
            container = {
                "id": cid, "engine": eng, "proxy": pr, "proxy_str": proxy_str,
                "identity": ident, "persistent": bool(persistent),
                "created": time.time(), "last_used": time.time(),
                "last_cf": "none", "last_captcha": None, "geo": None,
            }
            self._launch(container, viewport)
            self.containers[cid] = container
            # geo coherence: align identity to proxy exit country (relaunch once)
            if pr and not country:
                try:
                    geo = PX.geo_from_browser(self, cid, timeout=30)
                    container["geo"] = geo
                    if geo and geo.get("countryCode"):
                        PX.align_identity(ident, geo)
                        self._launch(container, viewport)   # relaunch with new tz/locale
                except Exception:
                    pass
            return {"ok": True, "container": cid, "engine": eng,
                    "chrome": self.version,
                    "proxy": PX.describe(proxy_str),
                    "identity": ID.summarize(ident)}

    def _launch(self, container, viewport=None):
        """(Re)launch the Chrome context for a container; replaces ctx if open."""
        old = container.get("ctx")
        if old:
            try:
                old.close()
            except Exception:
                pass
        eng = container["engine"]
        profile = os.path.join(PROFILES, f"{eng}-{container['id']}")
        ident = container["identity"]
        if not self.init_scripts_ok:
            ident = dict(ident)   # playwright-only patches get baked below
        kw = ID.context_kwargs(ident, self.version, proxy=container["proxy"])
        if viewport:
            kw["viewport"] = viewport

        def create():
            if eng == "playwright":
                ctx = self._bt.launch_persistent_context(
                    user_data_dir=profile, headless=bool(self.cfg.get("headless", True)),
                    channel="chromium", args=list(ST.LAUNCH_ARGS),
                    ignore_default_args=ST.IGNORE_DEFAULT_ARGS, **kw)
                cfg_stealth = dict(ident)
                cfg_stealth["screen"] = ident.get("screen")
                for s in ST.init_scripts(cfg_stealth):
                    ctx.add_init_script(s)
            else:
                ctx = self._bt.launch_persistent_context(
                    user_data_dir=profile, headless=bool(self.cfg.get("headless", True)),
                    channel="chromium", args=list(ST.LAUNCH_ARGS),
                    ignore_default_args=ST.IGNORE_DEFAULT_ARGS, **kw)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            container["ctx"] = ctx
            container["page"] = page
        self.worker.submit(create, timeout=240)

    def get(self, cid):
        c = self.containers.get(cid)
        if not c:
            raise KeyError(f"no container {cid!r} (have: {list(self.containers)})")
        return c

    def _touch(self, c):
        c["last_used"] = time.time()

    def close_container(self, cid):
        with self.lock:
            c = self.containers.pop(cid, None)
            if not c:
                return False

            def close():
                try:
                    c["ctx"].close()
                except Exception:
                    pass
            self.worker.submit(close, timeout=60)
            return True

    def session_ids(self):
        return self.container_ids()

    def close_session(self, cid):
        return self.close_container(cid)

    # ---------------- page helpers ----------------------------------------
    def evaluate_in(self, cid, js, timeout_ms=30000, arg=None):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                return c["page"].evaluate(js, arg) if arg is not None \
                    else c["page"].evaluate(js)
            return self.worker.submit(run, timeout=max(60, timeout_ms // 1000 + 30))

    def _human_move(self, page, x, y, steps=None):
        steps = steps or (9 + random.randrange(6))
        x0, y0 = random.uniform(30, 200), random.uniform(30, 150)
        for i in range(1, steps + 1):
            t = i / steps
            jx = 2.0 if i < steps else 0.0
            page.mouse.move(x0 + (x - x0) * t + jx,
                            y0 + (y - y0) * t + jx)
            page.wait_for_timeout(12 + (i * 7) % 23)
        page.wait_for_timeout(90 + random.randrange(120))

    def _cf_state(self, page):
        return page.evaluate(CF_STATE_JS)

    def _try_turnstile(self, page):
        """CDP-pierce the closed shadow root, click the checkbox like a human."""
        try:
            cdp = page.context.new_cdp_session(page)
            doc = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})
            target = {"nodeId": None}

            def walk(node):
                if target["nodeId"]:
                    return
                if str(node.get("nodeName", "")).upper() == "IFRAME":
                    attrs = node.get("attributes", [])
                    for i, a in enumerate(attrs):
                        if a == "src" and i + 1 < len(attrs) and \
                                "challenges.cloudflare.com" in attrs[i + 1]:
                            target["nodeId"] = node.get("nodeId")
                            return
                for ch in (node.get("children") or []):
                    walk(ch)
                for ch in (node.get("shadowRoots") or []):
                    walk(ch)
            walk(doc["root"])
            if not target["nodeId"]:
                return False
            quads = cdp.send("DOM.getContentQuads", {"nodeId": target["nodeId"]})
            if not quads.get("quads"):
                return False
            best = None
            for q in quads["quads"]:
                xs = [q[i] for i in range(0, len(q), 2)]
                ys = [q[i + 1] for i in range(0, len(q), 2)]
                if max(xs) - min(xs) > 50 and max(ys) - min(ys) > 25:
                    best = (min(xs), min(ys), max(ys))
                    break
            if not best:
                return False
            x0, y0, y1 = best
            cx, cy = x0 + 20, (y0 + y1) / 2
            try:
                cdp.detach()
            except Exception:
                pass
            self._human_move(page, cx, cy)
            page.mouse.down()
            page.wait_for_timeout(60 + random.randrange(90))
            page.mouse.up()
            return True
        except Exception:
            return False

    def _solve_captcha(self, c, page, state, deadline):
        """Layered captcha strategy cascade. Returns a report dict."""
        report = {"detected": None, "strategy": None, "solved": False,
                  "note": "", "sitekey": None}
        det = CAP.detect(page) or {}
        report["detected"] = det.get("type", "none")
        report["sitekey"] = det.get("sitekey")
        if det.get("type", "none") == "none":
            report["solved"] = True
            report["strategy"] = "none-needed"
            return report
        url = page.url
        # 1. passive — CF managed challenges often resolve alone
        if det["type"] == "turnstile" and state == "challenge":
            waited = 0
            while time.time() < deadline and waited < 12:
                page.wait_for_timeout(2000)
                waited += 2
                st = self._cf_state(page)
                if st in ("pass", "pass-with-widget"):
                    report.update(solved=True, strategy="passive")
                    return report
        # 2. click — checkbox widgets (CDP pierce + human press)
        for attempt in range(4):
            if time.time() > deadline:
                break
            if self._try_turnstile(page):
                report["strategy"] = "click"
                page.wait_for_timeout(3500)
                det2 = CAP.detect(page) or {}
                st = self._cf_state(page)
                if det2.get("type", "none") == "none" or st in ("pass", "pass-with-widget"):
                    report["solved"] = True
                    return report
            page.wait_for_timeout(3000)
        # 3. solver — commercial token solvers
        if self.solver.ready and det.get("sitekey") and \
                det["type"] in ("turnstile", "hcaptcha", "recaptcha-v2",
                                "recaptcha-v3", "geetest"):
            try:
                token = self.solver.solve_token(det["type"], det["sitekey"], url,
                                                c.get("proxy") or None)
                res = page.evaluate(CAP.INJECT_TOKEN_JS, token)
                report.update(strategy=f"solver:{self.solver.provider}",
                              solved=bool(res.get("filled")),
                              note=f"filled={res.get('filled')} cb={res.get('callbacks')}")
                if res.get("filled"):
                    page.wait_for_timeout(2500)
                    det3 = CAP.detect(page) or {}
                    report["solved"] = det3.get("type", "none") == "none" or \
                        self._cf_state(page) in ("pass", "pass-with-widget")
                return report
            except Exception as e:
                report["note"] = f"solver failed: {str(e)[:120]}"
        # 4. agent-in-the-loop — hand widget image to the calling agent
        shot = CAP.widget_screenshot(page)
        if shot:
            report["strategy"] = "agent"
            report["note"] = report["note"] or \
                "widget screenshot available via /captcha/current — agent answers, then /captcha/submit"
        if not report["solved"]:
            report["note"] = report["note"] or \
                ("no solver configured" if not self.solver.ready else "all strategies exhausted")
        return report

    # ---------------- public API ------------------------------------------
    def goto(self, cid, url, timeout_ms=60000, solve=True, screenshot=True):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                nav_ok = True
                try:
                    page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
                except Exception:
                    nav_ok = False
                PASS_STATES = ("pass", "pass-with-widget")
                state = self._cf_state(page)
                cf = "none" if state == "pass" else \
                     "cleared" if state == "pass-with-widget" else state
                if state == "challenge":
                    deadline = time.time() + int(self.cfg.get("cf_timeout", 45))
                    page.wait_for_timeout(5000)
                    state = self._cf_state(page)
                    last_click, clicks = 0.0, 0
                    while time.time() < deadline and state == "challenge":
                        now = time.time()
                        if clicks < 5 and now - last_click > 9:
                            if self._try_turnstile(page):
                                last_click = now
                                clicks += 1
                        page.wait_for_timeout(2500)
                        state = self._cf_state(page)
                        if state in PASS_STATES + ("blocked",):
                            break
                    cf = "cleared" if state in PASS_STATES else state
                c["last_cf"] = cf
                # captcha layer (beyond CF)
                cap_report = None
                if solve and state not in ("blocked",):
                    try:
                        cap_report = self._solve_captcha(
                            c, page, state, time.time() + int(self.cfg.get("cf_timeout", 45)))
                    except Exception as e:
                        cap_report = {"detected": "error", "solved": False,
                                      "note": str(e)[:120]}
                    c["last_captcha"] = cap_report
                title = page.title()
                final_url = page.url
                text = page.evaluate(TEXT_JS) or ""
                shot_b64 = base64.b64encode(page.screenshot()).decode() \
                    if screenshot else ""
                return {"ok": nav_ok or state in PASS_STATES, "container": c["id"],
                        "url": final_url, "requested": url, "title": title,
                        "cf": cf, "captcha": cap_report,
                        "text_len": len(text), "text": text[:4000],
                        "screenshot_b64": shot_b64}
            return self.worker.submit(run, timeout=300)

    def act(self, cid, actions):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                results = []
                for idx, a in enumerate(actions or []):
                    t = a.get("type")
                    try:
                        data = None
                        if t == "goto":
                            page.goto(a["url"], timeout=int(a.get("timeout_ms", 30000)),
                                      wait_until="domcontentloaded")
                            page.wait_for_timeout(int(a.get("settle_ms", 800)))
                        elif t == "click":
                            if "selector" in a:
                                loc = page.locator(a["selector"]).first
                                loc.wait_for(timeout=8000)
                                box = loc.bounding_box()
                                if box:
                                    self._human_move(page, box["x"] + box["width"] / 2,
                                                     box["y"] + box["height"] / 2)
                                loc.click(timeout=8000)
                            elif "text" in a:
                                loc = page.get_by_text(a["text"], exact=False).first
                                loc.click(timeout=8000)
                            elif "x" in a and "y" in a:
                                self._human_move(page, float(a["x"]), float(a["y"]))
                                page.mouse.down()
                                page.wait_for_timeout(50 + random.randrange(60))
                                page.mouse.up()
                        elif t == "type":
                            if a.get("selector"):
                                loc = page.locator(a["selector"]).first
                                loc.wait_for(timeout=8000)
                                loc.click(timeout=8000)
                            for ch in str(a["text"]):
                                page.keyboard.type(ch)
                                page.wait_for_timeout(random.randint(28, 118))
                            if a.get("press_enter"):
                                page.keyboard.press("Enter")
                        elif t == "press":
                            page.keyboard.press(a["key"])
                        elif t == "scroll":
                            page.mouse.wheel(0, int(a.get("dy", 600)))
                            page.wait_for_timeout(250)
                        elif t == "move":
                            self._human_move(page, float(a["x"]), float(a["y"]))
                        elif t == "wait":
                            page.wait_for_timeout(min(int(a.get("ms", 1000)), 15000))
                        elif t == "extract_text":
                            data = page.evaluate(TEXT_JS)
                        elif t == "extract":
                            loc = page.locator(a["selector"]).first
                            data = (loc.get_attribute(a.get("attr", ""))
                                    if a.get("attr") else loc.inner_text())
                        elif t == "screenshot":
                            data = base64.b64encode(page.screenshot(
                                full_page=bool(a.get("full_page")))).decode()
                        elif t == "url":
                            data = page.url
                        elif t == "evaluate":
                            data = page.evaluate(a["js"], a.get("arg")) \
                                if a.get("arg") is not None else page.evaluate(a["js"])
                        else:
                            raise ValueError(f"unknown action type {t}")
                        results.append({"ok": True, "type": t,
                                        **({"data": data} if data is not None else {})})
                    except Exception as e:
                        results.append({"ok": False, "type": t,
                                        "error": f"{type(e).__name__}: {str(e)[:200]}"})
                        if a.get("stop_on_error"):
                            break
                return {"ok": all(r["ok"] for r in results), "container": c["id"],
                        "results": results}
            return self.worker.submit(run, timeout=300)

    def screenshot(self, cid, mode="viewport", selector=None, rect=None):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                if mode == "full":
                    return base64.b64encode(page.screenshot(full_page=True)).decode()
                if mode == "element" and selector:
                    loc = page.locator(selector).first
                    loc.wait_for(timeout=8000)
                    return base64.b64encode(loc.screenshot()).decode()
                if mode == "region" and rect:
                    return base64.b64encode(page.screenshot(clip=rect)).decode()
                return base64.b64encode(page.screenshot()).decode()
            return self.worker.submit(run, timeout=90)

    def screenshot_region(self, cid, clip):
        return self.screenshot(cid, mode="region", rect=clip)

    def content(self, cid, mode="text"):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                if mode == "html":
                    return c["page"].content()
                return c["page"].evaluate(TEXT_JS) or ""
            return self.worker.submit(run, timeout=90)

    def cookies(self, cid):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                return c["ctx"].cookies()
            return self.worker.submit(run, timeout=60)

    def proxy_test(self, cid):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                cur = page.url
                try:
                    page.goto("https://ipwho.is/", timeout=30000,
                              wait_until="domcontentloaded")
                    body = page.evaluate("() => document.body.innerText.slice(0, 2000)")
                    try:
                        j = json.loads(body)
                        geo = {"query": j.get("ip"), "country": j.get("country"),
                               "countryCode": j.get("country_code"),
                               "timezone": (j.get("timezone") or {}).get("id"),
                               "isp": (j.get("connection") or {}).get("isp"),
                               "org": (j.get("connection") or {}).get("org"),
                               "as": (j.get("connection") or {}).get("asn"),
                               "city": j.get("city")}
                        if not geo["query"]:
                            geo = {"error": body[:120]}
                    except Exception:
                        geo = {"error": body[:120]}
                    c["geo"] = geo
                    return {"container": c["id"],
                            "proxy": PX.describe(c["proxy_str"]), "exit": geo}
                finally:
                    try:
                        if cur and cur != "about:blank":
                            page.goto(cur, timeout=20000, wait_until="domcontentloaded")
                    except Exception:
                        pass
            return self.worker.submit(run, timeout=120)

    def captcha_status(self, cid):
        with self.lock:
            c = self.get(cid)
            c["last_used"] = time.time()

            def run():
                return CAP.detect(c["page"])
            det = self.worker.submit(run, timeout=90)
            return {"container": cid, **(det or {}), "last": c.get("last_captcha")}

    def solve_captcha_now(self, cid):
        """Run the layered captcha cascade on the current page, on demand."""
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                state = self._cf_state(page)
                report = self._solve_captcha(
                    c, page, state,
                    time.time() + int(self.cfg.get("cf_timeout", 45)))
                if report.get("strategy") == "agent" and not report.get("solved"):
                    shot = CAP.widget_screenshot(page)
                    if shot:
                        report["widget_screenshot_b64"] = shot
                c["last_captcha"] = report
                return {"container": cid, **report}
            return self.worker.submit(run, timeout=300)

    def captcha_submit(self, cid, text=None, token=None, input_selector=None):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                if token:
                    res = c["page"].evaluate(CAP.INJECT_TOKEN_JS, token)
                    return {"ok": bool(res.get("filled")), "injected": res}
                if text:
                    res = CAP.submit_text(self, cid, text, input_selector)
                    return {"ok": all(r["ok"] for r in res["results"]),
                            "results": res["results"]}
                return {"ok": False, "error": "need text or token"}
            return self.worker.submit(run, timeout=120)

    def fingerprint(self, cid=None):
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                page = c["page"]
                cur = page.url
                if cur == "about:blank" or "localhost" in cur:
                    pass
                page.goto("about:blank")
                page.wait_for_timeout(250)
                out = page.evaluate(r"""
() => {
  const out = {};
  out.webdriver = navigator.webdriver;
  out.userAgent = navigator.userAgent;
  out.platform = navigator.platform;
  out.languages = navigator.languages;
  out.plugins = navigator.plugins.length;
  out.mimeTypes = navigator.mimeTypes.length;
  out.hardwareConcurrency = navigator.hardwareConcurrency;
  out.deviceMemory = navigator.deviceMemory;
  out.hasChromeRuntime = !!(window.chrome && window.chrome.runtime && window.chrome.runtime.PlatformOs);
  out.screen = [screen.width, screen.height, screen.colorDepth];
  out.outer = [window.outerWidth, window.outerHeight];
  out.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let gl = document.createElement("canvas").getContext("webgl");
  if (gl) {
    const dbg = gl.getExtension("WEBGL_debug_renderer_info");
    out.gpu = dbg ? [gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL),
                     gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)]
                  : [gl.getParameter(37445), gl.getParameter(37446)];
  } else out.gpu = null;
  const c2 = document.createElement("canvas"); c2.width = c2.height = 64;
  const cx = c2.getContext("2d");
  cx.fillStyle = "#f60"; cx.fillRect(0, 0, 64, 64);
  cx.fillStyle = "#0af"; cx.font = "16px Arial"; cx.fillText("phantom", 4, 40);
  const h1 = c2.toDataURL();
  cx.clearRect(0, 0, 64, 64);
  cx.fillStyle = "#f60"; cx.fillRect(0, 0, 64, 64);
  cx.fillStyle = "#0af"; cx.font = "16px Arial"; cx.fillText("phantom", 4, 40);
  out.canvasStable = h1 === c2.toDataURL();
  out.canvasHash = h1.slice(-32);
  out.cdcLeftovers = Object.keys(window).filter(k => /cdc_|__\$/.test(k)).length;
  out.audio = !!window.OfflineAudioContext;
  return out;
}""")
                if cur and cur != "about:blank":
                    try:
                        page.goto(cur, timeout=20000, wait_until="domcontentloaded")
                    except Exception:
                        pass
                return out
            return self.worker.submit(run, timeout=120)

    def container_info(self, cid):
        c = self.get(cid)
        return {"container": cid, "engine": c["engine"], "chrome": self.version,
                "proxy": PX.describe(c["proxy_str"]),
                "identity": ID.summarize(c["identity"]),
                "geo": c.get("geo"), "last_cf": c.get("last_cf"),
                "last_captcha": c.get("last_captcha"),
                "created": c["created"], "idle_s": int(time.time() - c["last_used"])}

    def shutdown(self):
        with self.lock:
            for cid in list(self.containers):
                try:
                    self.close_container(cid)
                except Exception:
                    pass

            def stop():
                self._browser.close()
            try:
                self.worker.submit(stop, timeout=30)
            except Exception:
                pass


def uuid4hex():
    import uuid
    return uuid.uuid4().hex[:8]
