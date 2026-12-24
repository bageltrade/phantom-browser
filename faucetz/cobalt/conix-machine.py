"""Conix chain machine: generate fresh -> go.conix.site 3-stage ad-tab gate -> final POST -> credit."""
import sys, os, json, time, subprocess, urllib.request, urllib.parse, base64, re
sys.path.insert(0, "/home/user/phantom-browser")
os.environ.setdefault("DISPLAY", ":99")
import websocket
from faucetz.session import ensure_auth, save
from faucetz.solver import _chrome_bin, _free_port

OFFER = sys.argv[1]
TAG = sys.argv[2] if len(sys.argv) > 2 else "cx"
c, a = ensure_auth()
st, body, loc = c.request("GET", f"/shortlinks/partner/adslab/{OFFER}", referer="/shortlinks")
save(c)
visit = str(loc)
print("partner:", visit[:90], flush=True)

port = _free_port()
udd = f"/tmp/ride-{port}"
proc = subprocess.Popen([_chrome_bin(), f"--remote-debugging-port={port}", f"--user-data-dir={udd}",
    "--no-first-run", "--disable-gpu", "--window-size=1366,768", "--remote-allow-origins=*",
    "--disable-blink-features=AutomationControlled", "--disable-popup-blocking"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
CB = f"http://127.0.0.1:{port}"
for _s in range(12):
    try:
        urllib.request.urlopen(f"{CB}/json/version", timeout=3).read(); break
    except Exception: time.sleep(2)
req = urllib.request.Request(f"{CB}/json/new?{urllib.parse.quote(visit, safe='')}", method="PUT")
json.loads(urllib.request.urlopen(req, timeout=20).read())
time.sleep(9)
print("PORT", port, flush=True)

S = {"ws": None, "mid": 0}
def list_pages():
    for _r in range(3):
        try:
            tabs = json.loads(urllib.request.urlopen(f"{CB}/json/list", timeout=15).read())
            return [x for x in tabs if x["type"] == "page" and not x["url"].startswith(("devtools", "chrome-extension"))]
        except Exception:
            time.sleep(3)
    return []
def attach(t):
    try: S["ws"].close()
    except Exception: pass
    S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
    S["mid"] = 0
    S["tab"] = t
def attach_url(sub):
    pages = list_pages()
    hit = [p for p in pages if sub in p["url"]]
    if hit:
        attach(hit[-1]); return hit[-1]["url"]
    return None
def cdp(m, p=None):
    S["mid"] += 1
    S["ws"].send(json.dumps({"id": S["mid"], "method": m, "params": p or {}}))
    while True:
        r = json.loads(S["ws"].recv())
        if r.get("id") == S["mid"]:
            return r
def js(e, ap=False):
    for _ in range(3):
        try:
            r = cdp("Runtime.evaluate", {"expression": e, "returnByValue": True, "awaitPromise": ap})
            return r.get("result", {}).get("result", {}).get("value")
        except Exception:
            try: S["ws"].close()
            except Exception: pass
            time.sleep(2)
            if not attach_url("conix"):
                attach(list_pages()[-1])
    return None
def click(x, y):
    for m in ("mouseMoved", "mousePressed", "mouseReleased"):
        cdp("Input.dispatchMouseEvent", {"type": m, "x": x, "y": y, "button": "left", "clickCount": 1 if m != "mouseMoved" else 0})
        time.sleep(0.15)
def bring_front():
    cdp("Page.bringToFront", {})

# STAGE A: generate
attach_url("shortlink-visit")
gen = None
GENJS = """(function(){const p=location.href;const t=(p.match(/task-[A-Za-z0-9]+/)||[])[0];
const segs=p.split('/');const hex=segs.filter(s=>/^[0-9a-f]{20,}$/.test(s));
const offer=hex.length>=1?hex[hex.length-2]||hex[0]:'';const extid=hex.length>=2?hex[hex.length-1]:hex[0];
return fetch('/api/tasks-share/public/shortlink/generate/'+t+'/'+offer,{method:'POST',credentials:'include',
headers:{'Content-Type':'application/json'},body:JSON.stringify({externalUserId:extid})})
.then(r=>r.text()).then(t2=>t2.slice(0,220)).catch(e=>'ERR:'+e);})()"""
for i in range(3):
    r = js(GENJS, ap=True)
    print("gen:", str(r)[:200], flush=True)
    if r and '"shortenedUrl"' in str(r):
        gen = json.loads(str(r))["shortenedUrl"]; break
    time.sleep(6)
if not gen:
    print("NO GEN"); proc.kill(); sys.exit(1)
print("shortened:", gen, flush=True)
cdp("Page.navigate", {"url": gen})
time.sleep(10)

# STAGE B: 3-stage gate
t0 = time.time()
credited = False
stage_seen = []
while time.time() - t0 < 420 and not credited:
    pages = list_pages()
    for t in pages:
        if "shortlink-confirm" in t["url"] or ("adslab.me" in t["url"] and "shortlink-visit" not in t["url"]):
            attach(t)
            print("*** CREDIT:", t["url"][:110], flush=True)
            print(str(js("document.body.innerText.slice(0,250)")).replace(chr(10), " | "), flush=True)
            credited = True
            break
    if credited: break
    if not attach_url("go.conix.site") and not attach_url("conix.site"):
        print("[!] no conix tab; tabs:", [p["url"][:50] for p in pages], flush=True)
        time.sleep(5); continue
    u = S["tab"]["url"]
    # on final destination? (non-conix)
    if "conix" not in u:
        print("[->] landed:", u[:100], flush=True)
        time.sleep(6); continue
    # prune excess ad tabs (memory)
    pages = list_pages()
    content = [p for p in pages if "conix" not in p["url"] and not p["url"].startswith("chrome://") and "shortlink" not in p["url"]]
    if len(content) > 2:
        for t in content[:-2]:
            try:
                urllib.request.urlopen(f"{CB}/json/close/{t['id']}", timeout=5).read()
                print("  pruned", t["url"][:50], flush=True)
            except Exception: pass
    st_txt = js("(function(){const b=document.getElementById('s1');const g=document.getElementById('goA');return JSON.stringify({s1:b?b.textContent.trim().slice(0,60):null,dis:b?b.disabled:null,goA:g?!g.hidden:false});})()")
    part = js("(document.getElementById('part')||{}).textContent")
    print(f"[gate] {part} | {st_txt}", flush=True)
    st = json.loads(st_txt) if st_txt and st_txt.startswith("{") else {}
    if st.get("goA"):
        # stage complete -> continue
        r = js("document.getElementById('goA').click(); 'GO'")
        print("  continue clicked", flush=True)
        time.sleep(8)
        continue
    s1_ready = st.get("s1") and "Watch the ad" in st.get("s1", "") and not st.get("dis")
    s1_running = st.get("s1") and ("stay" in st.get("s1", "") or "Please wait" in st.get("s1", ""))
    if s1_ready:
        js("(document.getElementById('s1')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
        time.sleep(1)
        bb = js("(function(){const b=document.getElementById('s1');const r=b.getBoundingClientRect();return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2});})()")
        p = json.loads(bb)
        click(p["x"], p["y"])
        print("  s1 clicked (popup should open)", flush=True)
        time.sleep(5)
        pages = list_pages()
        adtabs = [x for x in pages if "conix" not in x["url"] and not x["url"].startswith("chrome://")]
        if adtabs:
            print("  ad tab:", adtabs[-1]["url"][:80], flush=True)
        else:
            print("  NO AD TAB — popup blocked?", flush=True)
            # fallback: open the ad link manually via /json/new
            link = js("(function(){try{const m=document.documentElement.outerHTML.match(/\\\\\"links\\\\\":\\\\[[^\\]]*\\\\\"([^\\\\\"]+)\\\\\"/);return m?m[1]:'';}catch(e){return '';}})()")
            print("  link:", link[:80], flush=True)
        time.sleep(3)
        continue
    if s1_running:
        # gate tab must stay hidden: bring an ad tab (or any non-gate) to front
        pages = list_pages()
        others = [x for x in pages if "conix" not in x["url"]]
        if others:
            try:
                attach(others[-1])
                cdp("Page.bringToFront", {})
            except Exception: pass
            attach_url("go.conix.site") or attach_url("conix.site")
            rem = re.search(r"stay (\d+)s", st.get("s1", "")) or re.search(r"wait (\d+)s", st.get("s1", ""), re.I)
            wait_s = int(rem.group(1)) + 3 if rem else 12
            print(f"  ad tab front; waiting {wait_s}s hidden", flush=True)
            time.sleep(min(wait_s, 32))
        else:
            print("  no ad tab to focus; opening ad link manually", flush=True)
            link = js("(function(){try{return (document.getElementById('s1').onclick?'':'')||'';}catch(e){return '';}})()")
            time.sleep(5)
        # refocus gate to fire visibilitychange -> completeAd
        attach_url("go.conix.site") or attach_url("conix.site")
        bring_front()
        time.sleep(3)
        continue
    time.sleep(4)
print("RESULT:", "CREDITED" if credited else "INCOMPLETE", flush=True)
if credited:
    proc.kill(); subprocess.run(["rm", "-rf", udd], capture_output=True)
else:
    open("/tmp/conix-alive.txt", "w").write(str(port))
