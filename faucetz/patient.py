import re, json, base64, io, time, sys, os
sys.path.insert(0, '/tmp/fzrun')
from PIL import Image
from faucetz.origin import OriginClient
from faucetz.session import load, save
from faucetz.antibot import solve_puzzle, load_templates
from faucetz.solver import ensure_sidecar, mint_turnstile, _kill_sidecar_tree

BUDGET = int(os.environ.get("PATIENT_BUDGET", "1500"))
T0 = time.time()
claims = 0
words, nums, numw = load_templates()
print("[patient] bank ready | templates:", len(words)+len(nums)+len(numw), flush=True)

c = OriginClient(); c.cookies = load()
print("[patient] balance:", c.balance()["tokens"], flush=True)
ensure_sidecar()

while time.time() - T0 < BUDGET:
    fs = c.faucet_state()
    if fs["state"] != "ready":
        print("[patient] faucet cooldown — farm paused until ready", flush=True)
        time.sleep(120); continue
    # cheap mint probe (90s max) — quota-window detector
    tok = None
    try:
        tok, el = mint_turnstile("https://faucetpayz.com/faucet", "0x4AAAAAAAB-TZt_lwYtViEL", timeout=90)
    except Exception as e:
        print(f"[patient] {time.strftime('%H:%M')} window closed ({str(e)[:60]}) — next probe in 4 min", flush=True)
        _kill_sidecar_tree()
        ensure_sidecar()
        time.sleep(240)
        continue
    print(f"[patient] WINDOW OPEN — token {len(tok)} chars in {el}", flush=True)
    st, html, _ = c.html(path="/faucet", referer="/account")
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if not csrf or len(codes) != 4 or len(imgs) < 5:
        print("[patient] structure unexpected — skip", flush=True); continue
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + "="*(-len(imgs[0])%4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(imgs[i+1] + "="*(-len(imgs[i+1])%4))))) for i in range(4)]
    order, info = solve_puzzle(phrase, word_ims, words, nums, numw, "pt")
    if order is None:
        print(f"[patient] SOLVER BLOCKED: {str(info)[:150]}", flush=True)
        for i, im in enumerate([phrase]+[w for _,w in word_ims]):
            im.save(f"/tmp/fzrun/pt-unknown-{int(time.time())}-{i}.png")
        break
    b0 = c.balance()
    st2, body2, loc2 = c.request("POST", "/faucet", data={
        "csrf_token": csrf, "antibotlinks": " ".join(order),
        "cf-turnstile-response": tok}, referer="/faucet")
    b1 = c.balance()
    if str(b1["tokens"]) != str(b0["tokens"]):
        d = int(b1["tokens"].replace(",","")) - int(b0["tokens"].replace(",",""))
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} CLAIMED {d:+d} ({b0['tokens']} -> {b1['tokens']})"
        print("***", line, "***", flush=True)
        open("/tmp/fzrun/faucetz/data/claims.log","a").write(line + "\n")
        save(c); claims += 1
    else:
        print("[patient] claim rejected — continuing probes", flush=True)
    time.sleep(60)
print(f"[patient] run done: {claims} claim(s)", flush=True)
