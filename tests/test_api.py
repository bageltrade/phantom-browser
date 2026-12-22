#!/usr/bin/env python3
"""phantom-browser API battery: multi-container, screenshot modes, captcha
cascade (7 classes, local fixtures), zero-touch auto-captcha, proxy test,
error handling, MCP over HTTP (30 tools). Run: python3 tests/test_api.py
Works from any checkout location (fixtures resolve relative to this file)."""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "http://localhost:8123"
FIX = "file://" + os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "fixtures") + "/"
PASS, FAIL = [], []


def req(method, path, body=None, timeout=200, raw_body=None):
    """HTTP request; on server errors returns a dict with the error body
    instead of raising, so one failure never crashes the whole battery."""
    data = raw_body if raw_body is not None else \
        (json.dumps(body).encode() if body is not None else None)
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            BASE + path, data=data, headers={"Content-Type": "application/json"},
            method=method), timeout=timeout)
        return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode()[:220]
        except Exception:
            detail = ""
        return {"http_status": e.code, "error": detail}
    except Exception as e:
        return {"http_status": None, "error": f"{type(e).__name__}: {str(e)[:160]}"}


print(f"battery: fixtures from {FIX}")

# ---- readiness gate: never race the server (Chromium boot takes seconds) ----
import time
_up = None
for _ in range(90):
    _h = req("GET", "/health", timeout=5)
    if _h.get("ok"):
        _up = _h
        break
    time.sleep(1)
if not _up:
    print(f"ERROR: phantom server not reachable at {BASE} after 90s")
    print("  start it with ./start.sh (from the repo root) and retry")
    sys.exit(1)
print(f"  server ready: v{_up.get('version')} engine={_up.get('engine')} "
      f"chrome={_up.get('chrome')} (uptime {_up.get('uptime_s')}s)")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))


def mcp(payload, timeout=200):
    return req("POST", "/mcp", payload, timeout)


def png_ok(qs):
    raw = urllib.request.urlopen(f"{BASE}/screenshot?{qs}", timeout=120).read()
    return raw[:8] == b"\x89PNG\r\n\x1a\n", len(raw)


print("== health ==")
h = req("GET", "/health")
check("health.ok", h.get("ok") is True)
check("health.version", h.get("version") == "0.3.6", str(h))
check("health.chrome", "156" in str(h.get("chrome")))

print("== prelude: close leftover containers ==")
for _c in (req("GET", "/containers").get("containers") or []):
    _d = req("POST", "/container/close", {"container": _c.get("container")})
    print(f"  closed {_c.get('container')}: {_d.get('ok')}")


print("== containers ==")
c1 = req("POST", "/container/new", {"id": "t-alpha", "country": "US"})
check("container.new(alpha)", c1.get("ok") is True and c1.get("container") == "t-alpha")
c2 = req("POST", "/container/new", {"id": "t-beta", "country": "DE"})
check("container.new(beta)", c2.get("ok") is True)
ids = [c["container"] for c in req("GET", "/containers")["containers"]]
check("containers.list", "t-alpha" in ids and "t-beta" in ids, str(ids))

fp1 = req("GET", "/fp?container=t-alpha")
fp2 = req("GET", "/fp?container=t-beta")
check("fp.webdriver-hidden", fp1.get("webdriver") is False and fp2.get("webdriver") is False)
def _profile(f):
    return (f["hardwareConcurrency"], tuple(f["screen"]),
            str(f["gpu"][1] if f["gpu"] else None), f["timezone"],
            str(f.get("userAgent"))[:60])


check("fp.identities-distinct", _profile(fp1) != _profile(fp2),
      f"{_profile(fp1)} vs {_profile(fp2)}")
check("fp.geo-timezones", fp1["timezone"] != fp2["timezone"],
      f"{fp1['timezone']} / {fp2['timezone']}")

print("== navigation ==")
g1 = req("POST", "/goto", {"container": "t-alpha", "url": "https://example.com/",
                           "screenshot": False})
