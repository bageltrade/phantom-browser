"""Universal shortlink-chain rider: state machine over CDP.
Solves emoji captchas, clicks interstitial continue buttons, works safelink gates,
rides until the chain ends; logs every hop."""
import sys, os, json, time, subprocess, urllib.request, threading, queue
sys.path.insert(0, '/home/user/phantom-browser')
os.environ.setdefault('DISPLAY', ':99')
from faucetz.solver import _chrome_bin, _free_port
import websocket

EMOJI = {'ball':'⚽','cat':'🐱','apple':'🍎','dog':'🐶','heart':'❤️','star':'⭐','car':'🚗',
         'rocket':'🚀','cup':'☕','flag':'🏁','moon':'🌙','sun':'☀️','gift':'🎁','money':'💰',
         'key':'🔑','book':'📚','flower':'🌸','fish':'🐟','bird':'🐦','tree':'🌳','clock':'⏰',
         'bell':'🔔','crown':'👑','diamond':'💎','duck':'🦆','frog':'🐸','bee':'🐝','fox':'🦊'}

class Rider:
    def __init__(self, url):
        self.chrome = _chrome_bin(); self.port = _free_port()
        self.udd = f"/tmp/rider-{self.port}"
        self.proc = subprocess.Popen([self.chrome, f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.udd}", "--no-first-run", "--disable-gpu",
            "--window-size=1366,768", "--remote-allow-origins=*"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(4)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/json/new?{urllib.parse.quote(url, safe=':/')}",
            method="PUT")
        new = json.loads(urllib.request.urlopen(req, timeout=15).read())
        self.wid = new['id']
        self.mid = 0; self.resp = {}; self.navs = []; self.credits = []
        self._attach()

    def _attach(self):
        tabs = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/json/list", timeout=10).read())
        page = next(t for t in tabs if t['id'] == self.wid)
        try: self.ws.close()
        except Exception: pass
        self.resp = {}
        self.ws = websocket.create_connection(page['webSocketDebuggerUrl'], timeout=8,
                                              origin=f"http://127.0.0.1:{self.port}")
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        while True:
            try: m = json.loads(self.ws.recv())
            except Exception: return
            if 'id' in m: self.resp[m['id']] = m
            elif m.get('method') == 'Page.frameNavigated':
                u = m['params']['frame'].get('url', '')
                if u and not u.startswith('data:'): self.navs.append(u[:170])
            elif m.get('method') == 'Network.requestWillBeSent':
                u = m['params']['request']['url']
                if any(k in u for k in ['credit', 'postback', 'callback', 'complete']):
                    self.credits.append(u[:170])

    def alive(self):
        try:
            return bool(self.js("1+1") == 2)
        except Exception:
            return False

    def call(self, method, params=None, retries=3):
        self.mid += 1; mid = self.mid
        try: self.ws.send(json.dumps({'id': mid, 'method': method, 'params': params or {}}))
        except Exception:
            if retries > 0: self._attach(); return self.call(method, params, retries-1)
            raise
        t0 = time.time()
        while mid not in self.resp:
            if time.time()-t0 > 15:
                if retries > 0: self._attach(); return self.call(method, params, retries-1)
                raise TimeoutError(method)
            time.sleep(0.05)
        return self.resp.pop(mid)

    def js(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return r.get('result', {}).get('result', {}).get('value')

    def url(self): return self.js("location.href") or ""

    def rebind(self, host_substring):
        """re-attach to whichever tab currently matches host_substring"""
        for t in _targets(self.port):
            if t.get('type') == 'page' and host_substring in t.get('url', ''):
                self.wid = t['id']
                self._attach()      # fresh ws + fresh pump thread (old one dies on close)
                return True
        return False

    def close(self):
        self.proc.kill()
        subprocess.run(['rm', '-rf', self.udd], capture_output=True)

def click_text(rider, needles):
    return rider.js("""(function(n){var els=[].slice.call(document.querySelectorAll('a,button,div[role=button]'));
    var hit=els.find(function(e){var t=(e.textContent||'').toLowerCase().trim();
    return n.some(function(x){return t.indexOf(x)>=0 && t.length<80;});});
    if(!hit)return 'NO';
    ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(function(ty){
    hit.dispatchEvent(new MouseEvent(ty,{bubbles:true,cancelable:true,view:window}));});
    return 'CLICK:'+((hit.textContent||'').trim().slice(0,40));})(""" + json.dumps(needles) + ")")

def solve_emoji(rider):
    t = rider.js("document.body.innerText.slice(0,400)") or ""
    words = [w for w in t.replace(':', ' ').split() if w.lower() in EMOJI]
    if not words: return None
    target = EMOJI[words[0].lower()]
    res = rider.js("""(function(t){var els=[].slice.call(document.querySelectorAll(
        'button,div[role=button],a,[class*=option],[class*=emoji],[class*=choice]'));
        var hit=els.find(function(e){return (e.textContent||'').trim().indexOf(t)>=0;});
        if(!hit)return 'NF';
        ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(function(ty){
        hit.dispatchEvent(new MouseEvent(ty,{bubbles:true,cancelable:true,view:window}));});
        return 'OK:'+t;})(""" + json.dumps(target) + ")")
    return f"{target} -> {res}"

def work_gate(rider, log):
    """dreamfaucet-style: open each offer (popups open new tabs — wait 10s in
    them, then close), unlock steps, then Continue. Survives via re-enumeration."""
    popups = {}   # target_id -> opened_at
    for round in range(40):
        # 1) tend popups: wait >=11s then close
        for tid in list(popups):
            if time.time() - popups[tid] > 11:
                _close_target(rider.port, tid)
                log("[gate] closed a visited offer tab")
                del popups[tid]
        # 2) discover NEW popups
        for t in _targets(rider.port):
            if t['type'] == 'page' and t['id'] != rider.wid and t['id'] not in popups:
                popups[t['id']] = time.time()
                log(f"[gate] offer tab opened: {t['url'][:60]}")
        # 3) re-bind to the gate tab (by url)
        if not rider.rebind('dreamfaucet'):
            # maybe the gate advanced — ride() will re-dispatch
            if any('dreamfaucet' not in t.get('url', '') for t in _targets(rider.port)):
                log("[gate] gate tab gone — chain advanced")
                return
            time.sleep(3)
            continue
        txt = (rider.js("document.body.innerText.slice(0,700)") or "").replace('\n', ' ')
        low = txt.lower()
        # 4) if unlocked, continue out
        if any(k in low for k in ['continue to your link', 'go to link', 'claim reward']):
            r = click_text(rider, ['continue to your link', 'go to link', 'claim reward', 'continue'])
            log(f"[gate] continue: {r}")
            time.sleep(5)
            continue
        # 5) work the next step/offer button
        r = rider.js("""(function(){var els=[].slice.call(document.querySelectorAll(
          'a[target=_blank],button,[class*=offer],[class*=step],[class*=unlock],[class*=visit],[class*=card]'));
          var hit=els.find(function(e){var t=(e.textContent||'').toLowerCase();
          return (t.includes('open')||t.includes('visit')||t.includes('unlock step')||t.includes('go to')) && t.length<120;});
          if(!hit)return 'NO';
          ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(function(ty){
          hit.dispatchEvent(new MouseEvent(ty,{bubbles:true,cancelable:true,view:window}));});
          return 'O:'+(hit.textContent||'').trim().slice(0,40);})()""")
        if round % 3 == 0: log(f"[gate] r{round}: {r} | steps-left text: {txt[:90]}")
        time.sleep(7)


def _targets(port):
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=8).read())
    except Exception:
        return []


