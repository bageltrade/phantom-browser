"""AShort (aruble.net) machine: generate -> /s/{code}/verify x5 (timer + SlideCaptcha) -> finish -> credit.
Park-solve for vision challenges: cap-{tag}.json {"shot","kind"} -> ans-{tag}.json {"tiles":[..]} / {"order":[..]} / {"dx":px}."""
import sys, os, json, time, subprocess, urllib.request, urllib.parse, base64, re, math, random
sys.path.insert(0, "/home/user/phantom-browser")
os.environ.setdefault("DISPLAY", ":99")
import websocket
from faucetz.session import ensure_auth, save
from faucetz.solver import _chrome_bin, _free_port

OFFER = sys.argv[1]
TAG = sys.argv[2] if len(sys.argv) > 2 else "as"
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
def attach_url(sub):
    pages = list_pages()
    hit = [p for p in pages if sub in p["url"]]
    if hit:
        try: S["ws"].close()
        except Exception: pass
        S["ws"] = websocket.create_connection(hit[-1]["webSocketDebuggerUrl"], timeout=25, origin=CB)
        S["mid"] = 0
        S["tab"] = hit[-1]
        return hit[-1]["url"]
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
            if not (attach_url("aruble") or attach_url("adslab") or attach_url("conix")):
                pages = list_pages()
                if pages:
                    try: S["ws"] = websocket.create_connection(pages[-1]["webSocketDebuggerUrl"], timeout=25, origin=CB)
                    except Exception: pass
    return None
def shot(fn):
    d = cdp("Page.captureScreenshot", {"format": "png"})["result"]["data"]
    open(fn, "wb").write(base64.b64decode(d))
def click(x, y):
    for m in ("mouseMoved", "mousePressed", "mouseReleased"):
        cdp("Input.dispatchMouseEvent", {"type": m, "x": x, "y": y, "button": "left", "clickCount": 1 if m != "mouseMoved" else 0})
        time.sleep(0.12)
def human_drag(x0, y0, x1, y1, dur_ms=650):
    """Eased multi-step drag with jitter (trusted events -> widget trace)."""
    steps = max(14, int(dur_ms / 22))
    cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0, "y": y0, "button": "left", "clickCount": 0})
    cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x0, "y": y0, "button": "left", "clickCount": 1})
    time.sleep(0.08)
    for i in range(1, steps + 1):
        t = i / steps
        ease = 0.5 - 0.5 * math.cos(math.pi * t)  # ease-in-out
        jx = random.uniform(-1.2, 1.2) if 0.15 < t < 0.85 else 0
        jy = random.uniform(-1.0, 1.0) if 0.15 < t < 0.85 else 0
        cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "button": "left",
            "x": x0 + (x1 - x0) * ease + jx, "y": y0 + (y1 - y0) * ease + jy, "clickCount": 0})
        time.sleep(dur_ms / 1000 / steps * random.uniform(0.7, 1.4))
    cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x1, "y": y1, "button": "left", "clickCount": 1})

GENJS = """(function(){const p=location.href;const t=(p.match(/task-[A-Za-z0-9]+/)||[])[0];
const segs=p.split('/');const hex=segs.filter(s=>/^[0-9a-f]{20,}$/.test(s));
const offer=hex.length>=1?hex[hex.length-2]||hex[0]:'';const extid=hex.length>=2?hex[hex.length-1]:hex[0];
return fetch('/api/tasks-share/public/shortlink/generate/'+t+'/'+offer,{method:'POST',credentials:'include',
headers:{'Content-Type':'application/json'},body:JSON.stringify({externalUserId:extid})})
.then(r=>r.text()).then(t2=>t2.slice(0,220)).catch(e=>'ERR:'+e);})()"""

# STAGE A: generate
attach_url("shortlink-visit")
gen = None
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

