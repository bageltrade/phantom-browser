"""Horror-chain machine: partner link -> adslab visit (cookies) -> in-page generate -> aradmag gate -> splash -> credit."""
import sys, os, json, time, subprocess, urllib.request, base64, re
sys.path.insert(0, "/home/user/phantom-browser")
os.environ.setdefault("DISPLAY", ":99")
import websocket
from faucetz.session import ensure_auth, save
from faucetz.solver import _chrome_bin, _free_port

OFFER = sys.argv[1]
TASK = "task-kA0z6hCCanZy"

c, a = ensure_auth()
st, body, loc = c.request("GET", f"/shortlinks/partner/adslab/{OFFER}", referer="/shortlinks/partner")
save(c)
visit_url = str(loc)
print("partner:", visit_url[:90], flush=True)
if not visit_url.startswith("http"):
    print("NO PARTNER LINK (depleted?)"); sys.exit(1)

port = _free_port()
udd = f"/tmp/ride-{port}"
proc = subprocess.Popen([_chrome_bin(), f"--remote-debugging-port={port}", f"--user-data-dir={udd}",
    "--no-first-run", "--disable-gpu", "--window-size=1366,768", "--remote-allow-origins=*"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
time.sleep(4)
CBase = f"http://127.0.0.1:{port}"
req = urllib.request.Request(f"{CBase}/json/new?{visit_url}", method="PUT")
json.loads(urllib.request.urlopen(req, timeout=15).read())
time.sleep(12)

_STATE = {"ws": None, "mid": 0}
def connect():
    for _try in range(4):
        try:
            tabs = json.loads(urllib.request.urlopen(f"{CBase}/json/list", timeout=8).read())
            pages = [x for x in tabs if x["type"] == "page" and not x["url"].startswith(("chrome://", "devtools"))]
            t = pages[-1]
            _STATE["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CBase)
            _STATE["mid"] = 0
            _STATE["url"] = t["url"]
            return _STATE["ws"], _STATE
        except Exception as e:
            print("  conn retry:", str(e)[:60], flush=True)
            time.sleep(3)
    raise RuntimeError("no page tab")

def _cdp(m, p=None):
    _STATE["mid"] += 1
    _STATE["ws"].send(json.dumps({"id": _STATE["mid"], "method": m, "params": p or {}}))
    while True:
        r = json.loads(_STATE["ws"].recv())
        if r.get("id") == _STATE["mid"]:
            return r

def js(cdp_state, expr, ap=False):
    for _try in range(3):
        try:
            r = _cdp("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": ap})
            return r.get("result", {}).get("result", {}).get("value")
        except (websocket.WebSocketConnectionClosedException, websocket.WebSocketTimeoutException, BrokenPipeError, OSError):
            try: _STATE["ws"].close()
            except Exception: pass
            time.sleep(2)
            connect()
    return None

ws, cdp = connect()
u = js(cdp, "location.href") or ""
print("landed:", u[:90], flush=True)

# STAGE 0: adslab shortlink page — wait countdown, in-page generate
if "adslab.me" in u:
    t0 = time.time()
    gen = None
    while time.time() - t0 < 75 and not gen:
        time.sleep(5)
        r = js(cdp, """(function(){const p=location.href;const t=(p.match(/task-[A-Za-z0-9]+/)||[])[0];
        const segs=p.split('/');const hex=segs.filter(s=>/^[0-9a-f]{20,}$/.test(s));
        const offer=hex.length>=1?hex[hex.length-2]||hex[0]:'';const extid=hex.length>=2?hex[hex.length-1]:hex[0];
        if(!t||!offer)return Promise.resolve('PARSE_FAIL');
        return fetch('/api/tasks-share/public/shortlink/generate/'+t+'/'+offer,{method:'POST',credentials:'include',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({externalUserId:extid})})
        .then(r=>r.text()).then(t2=>t2.slice(0,220)).catch(e=>'ERR:'+e);})()""", ap=True)
        print("  gen try:", r, flush=True)
        if r and '"shortenedUrl"' in str(r):
            gen = json.loads(r)["shortenedUrl"]
    if not gen:
        print("GEN FAILED"); proc.kill(); sys.exit(1)
    print("shortened:", gen, flush=True)
    js(cdp, f"window.location.href='{gen}'")
    time.sleep(8)
    try: _STATE["ws"].close()
    except Exception: pass
    connect()
    u = js(cdp, "location.href") or ""
    print("now:", u[:90], flush=True)

# STAGE 1: aradmag step gate
for rnd in range(6):
    u = js(cdp, "location.href") or ""
    if "aradmag" not in u and "go.php" not in u:
        break
    step = js(cdp, "(document.querySelector('#stepForm input[name=step]')||{}).value") or "?"
    print(f"gate step={step}", flush=True)
    js(cdp, "document.body.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Shift'}))")
    dis = None
    for i in range(12):
        time.sleep(2)
        dis = js(cdp, "document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
        if dis is False: break
    if dis is not False:
        for attempt in range(4):
            time.sleep(2)
            js(cdp, "(document.querySelector('.captcha-box')||document.querySelector('.g-recaptcha')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
            time.sleep(1.5)
            b = js(cdp, """(function(){const f=document.querySelector('.g-recaptcha iframe');if(!f)return 'NO';
            const r=f.getBoundingClientRect();return JSON.stringify({x:r.x+26,y:r.y+26,vis:r.y>0&&r.y<700});})()""")
            if not b or b == "NO":
                time.sleep(3); continue
            p = json.loads(b)
            if not p.get("vis"):
                print("  widget offscreen at", p, flush=True); time.sleep(2); continue
            for m in ("mouseMoved", "mousePressed", "mouseReleased"):
                _cdp("Input.dispatchMouseEvent", {"type": m, "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1 if m != "mouseMoved" else 0})
                time.sleep(0.15)
            print("  recaptcha try %d at %d,%d" % (attempt + 1, p["x"], p["y"]), flush=True)
            time.sleep(5)
            tok = js(cdp, "(document.getElementById('g-recaptcha-response')||{}).value ? 'HAS_TOKEN' : 'EMPTY'")
            if tok == "HAS_TOKEN":
                print("  TOKEN OK", flush=True); break
            # challenge grid opened -> interactive solve loop
            TAG = OFFER[:8]
            for rnd in range(1, 4):
                js(cdp, "(document.querySelector('.g-recaptcha iframe[title*=\'recaptcha challenge\'],iframe[title*=\'challenge\'])||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
                time.sleep(1.5)
                rect = js(cdp, """(function(){const fs=[...document.querySelectorAll('iframe')].filter(f=>(f.title||'').includes('challenge')||f.src.includes('bframe'));
                if(!fs.length)return 'NO';const r=fs[0].getBoundingClientRect();
                return JSON.stringify({x:r.x,y:r.y,w:r.width,h:r.height});})()""")
                shot = _cdp("Page.captureScreenshot", {"format": "png"})["result"]["data"]
                open(f"/home/user/gate-capture/rc-{TAG}-r{rnd}.png", "wb").write(base64.b64decode(shot))
                meta = {"round": rnd, "rect": rect, "shot": f"rc-{TAG}-r{rnd}.png"}
                open(f"/home/user/cap-{TAG}.json", "w").write(json.dumps(meta))
                ansf = f"/home/user/ans-{TAG}.json"
                if os.path.exists(ansf): os.remove(ansf)
                print(f"  PARKED for solve r{rnd} (rect={rect})", flush=True)
                got = None
                t0 = time.time()
                while time.time() - t0 < 720:
                    time.sleep(3)
                    if os.path.exists(ansf):
                        try:
                            got = json.loads(open(ansf).read()); break
                        except Exception: pass
                if not got or "tiles" not in got:
                    print("  no answer, abort", flush=True); break
                tiles = got["tiles"]
                if rect and rect != "NO":
                    R = json.loads(rect)
                    # 3x3 default pitch 129.7 origin (70,189); 4x4 pitch ~97 origin (55,190)
                    n = 4 if any(isinstance(t, list) and max(t) >= 3 for t in tiles) else 3
                    pitch = {3: 129.7, 4: 97.0}[n]
                    ox, oy = {3: (70, 189), 4: (55, 190)}[n]
                    for t in tiles:
                        r_, c_ = t
                        tx = R["x"] + ox + c_ * pitch
                        ty = R["y"] + oy + r_ * pitch
                        _cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": tx, "y": ty, "button": "left", "clickCount": 0})
                        _cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": tx, "y": ty, "button": "left", "clickCount": 1})
                        _cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": tx, "y": ty, "button": "left", "clickCount": 1})
                        time.sleep(0.4)
                    print("  tiles clicked:", tiles, flush=True)
                    time.sleep(1)
                    vx, vy = R["x"] + 356, R["y"] + 551
                    _cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": vx, "y": vy, "button": "left", "clickCount": 1})
                    _cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": vx, "y": vy, "button": "left", "clickCount": 1})
                    print("  VERIFY clicked", flush=True)
                    time.sleep(7)
                tok = js(cdp, "(document.getElementById('g-recaptcha-response')||{}).value ? 'HAS_TOKEN' : 'EMPTY'")
                print("  token after round:", tok, flush=True)
                if tok == "HAS_TOKEN":
                    break
        dis = js(cdp, "document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
        if dis is not False:
            print("  LOCKED at step", step, flush=True)
            time.sleep(8)
            try: ws.close()
            except Exception: pass
            ws, cdp = connect()
            continue
    js(cdp, "document.getElementById('continueBtn').click()")
    print("  continue clicked", flush=True)
    time.sleep(6)
    try: _STATE["ws"].close()
    except Exception: pass
    connect()

# STAGE 2+3: splash go-link + credit watch
t0 = time.time()
done = False
while time.time() - t0 < 110 and not done:
    u = js(cdp, "location.href") or ""
    if "shortlink-confirm" in u or "adslab.me" in u:
        print("*** CREDIT:", u[:110], flush=True)
        print(js(cdp, "document.body.innerText.slice(0,300)"), flush=True)
        done = True
        break
    if js(cdp, "!!document.getElementById('go-link')"):
        js(cdp, "window.blurred=false; try{window.onfocus()}catch(e){}")
        r = js(cdp, """fetch('/links/go',{method:'POST',credentials:'include',
         headers:{'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','X-Requested-With':'XMLHttpRequest','Accept':'application/json, text/javascript, */*; q=0.01'},
         referrer:location.href, body:new URLSearchParams(new FormData(document.getElementById('go-link'))).toString()})
         .then(r=>r.text()).then(t=>t.slice(0,300)).catch(e=>'ERR:'+e)""", ap=True)
        print("go-link:", r, flush=True)
        if r and '"url":"' in str(r) and 'error' not in str(r)[:30]:
            m = re.search(r'"url":"(.*?)"', str(r))
            if m:
                dest = m.group(1).replace("\\/", "/")
                js(cdp, f"window.location.href='{dest}'")
                time.sleep(8)
                try: _STATE["ws"].close()
                except Exception: pass
                connect()
                continue
    time.sleep(6)
proc.kill(); subprocess.run(["rm", "-rf", udd], capture_output=True)
print("RESULT:", "CREDITED" if done else "INCOMPLETE")