check("goto.alpha", g1.get("ok") and "Example Domain" in g1.get("title", ""))
g2 = req("POST", "/goto", {"container": "t-beta", "url": "https://example.com/",
                           "screenshot": False})
check("goto.beta", g2.get("ok") is True)

req("POST", "/act", {"container": "t-alpha", "actions": [
    {"type": "evaluate", "js": "() => { localStorage.setItem('who','alpha'); return 1; }"}]})
req("POST", "/act", {"container": "t-beta", "actions": [
    {"type": "evaluate", "js": "() => { localStorage.setItem('who','beta'); return 1; }"}]})
ma = req("POST", "/act", {"container": "t-alpha",
                          "actions": [{"type": "evaluate", "js": "() => localStorage.getItem('who')"}]})
mb = req("POST", "/act", {"container": "t-beta",
                          "actions": [{"type": "evaluate", "js": "() => localStorage.getItem('who')"}]})
ma_d = (ma.get("results") or [{}])[0].get("data")
mb_d = (mb.get("results") or [{}])[0].get("data")
check("isolation.storage", ma_d == "alpha" and mb_d == "beta",
      f"{ma_d}/{mb_d} {ma.get('error', '')}")

ex = req("POST", "/act", {"container": "t-alpha", "actions": [{"type": "extract_text"}]})
check("act.extract", len(((ex.get("results") or [{}])[0].get("data") or "")) > 20,
      ex.get("error", ""))

print("== screenshot modes ==")
ok, n = png_ok("container=t-alpha")
check("shot.viewport", ok, f"{n}B")
ok, n = png_ok("container=t-alpha&mode=full")
check("shot.full", ok, f"{n}B")
ok, n = png_ok("container=t-alpha&mode=element&selector=p")
check("shot.element", ok, f"{n}B")
ok, n = png_ok("container=t-alpha&mode=region&x=0&y=0&width=400&height=200")
check("shot.region", ok, f"{n}B")

print("== content / cookies ==")
ct = req("GET", "/content?container=t-alpha")
check("content.text", "example" in ct.get("text", "").lower())
ck = req("GET", "/cookies?container=t-alpha")
check("cookies.list", isinstance(ck.get("cookies"), list))

print("== captcha cascade (local fixtures, one per class) ==")
CASES = [
    ("captcha.math",          "math.html",              "image",        {"math", "click", "passive"}),
    ("captcha.slider",        "slider.html",            "geetest",      {"slider", "click", "passive"}),
    ("captcha.recaptcha-box", "checkbox-recaptcha.html", "recaptcha-v2", {"click", "passive"}),
    ("captcha.hcaptcha-box",  "checkbox-hcaptcha.html", "hcaptcha",     {"click", "passive"}),
    ("captcha.turnstile-div", "turnstile-div.html",     "turnstile",    {"click", "passive"}),
    ("captcha.pierce-iframe", "pierce-iframe.html",     "recaptcha-v2", {"click", "passive"}),
    ("captcha.awswaf-wait",   "awswaf.html",            "awswaf",       {"passive", "click"}),
]
for name, fname, want, strats in CASES:
    r = req("POST", "/goto", {"container": "t-alpha", "url": FIX + fname,
                              "screenshot": False, "timeout_ms": 45000})
    cap = r.get("captcha") or {}
    ct = req("GET", "/content?container=t-alpha")
    succ = "success" in (ct.get("text") or "").lower()
    strat = (cap.get("strategy") or "?").split(":")[0]
    check(name, cap.get("solved") and succ and strat in strats and cap.get("detected") == want,
          f"det={cap.get('detected')} strat={strat} solved={cap.get('solved')} succ={succ} "
          f"http={r.get('http_status')} {r.get('error', '')[:120]}")

cc = req("GET", "/captcha/current?container=t-alpha")
check("captcha.current", cc.get("container") == "t-alpha" and "widgets" in cc)

r = req("POST", "/act", {"container": "t-alpha",
                         "actions": [{"type": "goto", "url": FIX + "math.html"}]})
ac = [x for x in r["results"] if x["type"] == "auto-captcha"]
check("captcha.zero-touch-act",
      len(ac) == 1 and ac[0]["data"]["solved"] is True,
      json.dumps(ac[0])[:120] if ac else "no auto-captcha entry")