# STAGE B: verify steps
t0 = time.time()
credited = False
steps_done = 0
while time.time() - t0 < 600 and not credited:
    pages = list_pages()
    for t in pages:
        if "shortlink-confirm" in t["url"] or ("adslab.me" in t["url"] and "shortlink-visit" not in t["url"]):
            try: S["ws"].close()
            except Exception: pass
            S["ws"] = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=25, origin=CB)
            S["mid"] = 0
            print("*** CREDIT:", t["url"][:110], flush=True)
            print(str(js("document.body.innerText.slice(0,250)")).replace(chr(10), " | "), flush=True)
            credited = True
            break
    if credited: break
    if not attach_url("aruble"):
        print("[!] no aruble tab; tabs:", [p["url"][:60] for p in pages], flush=True)
        time.sleep(5); continue
    u = S["tab"]["url"]
    m = re.search(r"/s/([A-Za-z0-9]+)/verify", u)
    if not m:
        print("[->] page:", u[:100], flush=True)
        txt = str(js("document.body.innerText.slice(0,220)")).replace(chr(10), " | ")
        print("    ", txt[:160], flush=True)
        time.sleep(6)
        continue
    TOKEN = m.group(1)
    state = js("""(function(){
    const q=id=>document.getElementById(id);
    const vis=el=>el&&el.offsetParent!==null;
    const wraps={slide:vis(q('scSlideWrap')),img:vis(q('scImgWrap')),order:vis(q('scOrderWrap')),least:vis(q('scLeastWrap')),dot:vis(q('scDotWrap')),gate:vis(q('scGateWrap')),ban:vis(q('scBanWrap'))};
    return JSON.stringify({
      url:location.href.slice(-30),
      timer:q('pslsMainMsg')?q('pslsMainMsg').textContent.trim().slice(0,60):null,
      waitW:(function(){const f=q('pslsWaitFill');return f?Math.round(parseFloat(getComputedStyle(f).width)):-1;}),
      capDis:q('pslsCaptchaBtn')?q('pslsCaptchaBtn').disabled:null,
      capTxt:q('pslsCaptchaBtn')?q('pslsCaptchaBtn').textContent.trim().slice(0,30):null,
      advDis:q('pslsAdvanceBtn')?q('pslsAdvanceBtn').disabled:null,
      advHidden:q('pslsAdvanceBtn')?q('pslsAdvanceBtn').hidden:null,
      counter:q('pslsCaptchaDone')?q('pslsCaptchaDone').textContent:null,
      modalOpen:!!(document.querySelector('.sc-overlay')&&document.querySelector('.sc-overlay').classList.contains('open')),
      wraps:wraps,
      sub:(q('scSubtitle')||{}).textContent,
      stat:(document.querySelector('.sc-status')||{}).textContent
    });})()""")
    d = json.loads(state) if state and state.startswith("{") else {}
    print(f"[step{steps_done+1}] t={int(time.time()-t0)} timer={d.get('timer')} waitW={d.get('waitW')} cap={d.get('capTxt')}/{d.get('capDis')} adv={d.get('advHidden')}/{d.get('advDis')} cnt={d.get('counter')} modal={d.get('modalOpen')} wraps={[k for k,v in (d.get('wraps') or {}).items() if v]}", flush=True)
    # adblock message?
    if "adblock" in str(d.get("timer", "")).lower():
        print("ADBLOCK BLOCK — abort", flush=True); break
    # advance available?
    if d.get("advHidden") is False and not d.get("advDis"):
        js("document.getElementById('pslsAdvanceBtn').click()")
        print("  advance clicked", flush=True)
        time.sleep(6)
        continue
    # modal open -> solve by type (FIRST — capBtn stays enabled while modal open)
    if d.get("modalOpen"):
        wraps = d.get("wraps") or {}
        sub = str(d.get("sub", ""))
        if wraps.get("gate") or "press" in sub.lower() or "hold" in sub.lower():
            hb = js("""(function(){const b=document.getElementById('scGateBtn');if(!b)return 'NO';const r=b.getBoundingClientRect();return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2,hint:(document.getElementById('scGateHint')||{}).textContent});})()""")
            if hb and hb != "NO":
                p = json.loads(hb)
                cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": p["x"], "y": p["y"], "button": "left", "clickCount": 0})
                cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1})
                time.sleep(2.0)
                cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1})
                print("  gate pressed+held hint=%s" % str(p.get("hint"))[:50], flush=True)
                time.sleep(4)
            else:
                print("  gate btn missing", flush=True)
                time.sleep(3)
            continue
        if wraps.get("slide"):
            tz = js("""(function(){const z=document.querySelector('.sc-target-zone');const h=document.getElementById('scHandle');
            if(!h)return JSON.stringify({miss:'handle'});
            if(!z)return JSON.stringify({miss:'zone',sub:(document.getElementById('scSubtitle')||{}).textContent});
            const rt=h.parentElement.getBoundingClientRect();const rh=h.getBoundingClientRect();const zs=z.getBoundingClientRect();
            if(rt.width<10)return JSON.stringify({miss:'zero-track'});
            return JSON.stringify({hx:rh.x+rh.width/2,hy:rh.y+rh.height/2,zx:zs.x+zs.width/2,zy:zs.y+zs.height/2});})()""")
            ok = tz and tz.startswith("{") and "miss" not in tz
            if ok:
                p = json.loads(tz)
                if p["zx"] > 20:
                    human_drag(p["hx"], p["hy"], p["zx"], p["zy"])
                    print(f"  slide dragged to {p['zx']:.0f}", flush=True)
                    time.sleep(5)
                    continue
            print("  slide not ready:", str(tz)[:110], flush=True)
            time.sleep(4)
            if not js("!!document.querySelector('.sc-target-zone')"):
                cls = js("(function(){const b=document.getElementById('scClose');if(b){b.click();return 'CLOSED';}return 'NOCLOSE';})()")
                print("  modal reset:", cls, flush=True)
                time.sleep(3)
            continue
        if wraps.get("img"):
            st_rect = js("""(function(){const s=document.getElementById('scImgStage');const h=document.getElementById('scImgHandle');
            if(!s)return 'NO';const rs=s.getBoundingClientRect();const rh2=h?h.getBoundingClientRect():null;
            return JSON.stringify({sx:rs.x,sy:rs.y,w:rs.width,h:rs.height,hx:rh2?rh2.x+rh2.width/2:null,hy:rh2?rh2.y+rh2.height/2:null});})()""")
            if st_rect and st_rect != "NO":
                p = json.loads(st_rect)
                shot(f"/home/user/gate-capture/as-img-{TAG}.png")
                open(f"/home/user/cap-{TAG}.json", "w").write(json.dumps({"shot": f"/home/user/gate-capture/as-img-{TAG}.png", "kind": "img_slide", "rect": p}))
                if os.path.exists(f"/home/user/ans-{TAG}.json"): os.remove(f"/home/user/ans-{TAG}.json")
                print(f"  PARKED img puzzle rect={p['w']:.0f}x{p['h']:.0f}", flush=True)
                got = None; t1 = time.time()
                while time.time() - t1 < 420:
                    time.sleep(3)
                    if os.path.exists(f"/home/user/ans-{TAG}.json"):
                        try: got = json.loads(open(f"/home/user/ans-{TAG}.json").read()); break
                        except Exception: pass
                if got and "dx" in got:
                    human_drag(p["hx"], p["hy"], p["hx"] + got["dx"], p["hy"])
                    print("  img dragged dx=", got["dx"], flush=True)
                    time.sleep(4)
                else:
                    print("  no answer", flush=True)
            continue
        if wraps.get("order") or wraps.get("least") or wraps.get("dot"):
            area = js("""(function(){const a=document.getElementById('scDotArea')||document.getElementById('scOrderGrid')||document.getElementById('scLeastGrid');
            if(!a)return 'NO';const r=a.getBoundingClientRect();return JSON.stringify({x:r.x,y:r.y,w:r.width,h:r.height});})()""")
            shot(f"/home/user/gate-capture/as-icons-{TAG}.png")
            kind = "order" if wraps.get("order") else ("least" if wraps.get("least") else "dot")
            open(f"/home/user/cap-{TAG}.json", "w").write(json.dumps({"shot": f"/home/user/gate-capture/as-icons-{TAG}.png", "kind": kind, "rect": area}))
            if os.path.exists(f"/home/user/ans-{TAG}.json"): os.remove(f"/home/user/ans-{TAG}.json")
            print(f"  PARKED {kind} area={area}", flush=True)
            got = None; t1 = time.time()
            while time.time() - t1 < 420:
                time.sleep(3)
                if os.path.exists(f"/home/user/ans-{TAG}.json"):
                    try: got = json.loads(open(f"/home/user/ans-{TAG}.json").read()); break
                    except Exception: pass
            if got:
                if kind == "dot" and "x" in got and area and area != "NO":
                    A = json.loads(area) if isinstance(area, str) else area
                    px = A["x"] + got["x"] / 100 * A["w"]; py = A["y"] + got["y"] / 100 * A["h"]
                    dp = js("""(function(){const d=document.getElementById('scDot');if(!d)return 'NO';const r=d.getBoundingClientRect();return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2});})()""")
                    if dp and dp != "NO":
                        P = json.loads(dp)
                        human_drag(P["x"], P["y"], px, py)
                        print(f"  dot dragged to {px:.0f},{py:.0f}", flush=True)
                elif "order" in got:
                    A = json.loads(area) if isinstance(area, str) else area
                    for it in got["order"]:
                        px = A["x"] + it[0] / 100 * A["w"]; py = A["y"] + it[1] / 100 * A["h"]
                        click(px, py)
                        time.sleep(0.5)
                    print("  order clicked", flush=True)
                elif "least" in got:
                    A = json.loads(area) if isinstance(area, str) else area
                    px = A["x"] + got["least"][0] / 100 * A["w"]; py = A["y"] + got["least"][1] / 100 * A["h"]
                    click(px, py)
                    print("  least clicked", flush=True)
                time.sleep(4)
            continue
        print("  modal open, no known wrap; sub:", sub[:60], flush=True)
        time.sleep(3)
        continue
    # captcha button ready (modal not open)?
    if d.get("capDis") is False and "Verified" not in str(d.get("capTxt", "")):
        js("(document.getElementById('pslsCaptchaBtn')||{scrollIntoView:function(){}}).scrollIntoView({block:'center'})")
        js("document.getElementById('pslsCaptchaBtn').click()")
        print("  captcha opened", flush=True)
        time.sleep(3)
        continue
    # wait state
    time.sleep(4)
print("RESULT:", "CREDITED" if credited else "INCOMPLETE", flush=True)
if credited:
    proc.kill(); subprocess.run(["rm", "-rf", udd], capture_output=True)
else:
    open("/tmp/ashort-alive.txt", "w").write(str(port))