def _close_target(port, tid):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tid}", timeout=8).read()
    except Exception:
        pass

def ride(start_url, minutes=6):
    rider = Rider(start_url)
    t0 = time.time()
    log = lambda m: print(f"[{time.time()-t0:5.0f}s] {m}", flush=True)
    try:
        solved = False
        last_url = start_url
        while time.time() - t0 < minutes * 60:
            if not rider.alive():
                log("[rider] session dead — respawning on last url")
                rider.close()
                rider = Rider(last_url)
                solved = False
            u = rider.url()
            if u and 'http' in u: last_url = u
            txt = (rider.js("document.body.innerText.slice(0,500)") or "").replace('\n', ' ')
            low = txt.lower()
            if 'adslab.me' in u:
                if 'pick the' in low and not solved:
                    r = solve_emoji(rider)
                    log(f"captcha: {r}")
                    solved = bool(r and r.startswith('OK'))
                    time.sleep(3)
                continue
            if 'mein-ppc' in u or 'sponsored' in low or 'click to visit' in low:
                r = click_text(rider, ['continue to site', 'click to visit', 'continue', 'skip'])
                if round((time.time()-t0)) % 10 < 3: log(f"interstitial {u[:60]} -> {r}")
                time.sleep(5)
            elif 'dreamfaucet' in u or 'safelink' in u or 'gate' in u or 'unlock' in low:
                log("entering gate")
                work_gate(rider, log)
            elif 't.me' in u or 'telegram' in u:
                log(f"DESTINATION: {u}")
                break
            else:
                log(f"page {u[:70]} | {txt[:90]}")
                click_text(rider, ['continue', 'proceed', 'next'])
                time.sleep(6)
        log("=== NAVS ===")
        for n in rider.navs[-14:]: log(n)
        log("=== CREDITS ===")
        for c in rider.credits[-8:]: log(c)
        return rider
    finally:
        rider.close()

if __name__ == '__main__':
    ride(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 6)
