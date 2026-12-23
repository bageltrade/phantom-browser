import re, json, base64, io, time, sys, os
sys.path.insert(0, '/tmp/fzrun')
from PIL import Image
from faucetz.origin import OriginClient
from faucetz.session import load, save
from faucetz.antibot import solve_puzzle, load_templates
from faucetz.solver import ensure_sidecar, mint_turnstile, _kill_sidecar_tree

BUDGET = int(os.environ.get("FARM_BUDGET", "520"))
T0 = time.time()
claims = 0
print("[farm] boot — templates loading …", flush=True)
words, nums, numw = load_templates()
print(f"[farm] bank: words={sorted(words)} nums={sorted(nums)} numw={sorted(numw)}", flush=True)

c = OriginClient(); c.cookies = load()
b = c.balance()
print(f"[farm] authed={b['authed']} balance={b['tokens']}", flush=True)

while time.time() - T0 < BUDGET:
    fs = c.faucet_state()
    if fs["state"] != "ready":
        wait = max(0, (fs["ready_at"] or 0) - (fs["now"] or 0))
        print(f"[farm] faucet {fs['state']} — cooldown {wait}s; stopping this run", flush=True)
        break
    b0 = c.balance()
    tok = None
    for attempt in range(2):
        try:
            tok, el = mint_turnstile("https://faucetpayz.com/faucet", "0x4AAAAAAAB-TZt_lwYtViEL")
            print(f"[farm] minted {len(tok)} chars in {el}", flush=True)
            break
        except Exception as e:
            print(f"[farm] mint fail {attempt+1}: {str(e)[:80]} — cooling 45s", flush=True)
            _kill_sidecar_tree(); time.sleep(45); ensure_sidecar()
    if not tok:
        continue
    st, html, _ = c.html(path="/faucet", referer="/account")
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if not csrf or len(codes) != 4 or len(imgs) < 5:
        print("[farm] structure unexpected — skip", flush=True); time.sleep(10); continue
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + "="*(-len(imgs[0])%4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(imgs[i+1] + "="*(-len(imgs[i+1])%4))))) for i in range(4)]
    order, info = solve_puzzle(phrase, word_ims, words, nums, numw, "farm")
    if order is None:
        print(f"[farm] SOLVER BLOCKED: {str(info)[:250]}", flush=True)
        for i, im in enumerate([phrase]+[w for _,w in word_ims]):
            im.save(f"/tmp/fzrun/unknown-{int(time.time())}-{i}.png")
        break
    print(f"[farm] solved: {order}", flush=True)
    st2, body2, loc2 = c.request("POST", "/faucet", data={
        "csrf_token": csrf, "antibotlinks": " ".join(order),
        "cf-turnstile-response": tok}, referer="/faucet")
    fs2 = c.faucet_state()
    b1 = c.balance()
    if str(b1["tokens"]) != str(b0["tokens"]):
        d = int(b1["tokens"].replace(",","")) - int(b0["tokens"].replace(",",""))
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} CLAIMED {d:+d} ({b0['tokens']} -> {b1['tokens']})"
        print("***", line, "***", flush=True)
        open("/tmp/fzrun/faucetz/data/claims.log","a").write(line + "\n")
        save(c); claims += 1
        time.sleep(20)
    else:
        print(f"[farm] rejected (retry:{fs2['retry']}) — pacing 40s", flush=True)
        time.sleep(40)

print(f"[farm] done: {claims} claim(s) | balance {c.balance()['tokens']}", flush=True)
