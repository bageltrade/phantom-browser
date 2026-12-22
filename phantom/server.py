"""phantom-browser server: JSON API for AI agents + live console UI.

  POST /session/new   {id?, viewport?, timezone_id?, locale?, proxy?}
  POST /goto          {session?, url, timeout_ms?, solve?, screenshot?}
  POST /act           {session?, actions:[{type:goto|click|type|press|scroll|
                             move|wait|extract_text|extract|screenshot|url|
                             evaluate, ...}]}
  GET  /screenshot?session=&full=1
  GET  /content?session=&mode=text|html
  GET  /fp?session=
  GET  /health        GET /sessions        POST /session/close {session}
  GET  /              (console UI)
"""
import base64
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .engine import Engine, PROJECT, SHOTS

ROOT = PROJECT
CFG = {}
try:
    CFG = json.load(open(os.path.join(ROOT, "config.json")))
except Exception:
    CFG = {}
ENGINE = None
START_TIME = time.time()


def _load_cfg():
    base = {}
    try:
        base = json.load(open(os.path.join(ROOT, "config.example.json")))
    except Exception:
        pass
    base.update(CFG)
    return base


class Handler(BaseHTTPRequestHandler):
    server_version = "phantom/0.1.0"

    # ---------- plumbing ---------------------------------------------------
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods",
                         "GET, POST, DELETE, OPTIONS")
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
        try:
            return json.loads(self.rfile.read(n).decode())
        except Exception:
            return {}

    def _authed(self):
        key = (CFG.get("api_key") or "").strip()
        if not key:
            return True
        return self.headers.get("X-API-Key", "") == key

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def log_message(self, fmt, *args):
        print(f"[phantom] {fmt % args}", flush=True)

    # ---------- GET --------------------------------------------------------
    def do_GET(self):
        if not self._authed():
            return self._json({"error": "invalid api key"}, 401)
        path, _, qs = self.path.partition("?")
        params = dict(p.split("=", 1) for p in qs.split("&") if "=" in p)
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
                self._json({
                    "ok": True, "service": "phantom-browser", "version": "0.1.0",
                    "engine": ENGINE.engine_name, "chrome": ENGINE.version,
                    "sessions": ENGINE.session_ids(),
                    "uptime_s": int(time.time() - START_TIME)})
            elif path == "/sessions":
                self._json({"sessions": ENGINE.session_ids()})
            elif path == "/screenshot":
                sid = params.get("session") or (ENGINE.session_ids() or [None])[0]
                if not sid:
                    return self._json({"error": "no session"}, 400)
                png = base64.b64decode(ENGINE.screenshot(
                    sid, full_page=params.get("full") == "1"))
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self._cors()
                self.end_headers()
                self.wfile.write(png)
            elif path == "/content":
                sid = params.get("session") or (ENGINE.session_ids() or [None])[0]
                if not sid:
                    return self._json({"error": "no session"}, 400)
                self._json({"session": sid,
                            "text": ENGINE.content(sid, params.get("mode", "text"))})
            elif path == "/fp":
                self._json(ENGINE.fingerprint(params.get("session")))
            elif path == "/cookies":
                sid = params.get("session") or (ENGINE.session_ids() or [None])[0]
                if not sid:
                    return self._json({"error": "no session"}, 400)
                self._json({"session": sid, "cookies": ENGINE.cookies(sid)})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {str(e)[:300]}"}, 500)

    # ---------- POST -------------------------------------------------------
    def do_POST(self):
        if not self._authed():
            return self._json({"error": "invalid api key"}, 401)
        payload = self._body()
        try:
            if self.path == "/goto":
                sid = payload.get("session")
                if not sid and ENGINE.session_ids():
                    sid = ENGINE.session_ids()[0]
                out = ENGINE.goto(sid, payload.get("url", "about:blank"),
                                  int(payload.get("timeout_ms", 45000)),
                                  bool(payload.get("solve", True)),
                                  bool(payload.get("screenshot", True)))
                if payload.get("save_shot"):
                    f = os.path.join(SHOTS, f"goto-{int(time.time())}.png")
                    open(f, "wb").write(base64.b64decode(out["screenshot_b64"]))
                    out["saved"] = f
                self._json(out)
            elif self.path == "/act":
                sid = payload.get("session") or (ENGINE.session_ids() or [None])[0]
                self._json(ENGINE.act(sid, payload.get("actions")))
            elif self.path == "/session/new":
                sid = payload.get("id") or uuid.uuid4().hex[:8]
                if payload.get("viewport"):
                    CFG.setdefault("viewport", {}).update(payload["viewport"])
                if payload.get("timezone_id"):
                    CFG["timezone_id"] = payload["timezone_id"]
                if payload.get("locale"):
                    CFG["locale"] = payload["locale"]
                if payload.get("proxy") is not None:
                    CFG["proxy"] = payload["proxy"]
                ENGINE.close_session(sid) if sid in ENGINE.sessions else None
                s = ENGINE._session(sid)
                self._json({"ok": True, "session": s["id"],
                            "engine": ENGINE.engine_name, "chrome": ENGINE.version})
            elif self.path == "/session/close":
                ok = ENGINE.close_session(payload.get("session", ""))
                self._json({"ok": ok})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": f"{type(e).__name__}: {str(e)[:300]}"}, 500)

    def do_DELETE(self):
        if self.path.startswith("/session?id="):
            sid = self.path.split("id=", 1)[1]
            self._json({"ok": ENGINE.close_session(sid)})
        else:
            self._json({"error": "not found"}, 404)


