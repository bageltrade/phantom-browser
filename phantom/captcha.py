"""Multi-captcha engine: detect → classify → solve through layered strategies.

Strategies (auto cascade):
  1. passive     — CF managed/non-interactive challenges resolve themselves;
                   waiting + gentle ambient mouse is often enough
  2. click       — CDP-pierced checkbox click w/ humanized press (Turnstile,
                   hCaptcha, reCAPTCHA-v2 checkbox)
  3. solver      — commercial solver API (2captcha / capsolver protocol) for
                   token captchas: Turnstile, hCaptcha, reCAPTCHA v2/v3, GeeTest
  4. agent       — image/text captchas: screenshot the widget and hand it to
                   the CALLING AI AGENT, then submit its answer (/captcha/submit)

The engine never lies: /goto reports exactly which strategy (if any) worked.
"""
import base64
import json
import re
import time
import urllib.parse
import urllib.request

DETECT_JS = r"""
() => {
  const html = document.documentElement.outerHTML.slice(0, 400000);
  const out = {type: "none", widgets: []};
  const push = (t, sel, extra) => {
    const el = document.querySelector(sel);
    if (el) {
      const b = el.getBoundingClientRect();
      out.widgets.push(Object.assign({type: t, selector: sel,
        x: b.x, y: b.y, w: b.width, h: b.height}, extra || {}));
    }
  };
  // Cloudflare Turnstile / managed
  if (document.querySelector('iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [class*="cf-turnstile"], #challenge-form')) {
    out.type = "turnstile";
    const sk = (html.match(/data-sitekey=["']([\w-]{20,60})["']/) || [])[1];
    if (sk) out.sitekey = sk;
  }
  // reCAPTCHA v2 / v3
  const rc = document.querySelector('.g-recaptcha, iframe[src*="recaptcha"], #recaptcha, [data-sitekey].g-recaptcha');
  if (rc) {
    out.type = /badge|v3|invisible/i.test(html.slice(0, 20000)) ? "recaptcha-v3" : "recaptcha-v2";
    const el = document.querySelector('[data-sitekey]');
    if (el) out.sitekey = el.getAttribute("data-sitekey");
  }
  // hCaptcha
  if (document.querySelector('.h-captcha, iframe[src*="hcaptcha.com"]')) {
    out.type = "hcaptcha";
    const el = document.querySelector('[data-sitekey]');
    if (el) out.sitekey = el.getAttribute("data-sitekey");
  }
  // GeeTest
  if (document.querySelector('.geetest_panel, [class*="geetest"]')) {
    out.type = "geetest";
    const m = html.match(/gt\s*[:=]\s*["']([\w]{20,60})["']/);
    if (m) out.sitekey = m[1];
  }
  // AWS WAF
  if (/awswaf|captcha\.awswaf\.com/i.test(html)) out.type = "awswaf";
  // image-grid captchas (selectable tile grid)
  const grid = document.querySelector('.captcha-grid, [data-captcha-grid]');
  if (out.type === "none" && grid) {
    out.type = "image-grid";
    const b = grid.getBoundingClientRect();
    if (b.width > 40 && b.height > 40) out.widgets.push({type: "image-grid",
      selector: ".captcha-grid", x: b.x, y: b.y, w: b.width, h: b.height});
  }
  // plain image / text captcha forms
  const img = document.querySelector('img[src*="captcha"], img[id*="captcha"], img[class*="captcha"]');
  if (out.type === "none" && img) {
    out.type = "image";
    const b = img.getBoundingClientRect();
    out.widgets.push({type: "image", selector: (img.id ? "#" + img.id : "img[src*='captcha']"),
                      x: b.x, y: b.y, w: b.width, h: b.height});
    const inp = document.querySelector('input[name*="captcha" i], input[id*="captcha" i]');
    if (inp) out.input_selector = inp.id ? "#" + inp.id :
      'input[name="' + (inp.name || "captcha") + '"]';
  }
  for (const wgt of out.widgets) {
    if (!wgt.w || !wgt.h) out.widgets.splice(out.widgets.indexOf(wgt), 1);
  }
  return out;
}
"""


def detect(page):
    return page.evaluate(DETECT_JS)


