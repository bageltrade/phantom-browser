"""Botasaurus minter (zile42O/get-cf-turnstile approach, adapted).

Load faucetpayz origin-directed (no CF edge), inject session cookies, let the
page's own widget render, tick the challenge iframe with Space when it mounts.
SANDBOX VERDICT (Dec-23): CF's client-gating never mounts the challenges iframe
in GPU-less sandbox browsers (raw chrome AND botasaurus) — tokens only mint on
the user's device (Cobalt MCP), which minted successfully (858-char, credited).
"""
import json, time
from botasaurus.browser import Driver, Wait


def mint(session_cookies, url="https://faucetpayz.com/faucet",
         resolve_ip="192.99.154.214", ua=None, attempts=3):
    cks = [{"name": k, "value": v, "domain": ".faucetpayz.com", "path": "/"}
           for k, v in session_cookies.items()]
    args = [f"--host-resolver-rules=MAP faucetpayz.com {resolve_ip}"]
    if ua:
        args.append(f"--user-agent={ua}")
    for n in range(1, attempts + 1):
        d = Driver(headless=False, block_images_and_css=False,
                   chrome_executable_path="/home/user/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome",
                   arguments=args)
        try:
            d.get("https://faucetpayz.com/robots.txt")
            d.add_cookies(cks)
            d.get(url, wait=Wait.LONG)
            time.sleep(11)
            d.run_js("""return (function(){
              const el=document.querySelector('.cf-turnstile');
              if(!el) return 'NOWIDGET';
              try{window.turnstile.remove(el);}catch(e){}
              window.__pt={token:null};
              turnstile.render(el,{sitekey:el.getAttribute('data-sitekey'),callback:function(t){
                const i=document.querySelector('input[name=cf-turnstile-response]');if(i)i.value=t;
                window.__pt.token=t;}});
              return 'RENDERED';})()""")
            ticked = False
            for i in range(16):
                time.sleep(4)
                v = d.run_js("return (window.__pt&&window.__pt.token)||''")
                if v and len(str(v)) > 100:
                    return str(v)
                if not ticked and d.run_js(
                        "return document.querySelectorAll('iframe[src*=challenges]').length"):
                    try:
                        d.focus("iframe[src*=challenges]", wait=5)
                        time.sleep(1.2)
                        d.type(" ")
                        ticked = True
                    except Exception:
                        pass
        finally:
            d.close()
    return None
