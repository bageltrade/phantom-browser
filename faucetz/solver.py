"""Turnstile token minting via the B00H0O/cloudflare-solver sidecar (vendored).

Builds + launches the sidecar automatically if it isn't running.
"""
import os
import subprocess
import time
import urllib.error
import urllib.request
import json

from .config import SOLVER_URL, SOLVER_BIN, SOLVER_DIR, chrome_bin


def _get(path, timeout=8):
    req = urllib.request.Request(SOLVER_URL + path)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _post(path, body, timeout=120):
    req = urllib.request.Request(
        SOLVER_URL + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _xvfb_running():
    return os.path.exists("/tmp/.X11-unix/X99")


def _start_xvfb():
    try:
        subprocess.Popen(["Xvfb", ":99", "-screen", "0", "1366x768x24"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        time.sleep(1.5)
        return os.path.exists("/tmp/.X11-unix/X99")
    except Exception:
        return False


def healthy():
    try:
        return _get("/health", timeout=4).get("status") == "ok"
    except Exception:
        return False


def ensure_sidecar(port=1407):
    """launch+build the vendored solver if needed; True when /health is ok"""
    if healthy():
        return True
    chrome = chrome_bin()
    if not chrome:
        raise RuntimeError("no chrome found — set CHROME_BIN")
    if not os.path.exists(SOLVER_BIN):
        print("[solver] building vendored B00H0O/cloudflare-solver …", flush=True)
        subprocess.run(["cargo", "build", "--release"], cwd=SOLVER_DIR,
                       check=True, timeout=600)
    env = dict(os.environ, PORT=str(port), CHROME_BIN=chrome,
               timeOut="120000")          # CF latency can hit 60-90s per token
    # headed Chrome is the proven-passing config (headless leaks fail CF's client
    # gating); guarantee an X display (existing DISPLAY, else start Xvfb :99)
    env.setdefault("HEADLESS", "0")
    if env.get("HEADLESS") == "0" and "DISPLAY" not in env:
        if _xvfb_running() or _start_xvfb():
            env["DISPLAY"] = ":99"
    subprocess.Popen([SOLVER_BIN], cwd=SOLVER_DIR, env=env,
                     stdout=open(os.path.join(SOLVER_DIR, "solver.log"), "ab"),
                     stderr=subprocess.STDOUT,
                     start_new_session=True)
    for _ in range(30):
        if healthy():
            print("[solver] sidecar up on", SOLVER_URL, flush=True)
            return True
        time.sleep(1)
    raise RuntimeError("solver sidecar did not come up — see solver.log")


def _kill_sidecar_tree():
    """kill solver + its chrome processes (procfs scan, no shell matching traps)"""
    import signal
    me = os.getpid()
    for pid_dir in os.listdir("/proc"):
        if not pid_dir.isdigit() or int(pid_dir) == me:
            continue
        try:
            cmd = open(f"/proc/{pid_dir}/cmdline", "rb").read().decode(errors="replace")
        except Exception:
            continue
        if "turnstile-solver" in cmd or "tsolver-" in cmd or            ("chrome" in cmd and "headless" in cmd and "type=" not in cmd):
            try:
                os.kill(int(pid_dir), signal.SIGKILL)
            except Exception:
                pass


def mint_turnstile(url, sitekey, timeout=120, proxy=None):
    """mint a fresh cf-turnstile-response token (valid several minutes).

    proxy: http://host:port — routes the solving browser through a different
    exit IP (CF risk-throttles challenge issuance per IP after heavy use)."""
    body = {"url": url, "sitekey": sitekey}
    if proxy:
        body["proxy"] = proxy
    try:
        r = _post("/turnstile", body, timeout=timeout + 15)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as e:
        detail = str(getattr(e, "reason", e))[:80]
        if hasattr(e, "read"):
            try:
                detail = e.read().decode(errors="replace")[:120]
            except Exception:
                pass
        # self-heal: the sidecar's chrome pool wedges under back-to-back use
        print("[solver] mint failed (%s) — restarting sidecar …" % (detail or e.code), flush=True)
        _kill_sidecar_tree()
        time.sleep(2)
        ensure_sidecar()
        r = _post("/turnstile", body, timeout=timeout + 15)
    if r.get("status") == "completed" and r.get("token"):
        return r["token"], r.get("elapsed")
    raise RuntimeError(f"solver did not complete: {r}")


# ---------------------------------------------------------------- passive mint
# CF (post-Dec-22) signature-detects the vendored solver's stub pattern
# (explicit turnstile.render + token-promise polling) — blocked globally,
# all sitekeys, all datacenter IPs (proven on pristine Azure). Passive mode
# instead loads the target page and lets the PAGE'S OWN JS render the
# non-interactive widget, then reads the token from the hidden input via CDP.

def _chrome_bin():
    from shutil import which
    env_bin = os.environ.get("CHROME_BIN")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    for cand in ("/home/user/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome",
                 "/tmp/chrome-linux64/chrome"):
        if os.path.exists(cand):
            return cand
    for exe in ("google-chrome", "chromium-browser", "chromium"):
        p = which(exe)
        if p:
            return p
    raise RuntimeError("no chrome found — set CHROME_BIN")


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def mint_turnstile_passive(url, timeout=120, host="127.0.0.1", port=None, cookies=None,
                           resolve_map=None, login=None, proxy=None):
    """cookies: iterable of dicts {name,value,domain,path} — injected before nav"""
    import websocket, json as _json, base64 as _b64, time as _time
    port = port or _free_port()
    chrome = _chrome_bin()
    udd = f"/tmp/tsolver-passive-{os.getpid()}-{port}"
    args = [
        f"--remote-debugging-port={port}", f"--user-data-dir={udd}",
        "--no-first-run", "--no-default-browser-check", "--disable-gpu",
        "--disable-dev-shm-usage", "--window-size=1366,768",
        "--disable-blink-features=AutomationControlled",
        "--remote-allow-origins=*",   # Chrome >=111 rejects CDP ws origins by default
    ]
    if resolve_map:
        # bypass the CF edge entirely: chrome resolves these hosts to bare origin IPs
        rules = ",".join(f"MAP {h} {ip}" for h, ip in resolve_map.items())
        args.append(f"--host-resolver-rules={rules}")
    # the origin binds sessions to the login UA — make chrome match the raw client
    from faucetz.origin import UA as _UA
    args.append(f"--user-agent={_UA}")
    if proxy:
        args.append(f"--proxy-server={proxy}")   # e.g. socks5://127.0.0.1:1055 (tailscale exit)
    env = dict(os.environ)
    if env.get("HEADLESS", "0") != "1":
        pass  # headed (default): inherits DISPLAY
    else:
        args.append("--headless=new")
    proc = subprocess.Popen([chrome] + args, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    ws = None
    try:
        t0 = _time.time()
        while _time.time() - t0 < 20:
            try:
                ver = _json.loads(urllib.request.urlopen(
                    f"http://{host}:{port}/json/version", timeout=2).read())
                break
            except Exception:
                _time.sleep(0.5)
        else:
            raise RuntimeError("chrome CDP never came up")
        req = urllib.request.Request(
            f"http://{host}:{port}/json/new?{urllib.parse.quote(url)}",
            method="PUT")   # Chrome >=111 requires PUT for /json/new
        new = _json.loads(urllib.request.urlopen(req, timeout=15).read())
        wid = new["id"]
        _time.sleep(3)
        # attach to the page target
        tabs = _json.loads(urllib.request.urlopen(
            f"http://{host}:{port}/json/list", timeout=10).read())
        page = next(t for t in tabs if t["id"] == wid and t["type"] == "page")
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10,
                                         origin=f"http://{host}:{port}")
        mid = [0]

        def cdp(method, params=None):
            mid[0] += 1
            ws.send(_json.dumps({"id": mid[0], "method": method, "params": params or {}}))
            while True:
                m = _json.loads(ws.recv())
                if m.get("id") == mid[0]:
                    return m

        cdp("Runtime.enable")
        if cookies:
            cdp("Network.enable")
            for ck in cookies:
                p = {"name": ck["name"], "value": ck["value"],
                     "domain": ck.get("domain", ".faucetpayz.com"),
                     "path": ck.get("path", "/")}
                try:
                    cdp("Network.setCookie", p)
                except Exception as ce:
                    print("[passive] cookie inject failed:", ck["name"], ce, flush=True)
        expr = ("(function(){var i=document.querySelector('input[name=cf-turnstile-response]');"
                "var w=document.querySelector('.cf-turnstile');"
                "var f=document.querySelector('iframe[src*=challenges]');"
                "return JSON.stringify({tok: i ? (i.value ? i.value : 'EMPTY') : 'NOINPUT',"
                "container: !!w, iframe: !!f, title: document.title.slice(0,60),"
                "url: location.pathname});})()")
        if cookies:
            # navigation raced the cookie injection — reload now that cookies are set
            cdp("Runtime.evaluate", {"expression": "location.reload()"})
            _time.sleep(3)
        t0 = _time.time()
        result = None
        last = ""
        reloaded = 0
        assisted = False
        while _time.time() - t0 < timeout:
            r = cdp("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            v = r.get("result", {}).get("result", {}).get("value", "{}")
            try:
                st = _json.loads(v)
            except Exception:
                st = {}
            tok = st.get("tok", "")
            if not tok or tok in ("EMPTY", "NOINPUT"):
                r3 = cdp("Runtime.evaluate", {"expression": "(window.__pt&&window.__pt.token)||''", "returnByValue": True})
                tok = r3.get("result", {}).get("result", {}).get("value", "") or ""
            if tok and tok not in ("EMPTY", "NOINPUT"):
                result = tok
                break
            sig = f"tok={tok} container={st.get('container')} iframe={st.get('iframe')} title={st.get('title')}"
            # assist: if the container exists but the widget never mounted,
            # render it explicitly (same call the site's JS makes)
            if st.get("container") and not st.get("iframe") and _time.time() - t0 > 12 and not assisted:
                assisted = True
                print("[passive] assisting: explicit turnstile.render", flush=True)
                r2 = cdp("Runtime.evaluate", {"expression": (
                    "(function(){var w=document.querySelector('.cf-turnstile');"
                    "if(!window.turnstile) return 'NOAPI';"
                    "var sk=w.getAttribute('data-sitekey');"
                    "try{window.__pt={token:null};turnstile.render(w,{sitekey:sk,"
                    "callback:function(t){var i=document.querySelector('input[name=cf-turnstile-response]');"
                    "if(i)i.value=t;window.__pt.token=t;}});return 'RENDERED';}"
                    "catch(e){return 'ERR:'+e.message;}})()"), "returnByValue": True})
                print("[passive] render:", r2.get("result", {}).get("result", {}).get("value"), flush=True)
            if st.get("title", "").lower().startswith("log in") and login and reloaded < 2:
                reloaded += 1
                print("[passive] doing browser-native login …", flush=True)
                cdp("Runtime.evaluate", {"expression": (
                    "(function(){var f=document.querySelector('form');"
                    "var em=f.querySelector('input[name=username],input[type=email]');"
                    "var pw=f.querySelector('input[type=password]');"
                    f"em.value={login[0]!r}; pw.value={login[1]!r};"
                    "if(f.requestSubmit)f.requestSubmit();else f.submit();"
                    "return 'SUBMITTED:'+em.name;})()"), "returnByValue": True})
                _time.sleep(6)
                continue
            if st.get("title", "").lower().startswith("log in") and reloaded < 2:
                reloaded += 1
                cdp("Runtime.evaluate", {"expression": "location.reload()"})
                _time.sleep(3)
                continue
            if sig != last:
                print(f"[passive] {int(_time.time()-t0)}s {sig}", flush=True)
                last = sig
            _time.sleep(2)
        return (result, int(_time.time() - t0))
    finally:
        try:
            if ws:
                ws.close()
        except Exception:
            pass
        _kill_tree_pid(proc.pid)
        subprocess.run(["rm", "-rf", udd], capture_output=True)


def _kill_tree_pid(pid):
    import signal
    try:
        os.kill(pid, signal.SIGKILL)
    except Exception:
        pass
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                cmd = open(f"/proc/{d}/cmdline", "rb").read().decode(errors="replace")
                if f"--remote-debugging-port" in cmd or udd_marker(pid) in cmd:
                    os.kill(int(d), signal.SIGKILL)
            except Exception:
                pass


def udd_marker(pid):
    return f"tsolver-passive-{pid}"
