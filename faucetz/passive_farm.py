"""Passive-mint farm — the proven path (origin-directed Chrome, page's own widget).

One cycle: ensure session -> passive mint on /faucet -> ads circuit (fresh mint
per ad, tokens are single-use) -> faucet claim -> rest 5 min -> repeat.
The active-stub mint is signature-blocked since Dec-22; passive (page's own JS
renders the widget, token read via CDP) is what minted successfully.
"""
import re, time, base64, io, secrets, argparse
from PIL import Image
from .origin import OriginClient
from . import session, solver, ads, antibot
from .config import ORIGIN_IP, HOST

MINT_URL = f"https://{HOST}/faucet"
RESOLVE = {"faucetpayz.com": ORIGIN_IP}


def _mint_cookies(c):
    return [{"name": k, "value": v, "domain": "faucetpayz.com", "path": "/"}
            for k, v in c.cookies.items()]


def mint(c, timeout=150):
    tok, el = solver.mint_turnstile_passive(
        MINT_URL, timeout=timeout, cookies=_mint_cookies(c), resolve_map=RESOLVE)
    if not tok:
        raise RuntimeError(f"no token minted in {el}s (window closed)")
    return tok, el


def faucet_claim(c, tok):
    st, html, _ = c.html(path="/faucet", referer="/account")
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if not csrf or len(codes) != 4 or len(imgs) < 5:
        return None, "page structure unexpected"
    words, nums, numw = antibot.load_templates()
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + "=" * (-len(imgs[0]) % 4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(
        imgs[i + 1] + "=" * (-len(imgs[i + 1]) % 4))))) for i in range(4)]
    order, info = antibot.solve_puzzle(phrase, word_ims, words, nums, numw, "farm")
    if order is None:
        return None, "puzzle unsolved"
    b0 = c.balance()["tokens"]
    st2, body, loc = c.request("POST", "/faucet", data={
        "csrf_token": csrf,
        "antibotlinks": " ".join(order),
        "cf-turnstile-response": tok,
    }, referer="/faucet")
    b1 = c.balance()["tokens"]
    if str(b1) != str(b0):
        return int(str(b1).replace(",", "")) - int(str(b0).replace(",", "")), "claimed"
    return 0, f"no delta (POST {st2} {loc or ''})"


def ads_circuit(c, first_tok):
    st, html, _ = c.html(path="/ads", referer="/account")
    items = ads.list_ads(c, html)
    csrf = ads.surf_csrf(c, html)
    print(f"[ads] {len(items)} ads available", flush=True)
    earned, tok, used_first = 0, first_tok, False
    for i, a in enumerate(items):
        if not used_first:
            t, used_first = tok, True
        else:
            try:
                t, _ = mint(c)
            except Exception as e:
                print(f"[ads] mint fail on ad {i+1}: {str(e)[:60]}", flush=True)
                break
        name = secrets.token_hex(16)
        c.request("GET", f"/view/{a['uid']}/{name}", referer="/ads",
                  extra_headers={"X-Requested-With": "XMLHttpRequest"})
        time.sleep(a["duration"] + 2.5)
        ok, msg, csrf = ads.verify(c, a["uid"], name, t, csrf)
        print(f"[ads] {i+1}/{len(items)} {a['uid'][:8]} -> {'OK' if ok else msg[:40]}",
              flush=True)
        if not ok:
            break
        earned += 1
        time.sleep(1.5)
    return earned


def cycle():
    c, authed = session.ensure_auth()
    if not authed:
        print("[farm] no auth — skipping cycle", flush=True)
        return
    b = c.balance()
    print(f"[farm] authed {b['username']} | {b['tokens']} Tokens", flush=True)
    try:
        tok, el = mint(c)
    except Exception as e:
        print(f"[farm] window closed ({str(e)[:60]}) — retry next cycle", flush=True)
        return
    print(f"[farm] MINT OK {len(tok)}ch in {el}s", flush=True)
    n = ads_circuit(c, tok)
    if n:
        print(f"[farm] circuit credited {n} ads", flush=True)
        try:
            tok2, _ = mint(c)
        except Exception as e:
            print(f"[farm] faucet mint fail: {str(e)[:50]}", flush=True)
            return
        d, msg = faucet_claim(c, tok2)
        print(f"[farm] faucet: {msg} ({d if d is not None else '-'})", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    p.add_argument("--interval", type=int, default=300)
    a = p.parse_args()
    while True:
        try:
            cycle()
        except Exception as e:
            print(f"[farm] cycle error: {str(e)[:120]}", flush=True)
        if a.once:
            break
        time.sleep(a.interval)
