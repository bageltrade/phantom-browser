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
  // language-agnostic challenge markers: the Ray-ID block + challenge DOM
  // nodes appear on every CF interstitial in every locale
  const cfdom = !!document.querySelector(
    '.ray-id, [data-ray-id], #challenge-form, #challenge-running,'
    + ' #challenge-stage, #cf-please-wait, #cf-spinner-please-wait,'
    + ' #challenge-error-text, #challenge-success-text');
  const interstitial = /just a moment|please wait|verifying you are|checking your browser|enable javascript and cookies|beveiliging wordt geverifieerd|verificatie geslaagd|wachten tot/i.test(hay);
  if (interstitial || cfdom) return "challenge";
  if (document.querySelector('iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [class*="cf-turnstile"]'))
    return "pass-with-widget";
  return "pass";
}
"""

CF_REAL_WIDGET_JS = r"""
() => {
  const el = document.querySelector('.cf-turnstile, [class*="cf-turnstile"]');
  if (el) {
    const sk = (el.getAttribute && el.getAttribute("data-sitekey")) || "";
    if (!/^sim-key/.test(sk)) return true;   // sims carry sim-key-*
  }
  return !!document.querySelector('iframe[src*="challenges.cloudflare.com"]');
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
        auto = (cfg or {}).get("auto_captcha", {}) or {}
        self.auto_enabled = bool(auto.get("enabled", True))
        self.auto_rounds = max(1, int(auto.get("rounds", 2)))
        self.auto_on_act = bool(auto.get("on_act", True))
        self.auto_submit = bool(auto.get("auto_submit", True))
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
                         viewport=None, extra_args=None):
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
                "viewport": viewport, "created": time.time(),
                "last_used": time.time(),
                "last_cf": "none", "last_captcha": None, "geo": None,
                "extra_args": [str(a) for a in (extra_args or [])],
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
                    channel="chromium", args=list(ST.LAUNCH_ARGS) + list(container.get("extra_args") or []),
                    ignore_default_args=ST.IGNORE_DEFAULT_ARGS, **kw)
                cfg_stealth = dict(ident)
                cfg_stealth["screen"] = ident.get("screen")
                for s in ST.init_scripts(cfg_stealth):
                    ctx.add_init_script(s)
            else:
                ctx = self._bt.launch_persistent_context(
                    user_data_dir=profile, headless=bool(self.cfg.get("headless", True)),
                    channel="chromium", args=list(ST.LAUNCH_ARGS) + list(container.get("extra_args") or []),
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

    IFRCAME_MARKERS = {
        "turnstile": ["challenges.cloudflare.com"],
        "recaptcha-v2": ["recaptcha/api2/anchor", "recaptcha/api2/bframe", "recaptcha-sim"],
        "hcaptcha": ["hcaptcha.com/captcha", "hcaptcha-sim"],
        "geetest": ["geetest-sim"],
    }

    def _cdp_pierce_click(self, page, markers, min_w=40, min_h=20, inset_x=20):
        """CDP-pierce (closed shadow roots incl.) to find an IFRAME whose src
        contains any marker, and click inside it like a human. Returns bool."""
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
                                any(m in attrs[i + 1] for m in markers):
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
                if max(xs) - min(xs) > min_w and max(ys) - min(ys) > min_h:
                    best = (min(xs), min(ys), max(ys))
                    break
            if not best:
                return False
            x0, y0, y1 = best
            cx, cy = x0 + inset_x, (y0 + y1) / 2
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

    def _try_turnstile(self, page):
        """Cloudflare Turnstile: pierce the closed shadow root, click checkbox."""
        return self._cdp_pierce_click(page, self.IFRCAME_MARKERS["turnstile"])

    def _try_geometry_click(self, page):
        """Click the widget element itself (div overlays, simulated widgets)."""
        try:
            tgt = CAP.geometry_click_target(page)
            if not tgt:
                return False
            self._human_move(page, tgt["x"], tgt["y"])
            page.mouse.down()
            page.wait_for_timeout(50 + random.randrange(80))
            page.mouse.up()
            return True
        except Exception:
            return False

    def _try_slider(self, page):
        """GeeTest-style slider: humanized drag with overshoot and settle."""
        try:
            tgt = CAP.slider_target(page)
            if not tgt:
                return False
            x, y, dist = tgt["x"], tgt["y"], tgt["drag_px"]
            self._human_move(page, x, y)
            page.mouse.down()
            steps = random.randint(18, 30)
            overshoot = random.uniform(6, 14)
            for i in range(steps):
                f = (i + 1) / steps
                # ease-out with per-step jitter
                dx = (dist + overshoot) * (1 - (1 - f) ** 2) \
                     + random.uniform(-1.2, 1.2)
                dy = random.uniform(-1.5, 1.5)
                page.mouse.move(x + dx, y + dy)
                page.wait_for_timeout(random.randint(9, 26))
            page.wait_for_timeout(random.randint(80, 160))
            for _ in range(random.randint(3, 6)):   # settle back past target
                page.mouse.move(x + dist + random.uniform(-1, 1), y)
                page.wait_for_timeout(random.randint(20, 50))
            page.wait_for_timeout(random.randint(90, 180))
            page.mouse.up()
            return True
        except Exception:
            return False

    def _solve_math(self, page):
        """Arithmetic/text captcha: parse, compute, type, submit. Returns answer."""
        try:
            q = CAP.math_target(page)
            ans = CAP.parse_math((q or {}).get("question"))
            if ans is None:
                return None
            inp_sel = (q or {}).get("input") or "input[type='text']"
            loc = page.locator(inp_sel).first
            loc.wait_for(timeout=6000)
            loc.click(timeout=6000)
            for ch in str(ans):
                page.keyboard.type(ch)
                page.wait_for_timeout(random.randint(30, 110))
            page.keyboard.press("Enter")
            return ans
        except Exception:
            return None

    CRASH_MARKERS = ("target crashed", "target closed", "session closed",
                     "has been closed", "browser has disconnected",
                     "target page, context or browser")

    def _is_crash(self, e):
        s = str(e).lower()
        return any(m in s for m in self.CRASH_MARKERS)

    def _relaunch_container(self, c):
        """Rebuild a crashed container's Chrome context, same identity/proxy."""
        try:
            old = c.get("ctx")
            if old:
                try:
                    old.close()
                except Exception:
                    pass
        except Exception:
            pass
        c["ctx"] = None
        c["page"] = None
        self._launch(c, c.get("viewport"))
        c["relaunched"] = time.time()

    def _submit_recover(self, c, fn, timeout):
        """Run fn(page) on the worker; on browser crash relaunch and retry once."""
        def job(page=None):
            try:
                return fn(page or c["page"])
            except Exception as e:
                if self._is_crash(e):
                    self._relaunch_container(c)
                    return fn(c["page"])
                raise
        return self.worker.submit(job, timeout=timeout)

    def captcha_current(self, cid):
        """Widget-region screenshot for agent-in-the-loop solving."""
        with self.lock:
            c = self.get(cid)
            c["last_used"] = time.time()

            def run(page=None):
                shot = CAP.widget_screenshot(page or c["page"])
                det = CAP.detect(page or c["page"]) or {}
                return {"container": c["id"], "type": det.get("type", "none"),
                        "widgets": det.get("widgets", []),
                        "widget_screenshot_b64": shot}
            return self.worker.submit(run, timeout=90)

    def _cleared(self, page, before_type):
        """Verify a captcha actually cleared: widget gone, success marker, or
        (Turnstile only) a pass state from the CF state machine."""
        try:
            det = CAP.detect(page) or {}
            if det.get("type", "none") == "none":
                return True
            if CAP.token_present(page):
                return True
            if before_type == "turnstile" and page.evaluate(CF_REAL_WIDGET_JS):
                st = self._cf_state(page)
                if st in ("pass", "pass-with-widget"):
                    return True
            return CAP.page_success(page)
        except Exception:
            return False

    def _solve_captcha(self, c, page, state, deadline):
        """Layered per-type captcha cascade. Returns a report dict with an
        attempts trace: passive → click/pierce → math/slider → solver → agent."""
        report = {"detected": None, "strategy": None, "solved": False,
                  "note": "", "sitekey": None, "attempts": [], "token": False}
        det = CAP.detect(page) or {}
        kind = det.get("type", "none")
        report["detected"] = kind
        report["sitekey"] = det.get("sitekey")
        if kind == "none":
            if state == "challenge":
                # CF interstitial stuck with no widget: honest pending verdict,
                # never "none-needed" (an agent reading only this block would
                # otherwise think the page is fine)
                report.update(solved=False, strategy="cf-pending",
                              detected="cf-managed",
                              note="cloudflare interstitial active, no widget "
                                   "yet — release loop is handling it (cf verdict)")
                return report
            report["solved"] = True
            report["strategy"] = "none-needed"
            return report
        url = page.url

        def ok(strategy):
            report.update(solved=True, strategy=strategy,
                          token=bool(CAP.token_present(page)))
            return report

        def budget():
            return max(0.0, deadline - time.time())

        # ---- 1. passive settle (managed challenges often clear alone) ------
        passive_wait = {"awswaf": 20, "turnstile": 12, "recaptcha-v3": 8}.get(kind, 6)
        waited = 0
        while budget() > 0 and waited < passive_wait:
            page.wait_for_timeout(2000)
            waited += 2
            if self._cleared(page, kind):
                return ok("passive")
        report["attempts"].append(f"passive:{waited}s")

        # ---- 2. click family: CDP pierce → geometry click ------------------
        click_budget = {"turnstile": 4, "recaptcha-v2": 3, "hcaptcha": 3,
                        "geetest": 2, "image": 1, "awswaf": 1}.get(kind, 2)
        # CF resets verification if the spinner is clicked mid-verify:
        # ≥9s between turnstile clicks, 9s post-click settle. Others: brisk.
        gap = 9.0 if kind == "turnstile" else 1.5
        markers = self.IFRCAME_MARKERS.get(kind)
        for attempt in range(click_budget):
            if budget() <= gap + 1:
                break
            clicked = False
            if markers:
                clicked = self._cdp_pierce_click(page, markers)
            if not clicked:
                clicked = self._try_geometry_click(page)
            if clicked:
                report["attempts"].append(f"click#{attempt + 1}")
                page.wait_for_timeout(int(gap * 1000) + random.randrange(800))
                if self._cleared(page, kind):
                    return ok("click")
            page.wait_for_timeout(int(gap * 1000) + random.randrange(1200))

        # ---- 2b. type-specific interactive solvers -------------------------
        if kind == "image":
            ans = self._solve_math(page)
            if ans is not None:
                report["attempts"].append(f"math:{ans}")
                page.wait_for_timeout(2200)
                if self._cleared(page, kind):
                    return ok("math")
        if kind == "geetest":
            for attempt in range(2):
                if budget() <= 0:
                    break
                if self._try_slider(page):
                    report["attempts"].append(f"slider#{attempt + 1}")
                    page.wait_for_timeout(2500)
                    if self._cleared(page, kind):
                        return ok("slider")

        # ---- 3. commercial solver (2captcha / capsolver) --------------------
        if self.solver.ready and det.get("sitekey") and \
                kind in ("turnstile", "hcaptcha", "recaptcha-v2",
                         "recaptcha-v3", "geetest"):
            try:
                token = self.solver.solve_token(kind, det["sitekey"], url,
                                                c.get("proxy") or None)
                res = page.evaluate(CAP.INJECT_TOKEN_JS, token)
                report["attempts"].append(f"solver:{self.solver.provider}")
                report["note"] = f"filled={res.get('filled')} cb={res.get('callbacks')}"
                if res.get("filled"):
                    page.wait_for_timeout(2500)
                    if self._cleared(page, kind):
                        return ok(f"solver:{self.solver.provider}")
            except Exception as e:
                report["note"] = f"solver failed: {str(e)[:120]}"
        elif kind == "recaptcha-v3":
            report["note"] = ("v3 is score-based/invisible: needs solver API for a "
                              "token, or browse normally — no widget to attack")
        elif kind == "image" and not self.solver.ready:
            report["note"] = ("configure captcha_solver for OCR of image text; "
                              "arithmetic questions are auto-solved above")

        # ---- 4. agent-in-the-loop -------------------------------------------
        if kind in ("recaptcha-v2", "hcaptcha") and not CAP.challenge_region(page):
            # challenge dialog not open (expired/closed): re-click the anchor
            # checkbox so the calling agent always gets a live challenge
            markers = self.IFRCAME_MARKERS.get(kind) or []
            if markers:
                self._cdp_pierce_click(page, markers)
                page.wait_for_timeout(2500)
        shot = CAP.widget_screenshot(page)
        if shot:
            report["strategy"] = "agent"
            report["widget_screenshot_b64"] = shot
            report["note"] = report["note"] or \
                ("widget screenshot captured — agent answers, then POST /captcha/submit "
                 "{text} or {token}")
        if not report["solved"]:
            report["note"] = report["note"] or \
                ("no solver configured" if not self.solver.ready else "all strategies exhausted")
        report["attempts"] = report["attempts"][-6:]
        return report

    AUTO_SUBMIT_JS = r"""
() => {
  for (const f of document.querySelectorAll("form")) {
    if (f.querySelector('[name*="captcha" i], textarea[name*="response"],'
        + ' .cf-turnstile, .g-recaptcha, .h-captcha, [class*="turnstile"]')) {
      if (typeof f.requestSubmit === "function") { f.requestSubmit(); return "submitted"; }
      f.submit(); return "submitted";
    }
  }
  return "no-form";
}
"""

    def _auto_submit_form(self, page):
        """After a token fills, submit the hosting form (auto mode)."""
        try:
            r = page.evaluate(self.AUTO_SUBMIT_JS)
            page.wait_for_timeout(2500)
            return r
        except Exception:
            return "error"

    def _multi_round_solve(self, c, page, state, budget_s, rounds=None,
                           auto_submit=None):
        """Full-auto cascade: rounds of every strategy; between rounds it
        re-clicks the widget to refresh the challenge. Returns merged report."""
        rounds = rounds or self.auto_rounds
        if auto_submit is None:
            auto_submit = self.auto_submit
        merged = {"detected": None, "solved": False, "strategy": None,
                  "note": "", "attempts": [], "rounds": 0, "token": False}
        for rnd in range(1, rounds + 1):
            deadline = time.time() + budget_s
            rep = self._solve_captcha(c, page, state, deadline)
            merged["rounds"] = rnd
            merged["detected"] = rep.get("detected")
            merged["sitekey"] = rep.get("sitekey")
            merged["attempts"] += ([f"round{rnd}"] +
                                   [f"r{rnd}:{a}" for a in rep.get("attempts", [])])
            if rep.get("solved"):
                merged.update({k: rep.get(k) for k in
                               ("solved", "strategy", "note", "token")})
                if rep.get("token") and auto_submit:
                    merged["auto_submit"] = self._auto_submit_form(page)
                    merged["solved"] = self._cleared(page, rep.get("detected")) or \
                        merged.get("solved", False)
                return merged
            merged["note"] = rep.get("note", merged["note"])
            if rep.get("strategy") == "agent":
                # keep the handoff artifacts from the LAST round
                merged["strategy"] = "agent"
                if rep.get("widget_screenshot_b64"):
                    merged["widget_screenshot_b64"] = rep["widget_screenshot_b64"]
            if rnd < rounds:
                # refresh the challenge (re-click anchor / widget) then retry
                if rep.get("detected") == "image" or rep.get("detected") == "image-grid":
                    try:
                        self._cdp_pierce_click(page, ["recaptcha-sim"]) or \
                            self._try_geometry_click(page)
                    except Exception:
                        pass
                else:
                    markers = self.IFRCAME_MARKERS.get(rep.get("detected") or "")
                    if markers:
                        try:
                            self._cdp_pierce_click(page, markers)
                        except Exception:
                            pass
                page.wait_for_timeout(2200)
        merged["attempts"] = merged["attempts"][-12:]
        return merged

    def _cf_release(self, c, page, budget_s):
        """Drive a managed CF interstitial ('Just a moment…') to release:
        paced pierce-clicks, and — when the challenge already verified but the
        origin handoff is stuck ('Verification successful. Waiting for…') —
        reload cycles that carry the cf_clearance cookie through.
        Returns the final state."""
        deadline = time.time() + budget_s
        reloads, clicks, last_click = 0, 0, 0.0
        state = self._cf_state(page)
        while time.time() < deadline and state == "challenge":
            try:
                body = (page.evaluate(
                    "() => document.body ? "
                    "document.body.innerText.slice(0, 400).toLowerCase() : ''") or "")
            except Exception:
                body = ""
            if ("verification successful" in body or "waiting for" in body
                    or "performing security verification" in body
                    or "security verification" in body) and reloads < 3:
                # verified but not forwarded: reload carries clearance through
                page.wait_for_timeout(3000)
                try:
                    page.reload(timeout=30000, wait_until="domcontentloaded")
                    reloads += 1
                    page.wait_for_timeout(2500)
                except Exception:
                    pass
                state = self._cf_state(page)
                continue
            now = time.time()
            if clicks < 5 and now - last_click > 9:
                if self._try_turnstile(page):
                    last_click = now
                    clicks += 1
            page.wait_for_timeout(2500)
            state = self._cf_state(page)
            if state in ("pass", "pass-with-widget", "blocked"):
                break
        return state

    # ---------------- public API ------------------------------------------
    def goto(self, cid, url, timeout_ms=60000, solve=True, screenshot=True):
        with self.lock:
            c = self.get(cid)

            def run(page=None):
                self._touch(c)
                page = page or c["page"]
                nav_ok = True
                try:
                    page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
                except Exception:
                    nav_ok = False
                    # failed navigations (bad file://, unreachable hosts) can
                    # leave the context mid-destroy; settle before evaluating
                    try:
                        page.wait_for_timeout(1500)
                    except Exception:
                        pass
                PASS_STATES = ("pass", "pass-with-widget")
                state = self._cf_state(page)
                cf = "none" if state == "pass" else \
                     "cleared" if state == "pass-with-widget" else state
                if state == "challenge":
                    page.wait_for_timeout(5000)
                    state = self._cf_release(
                        c, page, int(self.cfg.get("cf_timeout", 45)))
                    cf = "cleared" if state in PASS_STATES else state
                c["last_cf"] = cf
                # captcha layer (beyond CF)
                cap_report = None
                if solve and state not in ("blocked",):
                    try:
                        cap_report = self._multi_round_solve(
                            c, page, state,
                            int(self.cfg.get("cf_timeout", 45))) \
                            if self.auto_enabled else \
                            self._solve_captcha(
                                c, page, state,
                                time.time() + int(self.cfg.get("cf_timeout", 45)))
                    except Exception as e:
                        cap_report = {"detected": "error", "solved": False,
                                      "note": str(e)[:120]}
                    c["last_captcha"] = cap_report
                if cf == "challenge" and isinstance(cap_report, dict):
                    cap_report["note"] = cap_report["note"] or (
                        "cloudflare interstitial did not release: full attack "
                        "cycle ran (clicks + verified-reload cycles). Likely IP "
                        "reputation — retry via a residential proxy: "
                        "/container/new {proxy: 'http://user:pass@host:port'}")
                title, final_url, text = "", "", ""
                try:
                    title = page.title()
                except Exception:
                    pass
                try:
                    final_url = page.url
                except Exception:
                    pass
                try:
                    text = page.evaluate(TEXT_JS) or ""
                except Exception:
                    text = ""
                if not nav_ok and not text and cf == "none":
                    # failed navigation + empty page + no CF markers:
                    # proxy died mid-flight / host unreachable — say so
                    note = ("navigation failed (proxy dead or host "
                            "unreachable" +
                            (" — proxy " + str((c.get("proxy") or {}).get("server"))
                             if c.get("proxy") else "") + ")")
                    return {"ok": False, "container": c["id"], "requested": url,
                            "error": note, "cf": "none", "captcha": None,
                            "text": "", "text_len": 0, "screenshot_b64": ""}
                shot_b64 = base64.b64encode(page.screenshot()).decode() \
                    if screenshot else ""
                return {"ok": nav_ok or state in PASS_STATES, "container": c["id"],
                        "url": final_url, "requested": url, "title": title,
                        "cf": cf, "captcha": cap_report,
                        "text_len": len(text), "text": text[:4000],
                        "screenshot_b64": shot_b64}
            try:
                return self._submit_recover(c, run, timeout=300)
            except Exception as e:
                # unrecoverable browser failure: structured degradation, not HTTP 500
                return {"ok": False, "container": c["id"], "requested": url,
                        "error": f"{type(e).__name__}: {str(e)[:200]}",
                        "cf": c.get("last_cf", "unknown"), "captcha": None,
                        "text": "", "text_len": 0, "screenshot_b64": ""}

    def act(self, cid, actions):
        with self.lock:
            c = self.get(cid)

            def run(page=None):
                self._touch(c)
                page = page or c["page"]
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
                            btn = a.get("button", "left")
                            clicks = 2 if a.get("double") else 1
                            if "selector" in a:
                                loc = page.locator(a["selector"]).first
                                loc.wait_for(timeout=8000)
                                box = loc.bounding_box()
                                if box:
                                    self._human_move(page, box["x"] + box["width"] / 2,
                                                     box["y"] + box["height"] / 2)
                                loc.click(timeout=8000, button=btn, click_count=clicks)
                            elif "text" in a:
                                loc = page.get_by_text(a["text"], exact=False).first
                                loc.click(timeout=8000, button=btn, click_count=clicks)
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
                        elif t == "hover":
                            loc = page.locator(a["selector"]).first
                            loc.wait_for(timeout=8000)
                            box = loc.bounding_box()
                            if box:
                                self._human_move(page, box["x"] + box["width"] / 2,
                                                 box["y"] + box["height"] / 2)
                            loc.hover(timeout=8000)
                        elif t == "select":
                            loc = page.locator(a["selector"]).first
                            loc.wait_for(timeout=8000)
                            data = loc.select_option(a.get("value"), timeout=8000)
                        elif t == "reload":
                            page.reload(timeout=int(a.get("timeout_ms", 30000)),
                                        wait_until="domcontentloaded")
                        elif t == "back":
                            page.go_back(timeout=int(a.get("timeout_ms", 30000)))
                        elif t == "forward":
                            page.go_forward(timeout=int(a.get("timeout_ms", 30000)))
                        elif t == "pdf":
                            path = os.path.join(SHOTS, f"pdf-{int(time.time() * 1000)}.pdf")
                            page.pdf(path=path,
                                     print_background=bool(a.get("background", True)),
                                     format=a.get("format", "A4"))
                            data = path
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
                        continue
                    # auto-stealth: page-changing actions may land on a CF
                    # interstitial or a captcha challenge — clear both alone
                    if self.auto_enabled and self.auto_on_act and t in (
                            "goto", "reload", "click"):
                        try:
                            st = self._cf_state(page)
                            det = {}
                            if st == "challenge":
                                st2 = self._cf_release(
                                    c, page, int(self.cfg.get("cf_timeout", 45)))
                                released = st2 in ("pass", "pass-with-widget")
                                results.append({"ok": released,
                                                "type": "auto-cloudflare",
                                                "data": {"cf_before": st,
                                                         "cf_after": st2,
                                                         "released": released}})
                                if released:
                                    det = CAP.detect(page) or {}
                            else:
                                det = CAP.detect(page) or {}
                            if det.get("type", "none") != "none":
                                rep = self._multi_round_solve(
                                    c, page, self._cf_state(page),
                                    int(self.cfg.get("cf_timeout", 45)))
                                lean = {k: v for k, v in rep.items()
                                        if k != "widget_screenshot_b64"}
                                results.append({"ok": bool(rep.get("solved")),
                                                "type": "auto-captcha",
                                                "data": lean})
                        except Exception as e:
                            results.append({"ok": False, "type": "auto-captcha",
                                            "error": str(e)[:200]})
                return {"ok": all(r["ok"] for r in results), "container": c["id"],
                        "results": results}
            try:
                return self._submit_recover(c, run, timeout=300)
            except Exception as e:
                return {"ok": False, "container": c["id"], "results": [],
                        "error": f"{type(e).__name__}: {str(e)[:200]}"}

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

    def set_cookies(self, cid, cookies):
        """Inject cookies (playwright add_cookies shape; domain+path or url)."""
        with self.lock:
            c = self.get(cid)

            def run():
                self._touch(c)
                norm = []
                for ck in cookies or []:
                    if not ck.get("name") or "value" not in ck:
                        continue
                    item = {"name": ck["name"], "value": ck["value"]}
                    if ck.get("url"):
                        item["url"] = ck["url"]
                    else:
                        item["domain"] = ck.get("domain", "").lstrip(".")
                        item["path"] = ck.get("path", "/")
                    if ck.get("secure") is not None:
                        item["secure"] = bool(ck["secure"])
                    if ck.get("httpOnly") is not None:
                        item["httpOnly"] = bool(ck["httpOnly"])
                    if ck.get("expires"):
                        item["expires"] = ck["expires"]
                    norm.append(item)
                if norm:
                    c["ctx"].add_cookies(norm)
                return {"ok": True, "injected": len(norm)}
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

    def solve_captcha_now(self, cid, rounds=None, auto_submit=None):
        """Run the full-auto captcha cascade on the current page, on demand."""
        with self.lock:
            c = self.get(cid)
            rounds = max(1, int(rounds or self.auto_rounds))

            def run(page=None):
                self._touch(c)
                page = page or c["page"]
                state = self._cf_state(page)
                report = self._multi_round_solve(
                    c, page, state, int(self.cfg.get("cf_timeout", 45)),
                    rounds=rounds, auto_submit=auto_submit)
                if report.get("strategy") == "agent" and not report.get("solved") \
                        and not report.get("widget_screenshot_b64"):
                    shot = CAP.widget_screenshot(page)
                    if shot:
                        report["widget_screenshot_b64"] = shot
                c["last_captcha"] = report
                return {"container": cid, **report}
            try:
                return self._submit_recover(c, run, timeout=420)
            except Exception as e:
                return {"container": cid, "detected": "error", "solved": False,
                        "note": f"{type(e).__name__}: {str(e)[:200]}"}

    def captcha_submit(self, cid, text=None, token=None, input_selector=None):
        with self.lock:
            c = self.get(cid)

            def run(page=None):
                page = page or c["page"]
                if token:
                    res = page.evaluate(CAP.INJECT_TOKEN_JS, token)
                    page.wait_for_timeout(2500)
                    det = CAP.detect(page) or {}
                    cleared = det.get("type", "none") == "none" or \
                        self._cf_state(page) in ("pass", "pass-with-widget")
                    return {"ok": bool(res.get("filled")), "cleared": cleared,
                            "injected": res}
                if text:
                    sel = input_selector
                    if not sel:
                        det = CAP.detect(page) or {}
                        sel = det.get("input_selector")
                    if sel:
                        try:
                            loc = page.locator(sel).first
                            loc.wait_for(timeout=6000)
                            loc.click(timeout=6000)
                        except Exception:
                            pass
                    else:
                        page.evaluate(
                            "() => { const i = document.querySelector("
                            "'input[name*=\"captcha\" i], input[id*=\"captcha\" i], "
                            "input[type=\'text\']'); if (i) i.focus(); }")
                    for ch in str(text):
                        page.keyboard.type(ch)
                        page.wait_for_timeout(random.randint(30, 110))
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(2500)
                    det2 = CAP.detect(page) or {}
                    cleared = CAP.page_success(page) or \
                        det2.get("type", "none") == "none"
                    return {"ok": True, "cleared": cleared, "submitted": str(text)[:60]}
                return {"ok": False, "error": "need text or token"}
            return self._submit_recover(c, run, timeout=120)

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