ct = req("GET", "/content?container=t-alpha")
check("captcha.zero-touch-cleared", "success" in (ct.get("text") or "").lower())

print("== cloudflare release (managed-challenge fixtures) ==")
r = req("POST", "/act", {"container": "t-alpha", "actions": [
    {"type": "goto", "url": FIX + "cf-verify-stuck.html"}]})
rel = [x for x in r["results"] if x["type"] == "auto-cloudflare"]
check("cf.release-reload",
      len(rel) == 1 and rel[0]["data"]["released"] is True,
      json.dumps(rel[0])[:160] if rel else "no auto-cloudflare entry")
ct = req("GET", "/content?container=t-alpha")
check("cf.release-reload-page", "member" in (ct.get("text") or "").lower(),
      (ct.get("text") or "")[:90])
r = req("POST", "/act", {"container": "t-alpha", "actions": [
    {"type": "goto", "url": FIX + "cf-slow-origin.html"}]})
rel = [x for x in r["results"] if x["type"] == "auto-cloudflare"]
check("cf.release-slow",
      len(rel) == 1 and rel[0]["data"]["released"] is True,
      json.dumps(rel[0])[:160] if rel else "no auto-cloudflare entry")

cs = req("POST", "/captcha/solve", {"container": "t-alpha"})
check("captcha.solve-clean", cs.get("solved") is True, json.dumps(cs)[:120])

pt = req("GET", "/proxy/test?container=t-alpha")
check("proxy.test", pt.get("proxy", {}).get("mode") == "direct" and "exit" in pt,
      json.dumps(pt)[:120])

print("== error handling ==")
r = req("GET", "/fp?container=does-not-exist")
check("err.unknown-container", r.get("http_status") == 404 and "error" in r,
      json.dumps(r)[:120])
r = req("POST", "/goto", raw_body=b"{not json")
check("err.invalid-json", r.get("http_status") == 400 and "error" in r,
      json.dumps(r)[:120])
a = req("POST", "/act", {"container": "t-alpha", "actions": [{"type": "explode"}]})
check("err.unknown-action", a.get("ok") is False and
      "unknown action" in a["results"][0].get("error", ""))

print("== MCP over HTTP (30 tools) ==")
r = mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
check("mcp.initialize", r["result"]["serverInfo"]["name"] == "phantom-browser")
r = mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
names = [t["name"] for t in r["result"]["tools"]]
check("mcp.30-tools", len(names) == 30, str(len(names)))
r = mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "phantom_navigate",
                    "args": {"container": "t-alpha", "url": "https://example.com/",
                             "screenshot": False}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.navigate", out.get("ok") is True and "Example Domain" in out.get("title", ""))
r = mcp({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "phantom_captcha_current", "args": {"container": "t-alpha"}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.captcha_current", out.get("container") == "t-alpha")
r = mcp({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "phantom_captcha_status", "args": {"container": "t-alpha"}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.captcha_status", out.get("container") == "t-alpha")
r = mcp({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
         "params": {"name": "phantom_page_info", "args": {"container": "t-alpha"}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.page_info", "example" in str(out.get("url", "")), json.dumps(out)[:120])
r = mcp({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
         "params": {"name": "phantom_health", "args": {}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.health", out.get("ok") is True and out["mcp"]["tools"] == 30,
      json.dumps(out)[:120])
info = req("GET", "/mcp")
check("mcp.get-info", info.get("transport") == "http" and len(info.get("tools", [])) == 30,
      str(len(info.get("tools", []))))

print("== cleanup ==")
d = req("POST", "/container/close", {"container": "t-beta"})
check("container.close", d.get("ok") is True)
ids = [c["container"] for c in req("GET", "/containers")["containers"]]
check("containers.after-close", "t-beta" not in ids and "t-alpha" in ids, str(ids))

print(f"\n{len(PASS)} passed / {len(FAIL)} failed")
if FAIL:
    print("FAILED:", ", ".join(FAIL))
    sys.exit(1)
