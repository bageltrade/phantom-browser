"""THE EVERYTHING FARM — runs entirely in the sandbox, exits through the
user's own device (tailscale exit node). When the exit is up, this machine
IS their home device: mints instantly, claims everything.

    python3 faucetz/ts_farm.py          # waits for exit, then farms forever

Sequence once the exit routes:
  1. verify egress IP via socks5 (their home IP)
  2. run the full PTC ads circuit (mint per view, all through the exit)
  3. run the faucet claim (mint + claim, same exit IP)
  4. loop: faucet cooldown watch + ads restock watch, forever
"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('HEADLESS', '0'); os.environ.setdefault('DISPLAY', ':99')
os.environ.setdefault('CHROME_BIN', '/home/user/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome')
os.environ.setdefault('CHROME_BIN', '/tmp/chrome-linux64/chrome') if not os.path.exists(os.environ['CHROME_BIN']) else None

SOCKS = os.environ.get('TS_SOCKS', 'socks5://127.0.0.1:1055')
LOG = os.environ.get('TS_LOG', '/home/user/ts-farm.log')
USERNAME = os.environ.get('FPZ_USERNAME', 'tundefund0@gmail.com')
PASSWORD = os.environ.get('FPZ_PASSWORD', '0912victorW')
DEVICE_FP = os.environ.get('FPZ_DEVICE_FP', 'dfc52566bb408aee7776369f4cb8d7ed4de15ccb380fb750fb58568e550ddd48')
DEVICE_ID = os.environ.get('FPZ_DEVICE_ID', 'fda0faf804358bf1c168c9bd44a2b166.3c5b5772c3e36659a60e74feafb4d84e')

def log(m):
    line = f"[farm] {time.strftime('%H:%M:%S')} {m}"
    print(line, flush=True)
    open(LOG, 'a').write(line + '\n')

def client():
    from faucetz.origin import OriginClient
    from faucetz.session import save
    c = OriginClient(proxy=SOCKS)
    c.cookies = {'device_fp': DEVICE_FP, 'device_id': DEVICE_ID}
    try:
        b = c.balance()
        if not b['authed']:
            raise RuntimeError('not authed')
    except Exception:
        log('login through exit …')
        c = OriginClient(proxy=SOCKS)
        c.login(USERNAME, PASSWORD)
        c.cookies['device_fp'] = DEVICE_FP
        c.cookies['device_id'] = DEVICE_ID
        save(c)
        b = c.balance()
    log(f"client ready: {b['username']} | {b['tokens']} Tokens | exit-routed")
    return c

def exit_ip():
    import subprocess
    r = subprocess.run(['curl', '-s', '--socks5-hostname',
                        SOCKS.split('://', 1)[1], '-m', '12', 'https://api.ipify.org'],
                       capture_output=True, text=True, timeout=20)
    return r.stdout.strip()

def ads_circuit(c):
    from faucetz import ads
    from faucetz.solver import mint_turnstile_passive
    st, html, _ = c.html(path='/ads', referer='/account')
    items = ads.list_ads(c, html)
    csrf = ads.surf_csrf(c, html)
    log(f"ads circuit: {len(items)} ads")
    earned = 0
    for i, ad in enumerate(items):
        try:
            tok = mint_turnstile_passive('https://faucetpayz.com/ads', timeout=110,
                                         cookies=None, proxy=SOCKS,
                                         login=(USERNAME, PASSWORD))
        except Exception as e:
            tok = None; log(f"mint error: {str(e)[:70]}")
        if not tok:
            log(f"ad {i+1}: mint failed — pausing circuit (exit health?)")
            time.sleep(60)
            continue
        ok, msg, csrf = ads.view_ad(c, ad['uid'], ad['duration'], tok, csrf)
        b = c.balance()
        log(f"ad {i+1}/{len(items)}: {'CREDITED' if ok else 'REJECTED'} | {msg[:40]} | {b['tokens']}")
        if ok: earned += 1
        time.sleep(2)
    log(f"ads circuit done: {earned}/{len(items)} credited")
    return earned

def faucet_claim(c):
    from faucetz.solver import mint_turnstile_passive
    from faucetz.session import save
    import re, base64, io
    from PIL import Image
    from faucetz.antibot import solve_puzzle, load_templates
    fs = c.faucet_state()
    if fs['state'] != 'ready':
        log(f"faucet not ready ({fs['state']})")
        return False
    tok = mint_turnstile_passive('https://faucetpayz.com/faucet', timeout=110,
                                 cookies=None, proxy=SOCKS, login=(USERNAME, PASSWORD))
    if not tok:
        log('faucet mint failed'); return False
    st, html, _ = c.html(path='/faucet', referer='/account')
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if len(codes) != 4 or len(imgs) < 5:
        log('faucet page structure unexpected'); return False
    words, nums, numw = load_templates()
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + '='*(-len(imgs[0])%4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(imgs[i+1] + '='*(-len(imgs[i+1])%4))))) for i in range(4)]
    order, info = solve_puzzle(phrase, word_ims, words, nums, numw, 'ts')
    if order is None:
        log(f'puzzle blocked: {str(info)[:100]}'); return False
    b0 = c.balance()
    c.request('POST', '/faucet', data={'csrf_token': csrf, 'antibotlinks': ' '.join(order),
               'cf-turnstile-response': tok}, referer='/faucet')
    b1 = c.balance()
    if str(b1['tokens']) != str(b0['tokens']):
        d = int(b1['tokens'].replace(',','')) - int(b0['tokens'].replace(',',''))
        log(f'*** FAUCET CLAIMED {d:+d} ({b0["tokens"]} -> {b1["tokens"]}) ***')
        open('/home/user/phantom-browser/faucetz/data/claims.log', 'a').write(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} CLAIMED {d:+d} ({b0['tokens']} -> {b1['tokens']}) [exit]\n")
        save(c)
        return True
    log('faucet rejected'); return False

def main():
    log('=== EVERYTHING FARM waiting for tailscale exit ===')
    log(f'socks5: {SOCKS} | state: /home/user/ts/tailscaled.state')
    while True:
        ip = exit_ip()
        if ip and len(ip) > 6 and 'Failed' not in ip:
            break
        log('exit not routing yet — waiting for your device to join+advertise (re-check 60s)')
        time.sleep(60)
    log(f'*** EXIT LIVE — egress IP: {ip} (your home) ***')
    c = client()
    ads_circuit(c)
    while True:
        try:
            faucet_claim(c)
        except Exception as e:
            log(f'faucet error: {str(e)[:80]}')
        time.sleep(300)
        try:
            b = c.balance()
            log(f"tick: {b['tokens']} Tokens")
        except Exception:
            c = client()

if __name__ == '__main__':
    main()
