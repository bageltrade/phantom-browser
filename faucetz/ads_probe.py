"""Ads circuit auto-prober: probes CF mint windows; on success runs the whole
PTC circuit (list_ads -> per-ad mint -> view_ad -> verify) and logs credits."""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('HEADLESS', '0'); os.environ.setdefault('DISPLAY', ':99')
from faucetz.solver import mint_turnstile_passive
from faucetz.origin import OriginClient
from faucetz.session import load, save
from faucetz import ads

BUDGET = int(os.environ.get("BUDGET", "14400"))
LOG = os.environ.get("ADS_LOG", "/home/user/ads-probe.log")
def log(m):
    line = f"[ads] {time.strftime('%H:%M:%S')} {m}"
    print(line, flush=True)
    open(LOG, "a").write(line + "\n")

log("prober up — probing mint windows; full circuit auto-fires on success")
while time.time() < time.time() + BUDGET:
    # keep one stable session; NEVER re-login inside the loop (each login
    # rotates the session and kills every other machine's bsid)
    try:
        _c = OriginClient(); _c.cookies = load()
        if not _c.balance()['authed']:
            _c.login('tundefund0@gmail.com', '0912victorW')
            save(_c)
            log("session was dead — re-logged once")
    except Exception as e:
        log(f"session check: {str(e)[:60]}")
    try:
        tok, _mel = mint_turnstile_passive('https://faucetpayz.com/ads', timeout=105, cookies=None,
                                     resolve_map={'faucetpayz.com': '192.99.154.214'})
    except Exception as e:
        tok = None; log(f"mint error: {str(e)[:70]}")
    if not tok:
        log("window closed — retry in 5 min")
        time.sleep(300); continue
    log(f"WINDOW OPEN — token {len(tok)} chars — running circuit")
    c = OriginClient(); c.cookies = load()
    items = ads.list_ads(c); csrf = ads.surf_csrf(c)
    log(f"{len(items)} ads in circuit")
    earned = 0
    for i, ad in enumerate(items):
        if i > 0:
            try:
                tok, _mel = mint_turnstile_passive('https://faucetpayz.com/ads', timeout=105, cookies=None,
                                             resolve_map={'faucetpayz.com': '192.99.154.214'})
            except Exception:
                tok = None
            if not tok:
                log(f"mint failed mid-circuit at ad {i+1} — resumes next window")
                break
        ok, msg, csrf = ads.view_ad(c, ad['uid'], ad['duration'], tok, csrf)
        b = c.balance()
        log(f"ad {i+1}/{len(items)} ({ad['duration']}s): {'CREDITED' if ok else 'REJECTED'} | {msg[:50]} | balance {b['tokens']}")
        if ok: earned += 1
        time.sleep(2)
    save(c)
    log(f"circuit done: {earned} credited | balance {c.balance()['tokens']}")
    time.sleep(120)