# --------------------------------------------------------------------------
CONSOLE_HTML = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Phantom Console</title><style>
:root{--bg:#0b0d12;--pnl:#12151d;--acc:#7c5cff;--ok:#3ddc84;--warn:#ffb020;--err:#ff5470}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:#d8dce8;font:14px/1.5 ui-monospace,monospace;height:100vh;display:flex;flex-direction:column}
header{display:flex;gap:10px;padding:10px 14px;background:var(--pnl);border-bottom:1px solid #1f2433;align-items:center}
header .logo{color:var(--acc);font-weight:700;letter-spacing:2px}
#url{flex:1;background:#0e1118;border:1px solid #232a3d;color:#e6e9f2;padding:8px 12px;border-radius:6px;font:inherit}
button{background:var(--acc);border:0;color:#fff;padding:8px 14px;border-radius:6px;font:inherit;cursor:pointer}
button.ghost{background:#1a2030;color:#aeb6cc}
#cfchip{padding:4px 10px;border-radius:999px;background:#1a2030;font-size:12px}
main{flex:1;display:flex;min-height:0}
#left{width:430px;display:flex;flex-direction:column;border-right:1px solid #1f2433;min-height:0}
#shot{flex:1;background:#000;display:flex;align-items:center;justify-content:center;overflow:auto;position:relative}
#shot img{max-width:100%;cursor:crosshair}
#toolbar{display:flex;gap:6px;padding:8px;border-top:1px solid #1f2433;flex-wrap:wrap}
#right{flex:1;display:flex;flex-direction:column;min-height:0}
#tabs{display:flex;gap:2px;padding:6px 10px;background:var(--pnl);border-bottom:1px solid #1f2433}
#tabs button{padding:4px 12px;font-size:12px}
#out{flex:1;overflow:auto;padding:12px;white-space:pre-wrap;font-size:12px}
#log{height:150px;overflow:auto;border-top:1px solid #1f2433;padding:8px 12px;font-size:11px;color:#8b93a9}
.tag-ok{color:var(--ok)} .tag-err{color:var(--err)} .tag-warn{color:var(--warn)}
input,select{background:#0e1118;border:1px solid #232a3d;color:#e6e9f2;padding:6px 10px;border-radius:6px;font:inherit}
#typeto{flex:1}
</style></head><body>
<header><span class="logo">◉ PHANTOM</span>
<input id="url" value="https://bot.sannysoft.com/" spellcheck="false">
<button onclick="go()">GO</button>
<span id="cfchip">—</span><span id="engchip" style="color:#8b93a9;font-size:12px"></span></header>
<main>
<div id="left">
  <div id="shot"><span style="color:#39404f">no screenshot yet — hit GO</span></div>
  <div id="toolbar">
    <button class="ghost" onclick="refresh()">↻ Screenshot</button>
    <button class="ghost" onclick="extract()">Extract text</button>
    <button class="ghost" onclick="fp()">Fingerprint</button>
    <button class="ghost" onclick="back()">← Back</button>
    <button class="ghost" onclick="newSession()">New session</button>
  </div>
</div>
<div id="right">
  <div id="tabs"><button id="t-out" onclick="tab('out')">OUTPUT</button><button id="t-fp" onclick="tab('fp')">FP</button></div>
  <div id="out" class="tab"></div><div id="fp" class="tab" style="display:none"></div>
  <div id="log"></div>
  <div style="display:flex;gap:6px;padding:8px;border-top:1px solid #1f2433">
    <input id="typeto" placeholder="type into focused element… (Enter to send)" spellcheck="false">
    <button onclick="typeGo()">Send</button>
  </div>
</div>
</main>
<script>
let SID=null, clickMode=false;
const $=id=>document.getElementById(id);
function log(msg,cls=''){const d=document.createElement('div');d.innerHTML=`<span class="${cls}">${msg}</span>`;$('log').appendChild(d);$('log').scrollTop=1e9;}
async function api(path,body){const r=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});return r.json();}
async function go(){
  const url=$('url').value.trim();if(!url)return;
  log('→ '+url);
  const out=await api('/goto',{session:SID,url,solve:true});
  SID=out.session||SID;
  $('cfchip').textContent='CF: '+(out.cf||'?');
  $('cfchip').style.color=out.cf==='cleared'||out.cf==='none'?'var(--ok)':out.cf==='challenge'?'var(--warn)':'var(--err)';
  showShot(out.screenshot_b64);
  $('out').textContent=(out.text||'').slice(0,20000)||JSON.stringify(out,null,2);
  tab('out');log(`✓ ${out.title} [cf:${out.cf}]`,'tag-ok');
}
function showShot(b64){if(!b64)return;$('shot').innerHTML=`<img id="img" src="data:image/png;base64,${b64}">`;
  $('img').onclick=e=>{if(!clickMode)return;const r=e.target.getBoundingClientRect();
  const sx=e.target.naturalWidth/r.width, sy=e.target.naturalHeight/r.height;
  clickMode=false;e.target.style.cursor='crosshair';
  act([{type:'move',x:(e.clientX-r.left)*sx,y:(e.clientY-r.top)*sy},{type:'click',x:(e.clientX-r.left)*sx,y:(e.clientY-r.top)*sy}])
    .then(()=>setTimeout(refresh,600));};}
async function refresh(){const sid=SID||'default';const r=await fetch('/screenshot?session='+sid);if(r.ok){const b=await r.blob();
  const fr=new FileReader();fr.onload=()=>showShot(fr.result.split(',')[1]);fr.readAsDataURL(b);}}
async function extract(){const o=await api('/act',{session:SID,actions:[{type:'extract_text'}]});
  const t=o.results&&o.results[0]&&o.results[0].data||'';$('out').textContent=t.slice(0,40000);tab('out');}
async function fp(){const o=await api('/fp?session='+SID);$('fp').textContent=JSON.stringify(o,null,2);tab('fp');}
async function back(){await act([{type:'goto',url:'javascript:history.back()'}]).catch(()=>{});}
async function newSession(){const o=await api('/session/new',{});SID=o.session;log('new session '+SID,'tag-warn');}
async function act(actions){const o=await api('/act',{session:SID,actions});log(JSON.stringify(actions.map(a=>a.type))+
  (o.ok?' ✓':' ✗ '+(o.results||[]).filter(r=>!r.ok).map(r=>r.error).join('; ')),o.ok?'tag-ok':'tag-err');return o;}
function typeGo(){const v=$('typeto').value;if(!v)return;act([{type:'type',text:v,press_enter:true}]);$('typeto').value='';setTimeout(refresh,800);}
function tab(n){for(const t of['out','fp']){$(t).style.display=t===n?'block':'none';}}
(async()=>{try{const h=await api('/health');$('engchip').textContent=`${h.engine} · Chrome ${h.chrome}`;log('phantom up, engine '+h.engine,'tag-ok');
  if(!h.sessions.length){const o=await api('/session/new',{});SID=o.session;}else SID=h.sessions[0];
  log('session '+SID);}catch(e){log('api unreachable: '+e,'tag-err');}})();
</script></body></html>"""


def main():
    global CFG, ENGINE, START_TIME
    CFG = _load_cfg()
    host = CFG.get("host", "0.0.0.0")
    port = int(CFG.get("port", 8123))
    print(f"[phantom] starting engine ({CFG.get('engine', 'auto')})…", flush=True)
    ENGINE = Engine(CFG)
    print(f"[phantom] engine={ENGINE.engine_name} chrome={ENGINE.version} "
          f"→ http://{host}:{port}", flush=True)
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
