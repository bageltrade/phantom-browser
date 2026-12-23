"""phantom-browser server v0.3.0: multi-container stealth browsing + MCP.

REST-style JSON API + Model Context Protocol over HTTP (POST /mcp) and stdio
(python3 -m phantom.mcp_server). Same engine, same containers.

  Containers:   POST /container/new {id?, engine?, proxy?, country?, viewport?,
                                  persistent?, stealth?}   · POST /container/close
                GET  /container/<id>  · GET /containers
  Navigation:   POST /goto {container?, url, timeout_ms?, solve?, screenshot?}
                POST /act   {container?, actions:[…]}
  Capture:      GET  /screenshot?container=&mode=viewport|full|element|region
                     &selector=&x=&y=&width=&height=
                GET  /content?container=&mode=text|html
  Captcha:      GET  /captcha/status?container= · POST /captcha/solve
                     POST /captcha/submit {container?, text|token}
  Proxy:        GET  /proxy/test?container=
  Identity:     GET  /fp?container=
  MCP:          POST /mcp  (JSON-RPC 2.0; tools/list · tools/call · initialize)
  Misc:         GET /health /sessions /cookies
  GET / → console UI
"""
import base64
import json
import os
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .engine import Engine, PROJECT, SHOTS
from . import mcp_server as MCP

CFG = {}
ENGINE = None
START_TIME = time.time()


def _load_cfg():
    base = {}
    try:
        base = json.load(open(os.path.join(PROJECT, "config.example.json")))
    except Exception:
        pass
    try:
        base.update(json.load(open(os.path.join(PROJECT, "config.json"))))
    except Exception:
        pass
    return base


