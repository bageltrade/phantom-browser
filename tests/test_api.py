#!/usr/bin/env python3
"""phantom-browser v0.2.0 API battery: multi-container, screenshot modes,
captcha endpoints, proxy test, MCP over HTTP. Run: python3 tests/test_api.py"""
import base64
import json
import sys
import time
import urllib.request

BASE = "http://localhost:8123"
PASS, FAIL = [], []


def req(method, path, body=None, timeout=180):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.urlopen(urllib.request.Request(
        BASE + path, data=data, headers={"Content-Type": "application/json"},
        method=method), timeout=timeout)
    return json.loads(r.read())


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))


def mcp(payload, timeout=180):
    return req("POST", "/mcp", payload, timeout)


print("== health ==")
h = req("GET", "/health")
check("health.ok", h.get("ok") is True)
check("health.version", h.get("version") == "0.2.0", str(h))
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
PNG = b"\x89PNG\r\n\x1a\n"


def png_of(qs):
    raw = urllib.request.urlopen(f"{BASE}/screenshot?{qs}", timeout=120).read()
    return raw[:8] == PNG, len(raw)


ok, n = png_of("container=t-alpha")
check("shot.viewport", ok, f"{n}B")
ok, n = png_of("container=t-alpha&mode=full")
check("shot.full", ok, f"{n}B")
ok, n = png_of("container=t-alpha&mode=element&selector=p")
check("shot.element", ok, f"{n}B")
ok, n = png_of("container=t-alpha&mode=region&x=0&y=0&width=400&height=200")
check("shot.region", ok, f"{n}B")

print("== content / cookies ==")
ct = req("GET", "/content?container=t-alpha")
check("content.text", "example" in ct.get("text", "").lower())
ck = req("GET", "/cookies?container=t-alpha")
check("cookies.list", isinstance(ck.get("cookies"), list))

print("== captcha / proxy ==")
cs = req("POST", "/captcha/solve", {"container": "t-alpha"})
check("captcha.solve-none", cs.get("detected") == "none" and cs.get("strategy") == "none-needed",
      json.dumps(cs)[:120])
pt = req("GET", "/proxy/test?container=t-alpha")
check("proxy.test", pt.get("proxy", {}).get("mode") == "direct" and "exit" in pt, json.dumps(pt)[:120])

print("== MCP over HTTP ==")
r = mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
check("mcp.initialize", r["result"]["serverInfo"]["name"] == "phantom-browser")
r = mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
names = [t["name"] for t in r["result"]["tools"]]
check("mcp.14-tools", len(names) == 14, str(len(names)))
r = mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "phantom_navigate",
                    "args": {"container": "t-alpha", "url": "https://example.com/",
                             "screenshot": False}}})
out = json.loads(r["result"]["content"][0]["text"])
check("mcp.navigate", out.get("ok") is True and "Example Domain" in out.get("title", ""))
r = mcp({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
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
