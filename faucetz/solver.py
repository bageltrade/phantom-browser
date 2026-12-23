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
