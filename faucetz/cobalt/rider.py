"""Attach to existing chrome CDP port and drive aradmag gate + adlinkfly splash + credit. Park-capable."""
import sys, os, json, time, base64, re, urllib.request, websocket

PORT = int(sys.argv[1]); TAG = sys.argv[2] if len(sys.argv) > 2 else "live"
CB = f"http://127.0.0.1:{PORT}"
S = {"ws": None, "mid": 0}

def connect():
    for _ in range(5):
        try:
            tabs = json.loads(urllib.request.urlopen(f"{CB}/json/list", timeout=8).read())
            t = [x for x in tabs if x["type"] == "page" and not x["url"].startswith(("chrome://", "devtools"))][-1]
            S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
            S["mid"] = 0
            return
        except Exception as e:
            print("conn retry:", str(e)[:50], flush=True); time.sleep(3)
    raise RuntimeError("no tab")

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
            time.sleep(2); connect()
    return None

def click(x, y):
    cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "left", "clickCount": 0})
    cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
    time.sleep(0.4)

connect()
t0 = time.time()
credited = False
while time.time() - t0 < 1500 and not credited:
    u = js("location.href") or ""
    # --- credit page ---
    if "shortlink-confirm" in u or ("adslab.me" in u and "shortlink-visit" not in u):
        print("*** CREDIT:", u[:110], flush=True)
        print(str(js("document.body.innerText.slice(0,300)")).replace(chr(10), " | "), flush=True)
        credited = True
        break
    # --- aradmag gate ---
    if "aradmag" in u or "go.php" in u:
        step = js("(document.querySelector('#stepForm input[name=step]')||{}).value") or "?"
        print(f"[gate] step={step} t={int(time.time()-t0)}s", flush=True)
        js("document.body.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Shift'}))")
        dis = None
        for i in range(12):
            time.sleep(2)
            dis = js("document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
            if dis is False: break
        if dis is not False:
            # recaptcha path
            js("(document.querySelector('.captcha-box')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
            time.sleep(1.5)
            a = js("""(function(){const f=document.querySelector('.g-recaptcha iframe');if(!f)return 'NO';
            const r=f.getBoundingClientRect();return JSON.stringify({x:r.x+26,y:r.y+26});})()""")
            if a and a != "NO":
                p = json.loads(a)
                click(p["x"], p["y"])
                print("[gate] anchor clicked", flush=True)
                time.sleep(6)
            tok = js("(document.getElementById('g-recaptcha-response')||{}).value ? 'HAS_TOKEN' : 'EMPTY'")
            if tok != "HAS_TOKEN":
                rect = js("""(function(){const fs=[...document.querySelectorAll('iframe')].filter(f=>(f.title||'').includes('challenge')||f.src.includes('bframe'));
                if(!fs.length)return 'NO';const r=fs[0].getBoundingClientRect();return JSON.stringify({x:r.x,y:r.y});})()""")
                print("[gate] bframe:", rect, flush=True)
                if rect and rect != "NO":
                    R = json.loads(rect)
                    if not (0 < R["y"] < 700):
                        js("(document.querySelector('.captcha-box')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
                        time.sleep(1.5)
                        a2 = js("""(function(){const f=document.querySelector('.g-recaptcha iframe');if(!f)return 'NO';
                        const r=f.getBoundingClientRect();return JSON.stringify({x:r.x+26,y:r.y+26});})()""")
                        if a2 and a2 != "NO":
                            p2 = json.loads(a2); click(p2["x"], p2["y"]); time.sleep(6)
                            rect = js("""(function(){const fs=[...document.querySelectorAll('iframe')].filter(f=>(f.title||'').includes('challenge')||f.src.includes('bframe'));
                            if(!fs.length)return 'NO';const r=fs[0].getBoundingClientRect();return JSON.stringify({x:r.x,y:r.y});})()""")
                            R = json.loads(rect) if rect and rect != "NO" else R
                    if 0 < R["y"] < 700:
                        shot = cdp("Page.captureScreenshot", {"format": "png"})["result"]["data"]
                        fn = f"/home/user/gate-capture/park-{TAG}-{int(time.time())}.png"
                        open(fn, "wb").write(base64.b64decode(shot))
                        open(f"/home/user/cap-{TAG}.json", "w").write(json.dumps({"shot": fn, "rect": R}))
                        if os.path.exists(f"/home/user/ans-{TAG}.json"): os.remove(f"/home/user/ans-{TAG}.json")
                        print(f"[gate] PARKED {fn} rect={R}", flush=True)
                        got = None; t1 = time.time()
                        while time.time() - t1 < 600:
                            time.sleep(3)
                            if os.path.exists(f"/home/user/ans-{TAG}.json"):
                                try: got = json.loads(open(f"/home/user/ans-{TAG}.json").read()); break
                                except Exception: pass
                        if got and got.get("tiles"):
                            ox, oy, pitch = R["x"] + 69, R["y"] + 191, 129.7
                            for t in got["tiles"]:
                                click(ox + t[1] * pitch, oy + t[0] * pitch)
                            time.sleep(1)
                            click(R["x"] + 355, R["y"] + 552)
                            print("[gate] solved+verified:", got["tiles"], flush=True)
                            time.sleep(8)
                        else:
                            print("[gate] no answer in time", flush=True)
            dis = js("document.getElementById('continueBtn') ? document.getElementById('continueBtn').disabled : null")
        if dis is False:
            js("document.getElementById('continueBtn').click()")
            print("[gate] continue clicked", flush=True)
            time.sleep(7)
        else:
            time.sleep(5)
        continue
    # --- adlinkfly splash ---
    if js("!!document.getElementById('go-link')"):
        for _w in range(10):
            dis_lnk = js("!!document.querySelector('a.get-link.disabled')")
            if not dis_lnk:
                break
            time.sleep(2)
        print('[splash] get-link unlocked', flush=True)
        time.sleep(2)
        js("window.blurred=false; try{window.onfocus()}catch(e){}")
        r = js("""fetch('/links/go',{method:'POST',credentials:'include',
        headers:{'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','X-Requested-With':'XMLHttpRequest','Accept':'application/json, text/javascript, */*; q=0.01'},
        referrer:location.href, body:new URLSearchParams(new FormData(document.getElementById('go-link'))).toString()})
        .then(r=>r.text()).then(t=>t.slice(0,300)).catch(e=>'ERR:'+e)""", ap=True)
        print("[splash] go-link:", str(r)[:180], flush=True)
        m = re.search(r'"url":"(.*?)"', str(r))
        if m:
            dest = m.group(1).replace("\\/", "/")
            js(f"window.location.href='{dest}'")
            time.sleep(8)
        continue
    time.sleep(6)
print("RIDER DONE:", "CREDITED" if credited else "timeout")