class Handler(BaseHTTPRequestHandler):
    server_version = "phantom/0.3.4"

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n).decode(errors="replace")
        try:
            v = json.loads(raw)
            if not isinstance(v, dict):
                raise ValueError("body must be a JSON object")
            return v
        except Exception as e:
            raise ValueError(f"invalid JSON body: {str(e)[:120]}")

    def _authed(self):
        key = (CFG.get("api_key") or "").strip()
        if not key:
            return True
        return self.headers.get("X-API-Key", "") == key

    def _q(self):
        path, _, qs = self.path.partition("?")
        return path, dict(p.split("=", 1) for p in qs.split("&") if "=" in p)

    def _pick(self, payload):
        cid = payload.get("container") or payload.get("session")
        if not cid:
            ids = ENGINE.container_ids()
            if not ids:
                ENGINE.create_container()
                ids = ENGINE.container_ids()
            cid = ids[0]
        return cid

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def log_message(self, fmt, *args):
        print(f"[phantom] {fmt % args}", flush=True)

    # ---------------- GET ---------------------------------------------------
    def do_GET(self):
        if not self._authed():
            return self._json({"error": "invalid api key"}, 401)
        path, params = self._q()
        try:
            if path == "/":
                html = CONSOLE_HTML.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self._cors()
                self.end_headers()
                self.wfile.write(html)
            elif path == "/health":
                self._json({"ok": True, "service": "phantom-browser",
                            "version": "0.3.6", "engine": ENGINE.engine_name,
                            "chrome": ENGINE.version,
                            "containers": ENGINE.container_ids(),
                            "solver": (ENGINE.solver.provider or "none") +
                                      ("+ready" if ENGINE.solver.ready else ""),
                            "mcp": "http POST /mcp · stdio python3 -m phantom.mcp_server",
                            "uptime_s": int(time.time() - START_TIME)})
            elif path == "/containers":
                self._json({"containers": [ENGINE.container_info(c)
                                           for c in ENGINE.container_ids()]})
            elif path == "/sessions":
                self._json({"sessions": ENGINE.container_ids()})
            elif path.startswith("/container/"):
                self._json(ENGINE.container_info(path.split("/")[2]))
            elif path == "/screenshot":
                cid = self._pick(params)
                mode = params.get("mode", "viewport")
                rect = {k: float(params[k]) for k in ("x", "y", "width", "height")
                        if k in params} or None
                png = base64.b64decode(ENGINE.screenshot(
                    cid, mode=mode, selector=params.get("selector"), rect=rect))
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self._cors()
                self.end_headers()
                self.wfile.write(png)
            elif path == "/content":
                cid = self._pick(params)
                self._json({"container": cid,
                            "text": ENGINE.content(cid, params.get("mode", "text"))})
            elif path == "/cookies":
                cid = self._pick(params)
                self._json({"container": cid, "cookies": ENGINE.cookies(cid)})
            elif path == "/fp":
                cid = self._pick(params)
                self._json(ENGINE.fingerprint(cid))
            elif path == "/proxy/test":
                cid = self._pick(params)
                self._json(ENGINE.proxy_test(cid))
            elif path == "/captcha/status":
                cid = self._pick(params)
                self._json(ENGINE.captcha_status(cid))
            elif path == "/captcha/current":
                cid = self._pick(params)
                self._json(ENGINE.captcha_current(cid))
            elif path == "/mcp":
                self._json({"transport": "http", "endpoint": "POST /mcp",
                            "protocol": "JSON-RPC 2.0",
                            "methods": ["initialize", "tools/list", "tools/call"],
                            "tools": MCP.TOOLS,
                            "stdio": "python3 -m phantom.mcp_server"})
            else:
                self._json({"error": "not found"}, 404)
        except KeyError as e:
            self._json({"error": str(e)}, 404)
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {str(e)[:300]}"}, 500)

    # ---------------- POST --------------------------------------------------
    def do_POST(self):
        if not self._authed():
            return self._json({"error": "invalid api key"}, 401)
        try:
            payload = self._body()
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        try:
            if self.path == "/mcp":
                resp = MCP.handle_request(ENGINE, payload)
                if resp is None:
                    self._json({"jsonrpc": "2.0", "result": {}, "id": payload.get("id")})
                else:
                    self._json(resp)
            elif self.path == "/goto":
                cid = self._pick(payload)
                out = ENGINE.goto(cid, payload.get("url", "about:blank"),
                                  int(payload.get("timeout_ms", 60000)),
                                  bool(payload.get("solve", True)),
                                  bool(payload.get("screenshot", True)))
                if payload.get("save_shot"):
                    f = os.path.join(SHOTS, f"goto-{int(time.time())}.png")
                    open(f, "wb").write(base64.b64decode(out["screenshot_b64"]))
                    out["saved"] = f
                self._json(out)
            elif self.path == "/cookies":
                cid = self._pick(payload)
                self._json({"container": cid,
                            "ok": ENGINE.set_cookies(cid, payload.get("cookies") or [])})
            elif self.path == "/act":
                cid = self._pick(payload)
                self._json(ENGINE.act(cid, payload.get("actions")))
            elif self.path == "/container/new" or self.path == "/session/new":
                self._json(ENGINE.create_container(
                    cid=payload.get("id"), engine=payload.get("engine"),
                    proxy_str=payload.get("proxy", ""),
                    country=payload.get("country", ""),
                    persistent=payload.get("persistent", True),
                    viewport=payload.get("viewport")))
            elif self.path == "/container/close" or self.path == "/session/close":
                self._json({"ok": ENGINE.close_container(
                    payload.get("container") or payload.get("session") or "")})
            elif self.path == "/captcha/solve":
                cid = self._pick(payload)
                self._json(ENGINE.solve_captcha_now(cid))
            elif self.path == "/captcha/submit":
                cid = self._pick(payload)
                self._json(ENGINE.captcha_submit(
                    cid, text=payload.get("text"), token=payload.get("token"),
                    input_selector=payload.get("input_selector")))
            else:
                self._json({"error": "not found"}, 404)
        except KeyError as e:
            self._json({"error": str(e)}, 404)
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {str(e)[:300]}"}, 500)

    def do_DELETE(self):
        if self.path.startswith("/container?id="):
            self._json({"ok": ENGINE.close_container(self.path.split("id=", 1)[1])})
        else:
            self._json({"error": "not found"}, 404)


