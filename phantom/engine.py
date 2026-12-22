"""Phantom engine: one worker thread owns all Playwright/patchright calls
(sync API is not thread-safe across threads). Sessions are persistent
contexts (profiles/<id>) so cookies + cf_clearance survive across calls
and server restarts."""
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
  // a solved page keeps the Turnstile iframe embedded — that is NOT a challenge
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


class WorkerError(Exception):
    pass


class Worker(threading.Thread):
    """All Playwright calls execute here, serialized."""

    def __init__(self):
        super().__init__(daemon=True, name="phantom-worker")
        self.jobs = queue.Queue()
        self.ready = threading.Event()

    def run(self):
        self._loop()

    def _loop(self):
        while True:
            fn, args, res_q = self.jobs.get()
            try:
                res_q.put((True, fn(*args)))
            except Exception as e:
                res_q.put((False, e))

    def submit(self, fn, *args, timeout=180):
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
        self.lock = threading.RLock()          # serializes submit() calls
        self.sessions = {}
        self.engine_name = "playwright"
        self.max_sessions = int(self.cfg.get("max_sessions", 4))
        self.idle_secs = int(self.cfg.get("idle_close_secs", 600))
        self._bootstrap()
        if self.idle_secs > 0:
            threading.Thread(target=self._reaper, daemon=True,
                             name="phantom-reaper").start()

    def _reaper(self):
        """Close sessions idle too long — each holds a full Chrome process tree."""
        while True:
            time.sleep(60)
            now = time.time()
            for sid, s in list(self.sessions.items()):
                if now - s.get("last_used", s["created"]) > self.idle_secs:
                    try:
                        self.close_session(sid)
                    except Exception:
                        pass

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
            # patchright no-ops add_init_script by design; playwright applies it.
            self.init_scripts_ok = (name == "playwright")
            headless = bool(self.cfg.get("headless", True))
            args = list(ST.LAUNCH_ARGS)
            self._bt = self._pw.chromium
            self._browser = self._bt.launch(
                headless=headless, channel="chromium",
                args=args, ignore_default_args=ST.IGNORE_DEFAULT_ARGS)
            self.version = self._browser.version
            return self.version
        self.version = self.worker.submit(boot, timeout=120)

    # ---------------- sessions --------------------------------------------
    def _session(self, sid):
        if sid in self.sessions:
            return self.sessions[sid]
        sid = sid or ("s" + str(int(time.time() * 1000))[-8:])
        # cap concurrent chrome instances (memory!) — evict the oldest idle one
        while len(self.sessions) >= self.max_sessions:
            oldest = min(self.sessions, key=lambda k: self.sessions[k].get("last_used", 0))
            try:
                self.close_session(oldest)
            except Exception:
                self.sessions.pop(oldest, None)
        # profile dirs are engine-scoped: playwright & patchright ship different
        # chrome majors and cannot share a user-data-dir
        profile = os.path.join(PROFILES, f"{self.engine_name}-{sid}")

        def create():
            kw = ST.context_kwargs(
                self.cfg.get("stealth", {}), self.version,
                self.cfg.get("locale", "en-US"),
                self.cfg.get("timezone_id", "America/New_York"),
                self.cfg.get("viewport", {"width": 1366, "height": 768}),
                self.cfg.get("proxy", ""))
            ctx = self._bt.launch_persistent_context(
                user_data_dir=profile, headless=bool(self.cfg.get("headless", True)),
                channel="chromium", args=list(ST.LAUNCH_ARGS),
                ignore_default_args=ST.IGNORE_DEFAULT_ARGS, **kw)
            if self.init_scripts_ok:
                for s in ST.init_scripts(self.cfg.get("stealth", {})):
                    ctx.add_init_script(s)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            return {"id": sid, "ctx": ctx, "page": page,
                    "created": time.time(), "last_cf": "none"}

        s = self.worker.submit(create, timeout=120)
        s["last_used"] = time.time()
        self.sessions[sid] = s
        return s

    def session_ids(self):
        return list(self.sessions)

    def close_session(self, sid):
        s = self.sessions.pop(sid, None)
        if not s:
            return False

        def close():
            s["ctx"].close()
        self.worker.submit(close, timeout=60)
        return True

    # ---------------- low-level helpers -----------------------------------
    def _human_move(self, page, x, y, steps=None):
        steps = steps or (8 + (hash((x, y)) % 5))
        x0, y0 = 10 + (hash(x * y) % 200), 10 + (hash(y * x) % 150)
        for i in range(1, steps + 1):
            t = i / steps
            jitter = 2.0 if i < steps else 0.0
            page.mouse.move(
                x0 + (x - x0) * t + jitter,
                y0 + (y - y0) * t + jitter)
            page.wait_for_timeout(12 + (i * 7) % 23)
        page.wait_for_timeout(90 + (hash((x, y, 7)) % 120))

    def _cf_state(self, page):
        return page.evaluate(CF_STATE_JS)

    def _try_turnstile(self, page):
        """Click the Turnstile checkbox (left edge of the widget). The widget
        lives in a CLOSED shadow root on interstitial pages — invisible to DOM
        queries — so locate it via CDP DOM.getDocument with pierce=True."""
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
            # pick the first quad that looks like a real on-screen widget
            best = None
            for q in quads["quads"]:
                xs = [q[i] for i in range(0, len(q), 2)]
                ys = [q[i + 1] for i in range(0, len(q), 2)]
                w, h = max(xs) - min(xs), max(ys) - min(ys)
                if w > 50 and h > 25:
                    best = (min(xs), min(ys), max(ys))
                    break
            if not best:
                return False
            x0, y0, y1 = best
            cx, cy = x0 + 20, (y0 + y1) / 2      # checkbox zone
            try:
                cdp.detach()
            except Exception:
                pass
            self._human_move(page, cx, cy)
            # human press: down → hold → up (instant clicks read as synthetic)
            page.mouse.down()
            page.wait_for_timeout(60 + random.randint(30, 90))
            page.mouse.up()
            return True
        except Exception:
            return False

    # ---------------- public API ------------------------------------------
    def goto(self, sid, url, timeout_ms=45000, solve=True, screenshot=True):
        with self.lock:
            s = self._session(sid)

            s["last_used"] = time.time()
            sid = s["id"]

            def run():
                page = s["page"]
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
                    # let CF's passive checks run; a too-early click can reset them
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
                s["last_cf"] = cf
                title = page.title()
                final_url = page.url
                text = page.evaluate(TEXT_JS) or ""
                shot_b64 = ""
                if screenshot:
                    shot_b64 = base64.b64encode(page.screenshot()).decode()
                return {"ok": nav_ok or state == "pass", "session": sid,
                        "url": final_url, "requested": url, "title": title,
                        "cf": cf, "text_len": len(text),
                        "text": text[:4000], "screenshot_b64": shot_b64}
            return self.worker.submit(run, timeout=180)

    def act(self, sid, actions):
        with self.lock:
            s = self._session(sid)

            s["last_used"] = time.time()
            sid = s["id"]

            def run():
                page = s["page"]
                results = []
                for a in (actions or []):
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
                                page.mouse.click(float(a["x"]), float(a["y"]))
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
                            data = page.evaluate(a["js"])
                        else:
                            raise ValueError(f"unknown action type {t}")
                        results.append({"ok": True, "type": t, **({"data": data} if data is not None else {})})
                    except Exception as e:
                        results.append({"ok": False, "type": t,
                                        "error": f"{type(e).__name__}: {str(e)[:200]}"})
                        if a.get("stop_on_error"):
                            break
                return {"ok": all(r["ok"] for r in results), "session": sid,
                        "results": results}
            return self.worker.submit(run, timeout=180)

    def screenshot(self, sid, full_page=False):
        with self.lock:
            s = self._session(sid)

            s["last_used"] = time.time()
            def run():
                return base64.b64encode(
                    s["page"].screenshot(full_page=full_page)).decode()
            return self.worker.submit(run, timeout=60)

    def content(self, sid, mode="text"):
        with self.lock:
            s = self._session(sid)

            s["last_used"] = time.time()
            def run():
                if mode == "html":
                    return s["page"].content()
                return s["page"].evaluate(TEXT_JS) or ""
            return self.worker.submit(run, timeout=60)

    def cookies(self, sid):
        with self.lock:
            s = self._session(sid)

            s["last_used"] = time.time()
            def run():
                return s["ctx"].cookies()
            return self.worker.submit(run, timeout=60)

    def fingerprint(self, sid=None):
        with self.lock:
            s = self._session(sid or "fpcheck")

            def run():
                page = s["page"]
                page.goto("about:blank")
                page.wait_for_timeout(300)
                return page.evaluate(r"""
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
  out.permissionsNotifications = (navigator.permissions && navigator.permissions.query) ? "patched?" : "none";
  let gl = document.createElement("canvas").getContext("webgl");
  out.gpu = gl ? [gl.getParameter(37445), gl.getParameter(37446)] : null;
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
  try { out.audio = !!window.OfflineAudioContext; } catch (e) { out.audio = false; }
  return out;
}""")
            return self.worker.submit(run, timeout=60)

    def shutdown(self):
        with self.lock:
            for sid in list(self.sessions):
                try:
                    self.close_session(sid)
                except Exception:
                    pass

            def stop():
                self._browser.close()
            try:
                self.worker.submit(stop, timeout=30)
            except Exception:
                pass