# ---------------------------------------------------------------- solvers --
class SolverClient:
    """2captcha / capsolver protocol client (pluggable via config)."""

    def __init__(self, cfg):
        self.provider = (cfg or {}).get("provider", "").lower()
        self.api_key = (cfg or {}).get("api_key", "")
        self.timeout = int((cfg or {}).get("timeout_s", 180))

    @property
    def ready(self):
        return bool(self.api_key) and self.provider in ("2captcha", "capsolver")

    def solve_token(self, kind, sitekey, pageurl, proxy=None):
        """Returns a token string or raises RuntimeError."""
        if self.provider == "2captcha":
            return self._2captcha(kind, sitekey, pageurl, proxy)
        if self.provider == "capsolver":
            return self._capsolver(kind, sitekey, pageurl)
        raise RuntimeError("solver not configured")

    def _http(self, url, data=None, headers=None):
        req = urllib.request.Request(url, data=data, headers=headers or {})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode(errors="replace")

    def _2captcha(self, kind, sitekey, pageurl, proxy):
        method = {"turnstile": "turnstile", "hcaptcha": "hcaptcha",
                  "recaptcha-v2": "userrecaptcha", "recaptcha-v3": "userrecaptcha",
                  "geetest": "geetest"}[kind]
        params = {"key": self.api_key, "method": method,
                  "sitekey": sitekey, "pageurl": pageurl, "json": "1"}
        if kind == "recaptcha-v3":
            params["version"] = "v3"
        if proxy:
            p = proxy.get("server", "")
            params["proxy"] = f"{proxy.get('username','')}:{proxy.get('password','')}@{p.split('://')[-1]}"
            params["proxytype"] = ("socks5" if p.startswith("socks") else "http")
        body = urllib.parse.urlencode(params).encode()
        r = json.loads(self._http("https://2captcha.com/in.php", body))
        if r.get("status") != 1:
            raise RuntimeError(f"2captcha in.php: {r}")
        task_id = r["request"]
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            time.sleep(5)
            res = json.loads(self._http(
                "https://2captcha.com/res.php?key=" + self.api_key +
                "&action=get&id=" + str(task_id) + "&json=1"))
            if res.get("status") == 1:
                return res["request"]
            if res.get("request") != "CAPCHA_NOT_READY":
                raise RuntimeError(f"2captcha res.php: {res}")
        raise RuntimeError("2captcha timeout")

    def _capsolver(self, kind, sitekey, pageurl):
        task_type = {"turnstile": "AntiTurnstileTaskProxyLess",
                     "hcaptcha": "AntiHCaptchaTaskProxyLess",
                     "recaptcha-v2": "ReCaptchaV2TaskProxyLess",
                     "recaptcha-v3": "ReCaptchaV3TaskProxyLess"}[kind]
        body = json.dumps({"clientKey": self.api_key, "task": {
            "type": task_type, "websiteURL": pageurl, "websiteKey": sitekey}}).encode()
        r = json.loads(self._http("https://api.capsolver.com/createTask", body,
                                  {"Content-Type": "application/json"}))
        if r.get("errorId") != 0:
            raise RuntimeError(f"capsolver createTask: {r}")
        task_id = r["taskId"]
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            time.sleep(4)
            body = json.dumps({"clientKey": self.api_key,
                               "taskId": task_id}).encode()
            r = json.loads(self._http("https://api.capsolver.com/getTaskResult",
                                      body, {"Content-Type": "application/json"}))
            if r.get("status") == "ready":
                sol = r.get("solution", {})
                return sol.get("token") or sol.get("gRecaptchaResponse") or \
                    sol.get(" turnstile") or json.dumps(sol)
            if r.get("errorId") != 0:
                raise RuntimeError(f"capsolver poll: {r}")
        raise RuntimeError("capsolver timeout")


INJECT_TOKEN_JS = r"""
(token) => {
  // best-effort token injection across the three big widget families
  const done = [];
  const setVal = (el, v) => {
    if (!el) return;
    el.value = v;
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
    done.push(el.name || el.id || el.tagName);
  };
  // Turnstile
  document.querySelectorAll('[name="cf-turnstile-response"], textarea[name="cf-turnstile-response"]')
    .forEach(el => setVal(el, token));
  // reCAPTCHA
  document.querySelectorAll('#g-recaptcha-response, textarea#g-recaptcha-response')
    .forEach(el => setVal(el, token));
  // hCaptcha
  document.querySelectorAll('[name="h-captcha-response"], [name="g-recaptcha-response"]')
    .forEach(el => setVal(el, token));
  // fire common callbacks if exposed
  const cb = [];
  if (window.turnstile && typeof window.turnstile.reset === "function") {
    try { window.turnstile.reset(); cb.push("turnstile.reset"); } catch (e) {}
  }
  for (const name of ["onSuccess", "onVerify", "callback", "onCaptchaSuccess"]) {
    const f = window[name];
    if (typeof f === "function") {
      try { f(token); cb.push(name); } catch (e) {}
    }
  }
  return {filled: done, callbacks: cb};
}
"""


def submit_text(engine, sid, text, input_selector=None):
    """Submit an agent's answer for an image/text captcha."""
    acts = []
    if input_selector:
        acts.append({"type": "type", "selector": input_selector, "text": text})
    else:
        acts.append({"type": "evaluate",
                     "js": "(t) => { const i = document.querySelector('input[name*=\"captcha\" i], input[id*=\"captcha\" i]');"
                           " if (!i) return 'no-input'; i.value = t;"
                           " i.dispatchEvent(new Event('input', {bubbles:true})); return 'ok'; }",
                     "arg": text})
    acts.append({"type": "evaluate",
                 "js": "() => { const f = document.querySelector('form');"
                       " if (f) { f.submit(); return 'submitted'; } return 'no-form'; }"})
    return engine.act(sid, acts)


