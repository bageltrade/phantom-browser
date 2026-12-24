"""Generic chain machine: partner visit -> generate -> follow chain across tabs (multi-tab aware)."""
import sys, os, json, time, subprocess, urllib.request, base64, re, random
sys.path.insert(0, "/home/user/phantom-browser")
os.environ.setdefault("DISPLAY", ":99")
import websocket
from faucetz.session import ensure_auth, save
from faucetz.solver import _chrome_bin, _free_port

OFFER = sys.argv[1]
TAG = sys.argv[2] if len(sys.argv) > 2 else OFFER[:6]
TASK = "task-kA0z6hCCanZy"

c, a = ensure_auth()
st, body, loc = c.request("GET", f"/shortlinks/partner/adslab/{OFFER}", referer="/shortlinks")
save(c)
visit = str(loc)
print("partner:", visit[:90], flush=True)
if not visit.startswith("http"):
    print("NO LINK"); sys.exit(1)

port = _free_port()
udd = f"/tmp/ride-{port}"
proc = subprocess.Popen([_chrome_bin(), f"--remote-debugging-port={port}", f"--user-data-dir={udd}",
    "--no-first-run", "--disable-gpu", "--window-size=1366,768", "--remote-allow-origins=*",
    "--disable-blink-features=AutomationControlled"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
CB = f"http://127.0.0.1:{port}"
for _s in range(12):
    try:
        urllib.request.urlopen(f"{CB}/json/version", timeout=3).read(); break
    except Exception: time.sleep(2)
req = urllib.request.Request(f"{CB}/json/new?{urllib.parse.quote(visit, safe='') if hasattr(urllib,'parse') else visit}", method="PUT")
json.loads(urllib.request.urlopen(req, timeout=20).read())
time.sleep(10)
print("PORT", port, flush=True)

S = {"ws": None, "mid": 0}
def list_pages():
    tabs = json.loads(urllib.request.urlopen(f"{CB}/json/list", timeout=8).read())
    return [x for x in tabs if x["type"] == "page" and not x["url"].startswith(("devtools", "chrome-extension"))]

def pick(pages):
    # prefer content tabs over newtab
    content = [p for p in pages if not p["url"].startswith("chrome://")]
    return (content[-1] if content else pages[-1])

def connect():
    for _ in range(5):
        try:
            t = pick(list_pages())
            S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
            S["mid"] = 0
            S["tab"] = t
            return t["url"]
        except Exception:
            time.sleep(3)
    raise RuntimeError("no tab")

def cdp(m, p=None):
    S["mid"] += 1
    S["ws"].send(json.dumps({"id": S["mid"], "method": m, "params": p or {}}))
    while True:
        r = json.loads(S["ws"].recv())
        if r.get("id") == S["mid"]:
            return r

def js(e, ap=False, all_tabs=False):
    for attempt in range(3):
        try:
            r = cdp("Runtime.evaluate", {"expression": e, "returnByValue": True, "awaitPromise": ap})
            return r.get("result", {}).get("result", {}).get("value")
        except Exception:
            try: S["ws"].close()
            except Exception: pass
            time.sleep(2)
            try: connect()
            except Exception: return None
    return None

def click(x, y):
    for m in ("mouseMoved", "mousePressed", "mouseReleased"):
        cdp("Input.dispatchMouseEvent", {"type": m, "x": x, "y": y, "button": "left", "clickCount": 1 if m != "mouseMoved" else 0})
        time.sleep(0.15)

GENJS = """(function(){const p=location.href;const t=(p.match(/task-[A-Za-z0-9]+/)||[])[0];
const segs=p.split('/');const hex=segs.filter(s=>/^[0-9a-f]{20,}$/.test(s));
const offer=hex.length>=1?hex[hex.length-2]||hex[0]:'';const extid=hex.length>=2?hex[hex.length-1]:hex[0];
return fetch('/api/tasks-share/public/shortlink/generate/'+t+'/'+offer,{method:'POST',credentials:'include',
headers:{'Content-Type':'application/json'},body:JSON.stringify({externalUserId:extid})})
.then(r=>r.text()).then(t2=>t2.slice(0,220)).catch(e=>'ERR:'+e);})()"""

# resource hardening: block heavy types
try:
    cdp("Network.enable", {})
    cdp("Network.setBlockedURLs", {"urls": ["*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.woff", "*.woff2", "*.mp4", "*.mp3", "*font*"]})
    print("[hard] resource block on", flush=True)
except Exception as e:
    print("[hard] skip:", str(e)[:50], flush=True)
u = connect()
print("landed:", u[:90], flush=True)
# STAGE A: generate (fresh)
gen = None
if "adslab.me" in (js("location.href") or ""):
    for i in range(3):
        r = js(GENJS, ap=True)
        print("gen:", str(r)[:200], flush=True)
        if r and '"shortenedUrl"' in str(r):
            gen = json.loads(str(r))["shortenedUrl"]
            break
        time.sleep(7)
if not gen:
    print("NO GEN"); proc.kill(); sys.exit(1)
print("shortened:", gen, flush=True)

# navigate: find tab with adslab, navigate it
for t in list_pages():
    if "adslab.me" in t["url"]:
        S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
        S["mid"] = 0
        cdp("Page.navigate", {"url": gen})
        break
time.sleep(10)

# STAGE B: ride loop
t0 = time.time()
credited = False
while time.time() - t0 < 420 and not credited:
    try:
        pages = list_pages()
    except Exception:
        time.sleep(4); continue
    # any credit tab?
    for t in pages:
        if "shortlink-confirm" in t["url"] or ("adslab.me" in t["url"] and "shortlink-visit" not in t["url"]):
            S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
            S["mid"] = 0
            print("*** CREDIT:", t["url"][:110], flush=True)
            print(str(js("document.body.innerText.slice(0,250)")).replace(chr(10), " | "), flush=True)
            credited = True
            break
    if credited: break
    t = pick(pages)
    try:
        S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
        S["mid"] = 0
    except Exception:
        time.sleep(3); continue
    u = t["url"]
    if u.startswith("chrome://"):
        # chain died to newtab — re-park on last known content URL if any
        content = [p for p in pages if not p["url"].startswith("chrome://")]
        if not content:
            print("[!] all tabs chrome:// — chain lost", flush=True)
            break
        time.sleep(4); continue
    if "aradmag" in u or "go.php" in u:
        # aradmag gate (proven)
        step = js("(document.querySelector('#stepForm input[name=step]')||{}).value") or "?"
        print(f"[gate] step={step}", flush=True)
        js("document.body.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Shift'}))")
        dis = None
        for i in range(12):
            time.sleep(2)
            dis = js("document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
            if dis is False: break
        if dis is not False:
            js("(document.querySelector('.captcha-box')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
            time.sleep(1.5)
            aa = js("""(function(){const f=document.querySelector('.g-recaptcha iframe');if(!f)return 'NO';
            const r=f.getBoundingClientRect();return JSON.stringify({x:r.x+26,y:r.y+26});})()""")
            if aa and aa != "NO":
                p = json.loads(aa)
                click(p["x"], p["y"])
                print("[gate] anchor clicked", flush=True)
                time.sleep(6)
            tok = js("(document.getElementById('g-recaptcha-response')||{}).value ? 'HAS_TOKEN' : 'EMPTY'")
            if tok != "HAS_TOKEN":
                rect = js("""(function(){const fs=[...document.querySelectorAll('iframe')].filter(f=>(f.title||'').includes('challenge')||f.src.includes('bframe'));
                if(!fs.length)return 'NO';const r=fs[0].getBoundingClientRect();return JSON.stringify({x:r.x,y:r.y});})()""")
                if rect and rect != "NO":
                    R = json.loads(rect)
                    if 0 < R["y"] < 700:
                        shot = cdp("Page.captureScreenshot", {"format": "png"})["result"]["data"]
                        fn = f"/home/user/gate-capture/park-{TAG}-{int(time.time())}.png"
                        open(fn, "wb").write(base64.b64decode(shot))
                        open(f"/home/user/cap-{TAG}.json", "w").write(json.dumps({"shot": fn, "rect": R}))
                        if os.path.exists(f"/home/user/ans-{TAG}.json"): os.remove(f"/home/user/ans-{TAG}.json")
                        print(f"[gate] PARKED {fn}", flush=True)
                        got = None; t1 = time.time()
                        while time.time() - t1 < 480:
                            time.sleep(3)
                            if os.path.exists(f"/home/user/ans-{TAG}.json"):
                                try: got = json.loads(open(f"/home/user/ans-{TAG}.json").read()); break
                                except Exception: pass
                        if got and got.get("tiles"):
                            ox, oy, pitch = R["x"] + 69, R["y"] + 191, 129.7
                            for tt in got["tiles"]:
                                click(ox + tt[1] * pitch, oy + tt[0] * pitch)
                            time.sleep(1)
                            click(R["x"] + 355, R["y"] + 552)
                            print("[gate] solved:", got["tiles"], flush=True)
                            time.sleep(8)
            dis = js("document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
        if dis is False:
            js("document.getElementById('continueBtn').click()")
            print("[gate] continue", flush=True)
            time.sleep(7)
        continue
    if js("!!document.getElementById('go-link')"):
        for _w in range(10):
            if not js("!!document.querySelector('a.get-link.disabled')"): break
            time.sleep(2)
        js("window.blurred=false; try{window.onfocus()}catch(e){}")
        r = js("""fetch('/links/go',{method:'POST',credentials:'include',
        headers:{'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','X-Requested-With':'XMLHttpRequest','Accept':'application/json, text/javascript, */*; q=0.01'},
        referrer:location.href, body:new URLSearchParams(new FormData(document.getElementById('go-link'))).toString()})
        .then(r=>r.text()).then(t=>t.slice(0,250)).catch(e=>'ERR:'+e)""", ap=True)
        print("[splash] go-link:", str(r)[:220], flush=True)
        m = re.search(r'"url":"(.*?)"', str(r))
        if m:
            js(f"window.location.href='{m.group(1).replace(chr(92)+chr(47), '/')}'")
            time.sleep(8)
        continue
    # unknown provider: log + click + capture first view
    txt = str(js("document.body.innerText.slice(0,200)")).replace(chr(10), " | ")
    if int(time.time() - t0) % 21 < 8:
        h = js("document.documentElement.outerHTML") or ""
        if len(h) > 3000:
            fn = f"/home/user/gate-{TAG}-{re.sub(r'https?://([^/]+).*', chr(92)+chr(49), u).replace('.','_')}.html"
            if not os.path.exists(fn):
                open(fn, "w").write(h)
                print("   saved", fn, len(h), flush=True)
    print(f"[{int(time.time()-t0)}s] {u[:80]}\n     {txt[:150]}", flush=True)
    rr = js("""(function(){const els=[...document.querySelectorAll('a,button')];
    const hit=els.find(e=>{const t=((e.textContent||'')+' '+(e.id||'')).toLowerCase();
    return (/continue|proceed|next|get link|verify|open|click here/i.test(t))&&t.length<60&&!(e.disabled);});
    if(!hit)return 'NO';hit.click();return 'CLICK';})()""")
    if rr and rr != "NO":
        print("   ->", rr, flush=True)
    time.sleep(7)
print("RIDE RESULT:", "CREDITED" if credited else "INCOMPLETE", flush=True)
if not credited:
    open("/tmp/ride-port-alive.txt", "w").write(str(port))
else:
    proc.kill(); subprocess.run(["rm", "-rf", udd], capture_output=True)