# --------------------------------------------------------------------------
CONSOLE_HTML = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Phantom Console</title><style>
:root{--bg:#0b0d12;--pnl:#12151d;--acc:#7c5cff;--ok:#3ddc84;--warn:#ffb020;--err:#ff5470}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:#d8dce8;font:14px/1.5 ui-monospace,monospace;height:100vh;display:flex;flex-direction:column}
header{display:flex;gap:10px;padding:10px 14px;background:var(--pnl);border-bottom:1px solid #1f2433;align-items:center;flex-wrap:wrap}
header .logo{color:var(--acc);font-weight:700;letter-spacing:2px}
#url{flex:1;min-width:260px;background:#0e1118;border:1px solid #232a3d;color:#e6e9f2;padding:8px 12px;border-radius:6px;font:inherit}
button{background:var(--acc);border:0;color:#fff;padding:8px 14px;border-radius:6px;font:inherit;cursor:pointer}
button.ghost{background:#1a2030;color:#aeb6cc}
.chip{padding:4px 10px;border-radius:999px;background:#1a2030;font-size:12px}
main{flex:1;display:flex;min-height:0}
#left{width:440px;display:flex;flex-direction:column;border-right:1px solid #1f2433;min-height:0}
#shot{flex:1;background:#000;display:flex;align-items:center;justify-content:center;overflow:auto;position:relative}
#shot img{max-width:100%;cursor:crosshair}
#toolbar{display:flex;gap:6px;padding:8px;border-top:1px solid #1f2433;flex-wrap:wrap}
#right{flex:1;display:flex;flex-direction:column;min-height:0}
#tabs{display:flex;gap:2px;padding:6px 10px;background:var(--pnl);border-bottom:1px solid #1f2433;flex-wrap:wrap}
#tabs button{padding:4px 12px;font-size:12px}
.tab{flex:1;overflow:auto;padding:12px;white-space:pre-wrap;font-size:12px;display:none}
#log{height:130px;overflow:auto;border-top:1px solid #1f2433;padding:8px 12px;font-size:11px;color:#8b93a9}
.tag-ok{color:var(--ok)}.tag-err{color:var(--err)}.tag-warn{color:var(--warn)}
input,select{background:#0e1118;border:1px solid #232a3d;color:#e6e9f2;padding:6px 10px;border-radius:6px;font:inherit}
#typeto{flex:1}
#prox{width:230px}
</style></head><body>
<header><span class="logo">◉ PHANTOM</span>
<input id="url" value="https://nowsecure.nl/" spellcheck="false">
<input id="prox" placeholder="proxy http://user:pass@host:port" spellcheck="false">
<button onclick="go()">GO</button>
<span id="cfchip" class="chip">CF —</span><span id="capchip" class="chip">CAPTCHA —</span>
<span id="engchip" style="color:#8b93a9;font-size:12px"></span></header>
<main>
<div id="left">
  <div id="shot"><span style="color:#39404f">hit GO</span></div>
  <div id="toolbar">
    <button class="ghost" onclick="refresh()">↻ Shot</button>
    <button class="ghost" onclick="fullshot()">Fullscreen shot</button>
    <button class="ghost" onclick="extract()">Text</button>
    <button class="ghost" onclick="fp()">FP</button>
    <button class="ghost" onclick="proxyTest()">Proxy test</button>
    <button class="ghost" onclick="capStatus()">Captcha?</button>
    <button class="ghost" onclick="capSolve()">Solve captcha</button>
    <button class="ghost" onclick="newC(true)">New container</button>
    <button class="ghost" onclick="listC()">Containers</button>
  </div>
</div>
<div id="right">
  <div id="tabs">
    <button onclick="tab('out')">OUTPUT</button><button onclick="tab('fp')">FP</button>
    <button onclick="tab('cap')">CAPTCHA</button><button onclick="tab('ctr')">CONTAINERS</button>
  </div>
  <div id="out" class="tab" style="display:block"></div>
  <div id="fp" class="tab"></div><div id="cap" class="tab"></div><div id="ctr" class="tab"></div>
  <div id="log"></div>
  <div style="display:flex;gap:6px;padding:8px;border-top:1px solid #1f2433">
    <input id="typeto" placeholder="type into focused element… (Enter to send)" spellcheck="false">
    <button onclick="typeGo()">Send</button>
  </div>
</div>
</main>
<script>
let CID=null;
const $=id=>document.getElementById(id);
function log(m,c=''){const d=document.createElement('div');d.innerHTML=`<span class="${c}">${m}</span>`;$('log').appendChild(d);$('log').scrollTop=1e9;}
async function api(p,b){const r=await fetch(p,{method:b?'POST':'GET',headers:{'Content-Type':'application/json'},body:b?JSON.stringify(b):undefined});return r.json();}
function showShot(b64){if(!b64)return;$('shot').innerHTML=`<img id="img" src="data:image/png;base64,${b64}">`;
  $('img').onclick=async e=>{const r=e.target.getBoundingClientRect();
  const sx=e.target.naturalWidth/r.width,sy=e.target.naturalHeight/r.height;
  const x=(e.clientX-r.left)*sx,y=(e.clientY-r.top)*sy;
  await act([{type:'move',x,y},{type:'click',x,y}]);setTimeout(refresh,600);};}
async function go(){
  const url=$('url').value.trim();if(!url)return;log('→ '+url);
  const body={url,solve:true};if(CID)body.container=CID;
  if($('prox').value.trim()){const o=await api('/container/new',{proxy:$('prox').value.trim()});CID=o.container;log('container '+CID+' proxy '+(o.proxy||{}).mode,'tag-warn');}
  const out=await api('/goto',body);CID=out.container||CID;
  $('cfchip').textContent='CF '+(out.cf||'?');
  $('cfchip').style.color=out.cf==='cleared'||out.cf==='none'?'var(--ok)':out.cf==='challenge'?'var(--warn)':'var(--err)';
  const c=out.captcha||{};$('capchip').textContent='CAPTCHA '+(c.detected||'none')+(c.solved?' ✓':'');
  $('capchip').style.color=c.solved?'var(--ok)':(c.detected&&c.detected!=='none')?'var(--warn)':'var(--ok)';
  showShot(out.screenshot_b64);$('out').textContent=(out.text||'').slice(0,20000);tab('out');
  log(`✓ ${out.title} [cf:${out.cf} cap:${c.detected||'none'}${c.solved?'✓':''}]`,'tag-ok');}
async function refresh(){const r=await fetch('/screenshot?container='+CID+(CID?'':''));if(r.ok){const b=await r.blob();
  const fr=new FileReader();fr.onload=()=>showShot(fr.result.split(',')[1]);fr.readAsDataURL(b);}}
async function fullshot(){const r=await fetch('/screenshot?container='+CID+'&mode=full');if(r.ok){const b=await r.blob();
  const fr=new FileReader();fr.onload=()=>showShot(fr.result.split(',')[1]);fr.readAsDataURL(b);}}
async function extract(){const o=await api('/act',{container:CID,actions:[{type:'extract_text'}]});
  $('out').textContent=((o.results&&o.results[0]&&o.results[0].data)||'').slice(0,40000);tab('out');}
async function fp(){const o=await api('/fp?container='+CID);$('fp').textContent=JSON.stringify(o,null,2);tab('fp');}
async function proxyTest(){const o=await api('/proxy/test?container='+CID);$('out').textContent=JSON.stringify(o,null,2);tab('out');}
async function capStatus(){const o=await api('/captcha/status?container='+CID);$('cap').textContent=JSON.stringify(o,null,2);tab('cap');}
async function capSolve(){const o=await api('/captcha/solve',{container:CID});
  $('cap').textContent=JSON.stringify(o,(k,v)=>k==='widget_screenshot_b64'?v.slice(0,60)+'…':v,2);tab('cap');
  log('captcha: '+(o.strategy||'?')+(o.solved?' ✓':' ✗')+' '+(o.note||''),o.solved?'tag-ok':'tag-warn');}
async function newC(p){const body={};if($('prox').value.trim())body.proxy=$('prox').value.trim();
  const o=await api('/container/new',body);CID=o.container;log('new container '+CID+' · '+(o.proxy||{}).mode+' · gpu '+(o.identity||{}).gpu_vendor,'tag-warn');}
async function listC(){const o=await api('/containers');$('ctr').textContent=JSON.stringify(o,null,2);tab('ctr');}
async function act(actions){const o=await api('/act',{container:CID,actions});
  log(JSON.stringify(actions.map(a=>a.type))+(o.ok?' ✓':' ✗ '+((o.results||[]).filter(r=>!r.ok).map(r=>r.error).join('; '))),o.ok?'tag-ok':'tag-err');return o;}
function typeGo(){const v=$('typeto').value;if(!v)return;act([{type:'type',text:v,press_enter:true}]);$('typeto').value='';setTimeout(refresh,800);}
function tab(n){for(const t of['out','fp','cap','ctr']){$(t).style.display=t===n?'block':'none';}}
(async()=>{try{const h=await api('/health');
  $('engchip').textContent=`${h.engine} · Chrome ${h.chrome} · solver ${h.solver} · MCP ${h.mcp}`;
  log('phantom up','tag-ok');
  const cs=(await api('/containers')).containers;if(cs.length)CID=cs[cs.length-1].container;else{await newC();}
  log('container '+CID);}catch(e){log('api unreachable: '+e,'tag-err');}})();
</script></body></html>"""


def main():
    global CFG, ENGINE, START_TIME
    CFG = _load_cfg()
    host = CFG.get("host", "0.0.0.0")
    port = int(CFG.get("port", 8123))
    print("[phantom] starting engine…", flush=True)
    ENGINE = Engine(CFG)
    print(f"[phantom] engine={ENGINE.engine_name} chrome={ENGINE.version} "
          f"→ http://{host}:{port} · MCP: POST /mcp + stdio", flush=True)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ENGINE.shutdown()


if __name__ == "__main__":
    main()