def widget_screenshot(page):
    """Screenshot just the captcha widget region (for agent-in-the-loop)."""
    det = detect(page)
    if not det.get("widgets"):
        return None
    w = sorted(det["widgets"], key=lambda x: -(x["w"] * x["h"]))[0]
    pad = 10
    clip = {"x": max(0, w["x"] - pad), "y": max(0, w["y"] - pad),
            "width": min(2000, w["w"] + 2 * pad), "height": min(2000, w["h"] + 2 * pad)}
    return base64.b64encode(page.screenshot(clip=clip)).decode()


# ------------------------------------------------------------- v0.3 solvers --

MATH_QUESTION_JS = r"""
() => {
  // find an arithmetic question anywhere on the page: "17 + 25 = ?"
  const cands = [];
  const scan = (root) => {
    for (const el of root.querySelectorAll("div,span,p,label,td,li,b,strong,h1,h2,h3,h4,h5")) {
      const t = (el.textContent || "").trim();
      if (t.length <= 40 && /\d+\s*[+\-x×*÷/]\s*\d+/.test(t)) cands.push(t);
    }
  };
  scan(document);
  const inp = document.querySelector('input[name*="captcha" i], input[id*="captcha" i], input[name*="answer" i], input[id*="answer" i], input[type="text"]');
  return {question: cands[0] || null,
          input: inp ? (inp.id ? "#" + inp.id :
          'input[name="' + (inp.name || "") + '"]') : null};
}
"""

SUCCESS_JS = r"""
() => {
  const t = (document.body.innerText || "").slice(0, 6000).toLowerCase();
  return /success|verified|welcome|correct|passed|authenticated|thank you/.test(t);
}
"""


def parse_math(q):
    """'17 + 25 = ?' → 42 · supports + - x × * ÷ / and word negatives."""
    if not q:
        return None
    m = re.search(r"(-?\d+)\s*([+\-x×*÷/])\s*(-?\d+)", q)
    if not m:
        return None
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    try:
        if op == "+":
            return a + b
        if op in ("-", "\u2212"):
            return a - b
        if op in ("x", "×", "*"):
            return a * b
        if op in ("÷", "/") and b:
            return a // b if a % b == 0 else a / b
    except Exception:
        return None
    return None


def math_target(page):
    """Locate an arithmetic captcha question + its input. None if absent."""
    try:
        return page.evaluate(MATH_QUESTION_JS)
    except Exception:
        return None


WIDGET_CLICK_JS = r"""
(marker) => {
  // find the clickable captcha widget element for geometry clicking
  const sels = ['.cf-turnstile', '[class*="cf-turnstile"]', '.g-recaptcha',
                '.h-captcha', '[class*="geetest_slider_button"]',
                '[class*="geetest"] [class*="btn"]', '#fake-captcha-box',
                '[role="checkbox"]', 'input[type="checkbox"]'];
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (el) {
      const b = el.getBoundingClientRect();
      if (b.width > 8 && b.height > 8)
        return {x: b.x + Math.min(26, b.width / 2), y: b.y + b.height / 2,
                selector: sel};
    }
  }
  return null;
}
"""


def geometry_click_target(page):
    try:
        return page.evaluate(WIDGET_CLICK_JS)
    except Exception:
        return None


SLIDER_JS = r"""
() => {
  const btn = document.querySelector('[class*="geetest_slider_button"], [class*="slider"] [class*="button"], [class*="drag"] [class*="handle"], [id*="slider"] [class*="handle"]');
  if (!btn) return null;
  const b = btn.getBoundingClientRect();
  const track = btn.parentElement
    ? btn.parentElement.getBoundingClientRect() : b;
  const puzzle = (track.dataset && track.dataset.puzzle) ||
    !!document.querySelector('[data-puzzle], [data-puzzle-gap]');
  return {x: b.x + b.width / 2, y: b.y + b.height / 2,
          drag_px: Math.max(60, track.width - b.width - 6),
          track_x: track.x, track_w: track.width,
          knob_w: b.width, knob_h: b.height, puzzle: !!puzzle};
}
"""

GRID_INSTRUCTION_JS = r"""
() => {
  const el = document.querySelector('[data-captcha-instruction]');
  if (el) return (el.textContent || "").trim();
  const h = document.querySelector("h2,h3,label");
  return h ? (h.textContent || "").trim()
           : (document.body.innerText || "").slice(0, 140);
}
"""


def slider_target(page):
    try:
        return page.evaluate(SLIDER_JS)
    except Exception:
        return None


def page_success(page):
    """True when the page shows a success marker (challenge cleared)."""
    try:
        return bool(page.evaluate(SUCCESS_JS))
    except Exception:
        return False
