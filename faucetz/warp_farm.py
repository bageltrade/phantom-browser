"""WARP mint-window farm — mint through Cloudflare WARP egress (socks5), claim IP-consistent.

WARP (wgcf account + wireproxy userspace tunnel on socks5://127.0.0.1:25333) gives
the sandbox Cloudflare-consumer IP posture (warp=on, 2a09:bac1::/32 or CGNAT 104.28.x).
Chrome cannot do host-resolver-MAP under --proxy-server, so the browser path runs
through the CF edge; when CF is lenient (mint window), the interstitial clears and
the site widget mounts -> token. Claims then go origin-direct through the SAME
WARP egress (faucetpayz origin sees a WARP IP on both mint and claim).
"""
import os, time, json, argparse

WARP_SOCKS = os.environ.get("WARP_SOCKS", "socks5://127.0.0.1:25333")
CHROME = "/home/user/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome"


def proxy_ok():
    import urllib.request, socket
    try:
        # curl-less check via cf trace through the socks port
        import subprocess
        out = subprocess.run(["curl", "-s", "--socks5-hostname", WARP_SOCKS.replace("socks5://", ""),
                              "https://www.cloudflare.com/cdn-cgi/trace", "--max-time", "15"],
                             capture_output=True, text=True, timeout=20).stdout
        return "warp=on" in out, out
    except Exception:
        return False, ""


def mint_via_warp(attempts=1, wait_each=45):
    """botasaurus through WARP edge; wait for interstitial clearance + widget; assist render."""
    import sys
    sys.path.insert(0, "/home/user/phantom-browser")
    from botasaurus.browser import Driver, Wait
    from faucetz.origin import UA
    sess = json.load(open("/home/user/phantom-browser/faucetz/data/session.json"))
    cks = [{"name": k, "value": v, "domain": ".faucetpayz.com", "path": "/"}
           for k, v in sess["cookies"].items()]
    for n in range(1, attempts + 1):
        d = Driver(headless=False, block_images_and_css=False, profile="warpfarm",
                   chrome_executable_path=CHROME, proxy=WARP_SOCKS,
                   arguments=["--enable-webgl", "--use-gl=angle", "--use-angle=swiftshader",
                              "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader",
                              f"--user-agent={UA}"])
        try:
            d.get("https://faucetpayz.com/robots.txt")
            d.add_cookies(cks)
            d.get("https://faucetpayz.com/faucet", wait=Wait.LONG)
            # wait for interstitial to clear (mint window) up to wait_each s
            cleared = False
            for i in range(wait_each // 4):
                time.sleep(4)
                t = d.title or ""
                if "moment" not in t.lower():
                    cleared = True
                    break
            if not cleared:
                print(f"[warp] attempt {n}: edge kept the challenge {wait_each}s", flush=True)
                continue
            time.sleep(6)
            print(f"[warp] attempt {n}: cleared -> {d.title[:30]}", flush=True)
            d.run_js("""return (function(){
              const el=document.querySelector('.cf-turnstile');
              if(!el||!window.turnstile) return 'PREP-FAIL';
              try{window.turnstile.remove(el);}catch(e){}
              window.__pt={token:null};
              turnstile.render(el,{sitekey:el.getAttribute('data-sitekey'),callback:function(t){
                const i=document.querySelector('input[name=cf-turnstile-response]');if(i)i.value=t;
                window.__pt.token=t;}});
              return 'RENDERED';})()""")
            for i in range(14):
                time.sleep(4)
                v = d.run_js("return (window.__pt&&window.__pt.token)||''")
                if v and len(str(v)) > 100:
                    return str(v)
                if not d.run_js("return document.querySelectorAll('iframe[src*=challenges]').length") and i == 6:
                    d.run_js("""return (function(){const el=document.querySelector('.cf-turnstile');
                    if(window.turnstile){try{window.turnstile.reset()}catch(e){}} return 'reset';})()""")
        finally:
            d.close()
    return None


def claim(tok):
    """origin-direct through the same WARP egress (IP-consistent claim)."""
    import sys
    sys.path.insert(0, "/home/user/phantom-browser")
    from faucetz.origin import OriginClient
    import re, base64, io
    from PIL import Image
    from faucetz import antibot
    c = OriginClient(proxy=WARP_SOCKS)
    st, html, _ = c.html(path="/faucet", referer="/account")
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if not csrf or len(codes) != 4 or len(imgs) < 5:
        print(f"[claim] page unexpected csrf={bool(csrf)} codes={len(codes)} imgs={len(imgs)}", flush=True)
        return
    words, nums, numw = antibot.load_templates()
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + "=" * (-len(imgs[0]) % 4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(
        imgs[i + 1] + "=" * (-len(imgs[i + 1]) % 4))))) for i in range(4)]
    order, info = antibot.solve_puzzle(phrase, word_ims, words, nums, numw, "warp")
    if order is None:
        print("[claim] puzzle unsolved", flush=True)
        return
    b0 = c.balance()
    st2, body, loc = c.request("POST", "/faucet", data={
        "csrf_token": csrf, "antibotlinks": " ".join(order),
        "cf-turnstile-response": tok}, referer="/faucet")
    b1 = c.balance()
    print(f"[claim] POST {st2} | {b0.get('tokens')} -> {b1.get('tokens')} Tokens", flush=True)
    if str(b1.get("tokens")) != str(b0.get("tokens")):
        open("/home/user/claims.log", "a").write(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} WARP-CLAIM {b0.get('tokens')} -> {b1.get('tokens')}\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--interval", type=int, default=600)
    p.add_argument("--max-cycles", type=int, default=0)
    a = p.parse_args()
    ok, trace = proxy_ok()
    print(f"[warp] egress ok={ok} | {trace[:80]}", flush=True)
    cyc = 0
    while True:
        cyc += 1
        tok = mint_via_warp(attempts=2, wait_each=45)
        if tok:
            print(f"[warp] *** TOKEN {len(tok)}ch — claiming ***", flush=True)
            try:
                claim(tok)
            except Exception as e:
                print(f"[claim] err {str(e)[:100]}", flush=True)
        else:
            print(f"[warp] cycle {cyc}: no window", flush=True)
        if a.max_cycles and cyc >= a.max_cycles:
            break
        time.sleep(a.interval)
