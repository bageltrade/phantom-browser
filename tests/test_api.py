#!/usr/bin/env python3
"""phantom-browser v0.3.0 API battery: multi-container, screenshot modes,
captcha cascade (7 classes, local fixtures), proxy test, error handling,
MCP over HTTP (15 tools). Run: python3 tests/test_api.py"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://localhost:8123"
FIX = "file:///home/user/phantom-browser/tests/fixtures/"
PASS, FAIL = [], []


def req(method, path, body=None, timeout=200, raw_body=None):
    data = raw_body if raw_body is not None else \
        (json.dumps(body).encode() if body is not None else None)
    r = urllib.request.urlopen(urllib.request.Request(
        BASE + path, data=data, headers={"Content-Type": "application/json"},
        method=method), timeout=timeout)
    return json.loads(r.read())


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
check("health.version", h.get("version") == "0.4.0", str(h))
check("health.chrome", "156" in str(h.get("chrome")))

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
check("fp.identities-distinct",
      (fp1["hardwareConcurrency"], tuple(fp1["screen"])) !=
      (fp2["hardwareConcurrency"], tuple(fp2["screen"])),
      f"{fp1['hardwareConcurrency']}x{fp1['screen']} vs {fp2['hardwareConcurrency']}x{fp2['screen']}")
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
check("isolation.storage", ma["results"][0]["data"] == "alpha" and mb["results"][0]["data"] == "beta",
      f"{ma['results'][0]['data']}/{mb['results'][0]['data']}")

ex = req("POST", "/act", {"container": "t-alpha", "actions": [{"type": "extract_text"}]})
check("act.extract", len(ex["results"][0].get("data") or "") > 20)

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
          f"det={cap.get('detected')} strat={strat} solved={cap.get('solved')} succ={succ}")

cc = req("GET", "/captcha/current?container=t-alpha")
check("captcha.current", cc.get("container") == "t-alpha" and "widgets" in cc)

cs = req("POST", "/captcha/solve", {"container": "t-alpha"})
check("captcha.solve-clean", cs.get("solved") is True, json.dumps(cs)[:120])

pt = req("GET", "/proxy/test?container=t-alpha")
check("proxy.test", pt.get("proxy", {}).get("mode") == "direct" and "exit" in pt,
      json.dumps(pt)[:120])

print("== vlm layer (nvidia nemotron VL) ==")
pr = req("GET", "/vlm/probe", timeout=280)
check("vlm.probe", pr.get("text") is True, json.dumps(pr)[:120])
vlm_ok = pr.get("text") is True and pr.get("vision") is True
VLM_CASES = [
    ("vlm.text-svg",       "text-svg.html",     "image",      "vlm"),
    ("vlm.image-grid",     "image-grid.html",   "image-grid", "vlm"),
    ("vlm.puzzle-slider",  "puzzle-slider.html", "geetest",   "vlm-slider"),
]
for name, fname, want, want_strat in VLM_CASES:
    r = req("POST", "/goto", {"container": "t-alpha", "url": FIX + fname,
                              "screenshot": False, "timeout_ms": 90000})
    cap = r.get("captcha") or {}
    ct = req("GET", "/content?container=t-alpha")
    succ = "success" in (ct.get("text") or "").lower()
    strat = str(cap.get("strategy"))
    if vlm_ok:
        check(name, cap.get("solved") and succ and strat.startswith(want_strat)
              and cap.get("detected") == want,
              f"det={cap.get('detected')} strat={strat} succ={succ}")
    else:
        check(name + ".honest-fallback",
              cap.get("detected") == want
              and ("vlm" in json.dumps(cap.get("attempts") or [])
                   or str(cap.get("note", "")).startswith("vlm")),
              f"det={cap.get('detected')} strat={strat} attempts={cap.get('attempts')}")

print("== error handling ==")
try:
    req("GET", "/fp?container=does-not-exist")
    check("err.unknown-container", False, "no 404 raised")
except urllib.error.HTTPError as e:
    check("err.unknown-container", e.code == 404 and "error" in json.loads(e.read()))
try:
    req("POST", "/goto", raw_body=b"{not json")
    check("err.invalid-json", False, "no 400 raised")
except urllib.error.HTTPError as e:
    check("err.invalid-json", e.code == 400)
a = req("POST", "/act", {"container": "t-alpha", "actions": [{"type": "explode"}]})
check("err.unknown-action", a.get("ok") is False and
      "unknown action" in a["results"][0].get("error", ""))

print("== MCP over HTTP (15 tools) ==")
r = mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
check("mcp.initialize", r["result"]["serverInfo"]["name"] == "phantom-browser")
r = mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
names = [t["name"] for t in r["result"]["tools"]]
check("mcp.15-tools", len(names) == 15, str(len(names)))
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

print("== cleanup ==")
d = req("POST", "/container/close", {"container": "t-beta"})
check("container.close", d.get("ok") is True)
ids = [c["container"] for c in req("GET", "/containers")["containers"]]
check("containers.after-close", "t-beta" not in ids and "t-alpha" in ids, str(ids))

print(f"\n{len(PASS)} passed / {len(FAIL)} failed")
if FAIL:
    print("FAILED:", ", ".join(FAIL))
    sys.exit(1)
