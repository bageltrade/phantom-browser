#!/usr/bin/env python3
"""Live battery for phantom-browser (server must be running)."""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("PHANTOM_BASE", "http://localhost:8123")
PASS = 0
FAIL = 0


def get(path, t=90):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=t).read())


def post(path, body, t=150):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=t).read())


def check(name, cond, extra=""):
    global PASS, FAIL
    ok = bool(cond)
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"  {'✓' if ok else '✗'} {name}{(' — ' + str(extra)[:70]) if extra else ''}")


print("L0 service")
h = get("/health")
check("health ok", h.get("ok") and h.get("chrome"), f"{h.get('engine')} {h.get('chrome')}")

print("L1 sessions")
s1 = post("/session/new", {"id": "bat-a"})
s2 = post("/session/new", {"id": "bat-b"})
check("sessions created", s1.get("ok") and s2.get("ok"), f"{s1.get('session')},{s2.get('session')}")
ids = get("/sessions")["sessions"]
check("both listed", "bat-a" in ids and "bat-b" in ids, ids)

print("L2 navigation + extraction")
g = post("/goto", {"session": "bat-a", "url": "https://example.com/",
                   "screenshot": True, "solve": False})
check("goto ok", g.get("ok") and "Example Domain" in (g.get("title") or ""), g.get("cf"))
check("screenshot b64", len(g.get("screenshot_b64", "")) > 5000)
check("text extracted", "documentation" in (g.get("text") or ""), (g.get("text") or "")[:50])
a = post("/act", {"session": "bat-a", "actions": [
    {"type": "extract", "selector": "p"},
    {"type": "url"},
    {"type": "evaluate", "js": "() => 6 * 7"}]})
r = a["results"]
check("extract p", r[0].get("ok") and "documentation" in (r[0].get("data") or ""),
      (r[0].get("data") or r[0].get("error", ""))[:60])
check("url action", r[1].get("ok") and "example.com" in (r[1].get("data") or ""), r[1].get("data"))
check("evaluate 42", r[2].get("ok") and r[2].get("data") == 42, r[2].get("data"))

print("L3 session isolation (profiles)")
for sid, tag in (("bat-a", "A"), ("bat-b", "B")):
    post("/act", {"session": sid, "actions": [
        {"type": "goto", "url": "https://example.com/"},
        {"type": "evaluate",
         "js": "() => { localStorage.setItem('marker','"+tag+"'); return 1; }"}]})
ma = post("/act", {"session": "bat-a", "actions": [
    {"type": "evaluate", "js": "() => localStorage.getItem('marker')"}]})
mb = post("/act", {"session": "bat-b", "actions": [
    {"type": "evaluate", "js": "() => localStorage.getItem('marker')"}]})
da = ma["results"][0].get("data")
db = mb["results"][0].get("data")
check("isolated storage", da == "A" and db == "B", f"{da}/{db}")

print("L4 stealth")
fp = get("/fp?session=bat-a")
check("webdriver hidden", fp.get("webdriver") in (False, None, "undefined"), fp.get("webdriver"))
check("UA not headless", "Headless" not in fp.get("userAgent", ""), fp.get("userAgent", "")[:60])
ENG = h.get("engine", "")
if ENG == "playwright":
    check("chrome runtime", fp.get("hasChromeRuntime") is True)
else:
    print("  · chrome runtime: n/a on patchright (init scripts no-op'd by design)")
check("canvas stable", fp.get("canvasStable") is True)
check("no cdc leftovers", fp.get("cdcLeftovers") == 0)
check("plugins present", fp.get("plugins") == 5, fp.get("plugins"))

print("L5 human input")
gh = post("/act", {"session": "bat-a", "actions": [
    {"type": "goto", "url": "https://example.com/"},
    {"type": "wait", "ms": 400}]})
check("act goto ok", all(x["ok"] for x in gh["results"]))
check("close session", post("/session/close", {"session": "bat-b"}).get("ok"))
post("/session/close", {"session": "bat-a"})

print(f"\nBATTERY: {PASS} passed · {FAIL} failed")
sys.exit(1 if FAIL else 0)
