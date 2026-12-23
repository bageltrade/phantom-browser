"""faucetz CLI — status / claim / watch.

  python3 -m faucetz.cli status
  python3 -m faucetz.cli claim            # one claim attempt, full pipeline
  python3 -m faucetz.cli watch [--max N]  # claim whenever the faucet is ready
"""
import argparse
import base64
import io
import json
import re
import sys
import time

from PIL import Image

from . import session as sess
from .antibot import solve_puzzle, load_templates
from .config import (FAUCET_URL, SITEKEY, CLAIMS_LOG)
from .origin import OriginClient
from .solver import ensure_sidecar, mint_turnstile


def _balance(c):
    return c.balance()


def _history_tail(c, n=3):
    st, html, _ = c.html(path="/history", referer="/account")
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(
        r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)))
    return t[:300]


def cmd_status(_args):
    c, authed = sess.ensure_auth()
    b = _balance(c)
    print("session:", "AUTHED as %s" % b["username"] if authed else "NOT authed (set FPZ_USERNAME/FPZ_PASSWORD or data/credentials.json)")
    print("balance:", b.get("tokens"), "Tokens")
    fs = c.faucet_state()
    print("faucet:", fs["state"], "| cooldown timer:", fs["timer"], "s | last-attempt-retry-flag:", fs["retry"])


def cmd_claim(args):
    c, authed = sess.ensure_auth()
    if not authed:
        print("ERROR: no live session and no credentials — set FPZ_USERNAME/FPZ_PASSWORD "
              "or put {\"username\",\"password\"} in faucetz/data/credentials.json")
        return 2
    b0 = _balance(c)
    print(f"[auth] {b0['username']} | balance {b0['tokens']} Tokens", flush=True)

    fs = c.faucet_state()
    if fs["state"] != "ready" and fs["timer"]:
        wait = max(0, fs["ready_at"] - fs["now"])
        if wait > args.max_wait:
            print(f"cooldown: {wait}s remaining — aborting (max-wait {args.max_wait}s)")
            return 1
        print(f"cooldown {wait}s — waiting …", flush=True)
        time.sleep(min(wait + 2, args.max_wait))
        fs = c.faucet_state()

    print("[solver] ensuring sidecar …", flush=True)
    ensure_sidecar()
    print("[solver] minting turnstile token …", flush=True)
    tok, elapsed = mint_turnstile(FAUCET_URL, SITEKEY)
    print(f"[solver] token {len(tok)} chars in {elapsed}", flush=True)

    st, html, _ = c.html(path="/faucet", referer="/account")
    csrf = c.csrf_from(html)
    codes = re.findall(r'data-js-antibot="(\d+)"', html)
    imgs = re.findall(r'data:image/png;base64,([A-Za-z0-9+/=]+)', html)
    if not csrf or len(codes) != 4 or len(imgs) < 5:
        print(f"ERROR: faucet page structure unexpected (csrf={bool(csrf)} codes={len(codes)} imgs={len(imgs)})")
        return 2

    words, nums, numw = load_templates()
    phrase = Image.open(io.BytesIO(base64.b64decode(imgs[0] + "=" * (-len(imgs[0]) % 4))))
    word_ims = [(codes[i], Image.open(io.BytesIO(base64.b64decode(
        imgs[i + 1] + "=" * (-len(imgs[i + 1]) % 4))))) for i in range(4)]
    order, info = solve_puzzle(phrase, word_ims, words, nums, numw, "cli")
    print("[antibot]", order, "|", info, flush=True)
    if order is None:
        print("ERROR: puzzle has unlabeled styles — new unknown-*.png saved in "
              "faucetz/data/templates; label them (rename to word-<val>-<n>.png / "
              "num-<val>-<n>.png, register in antibot.py) and rerun.")
        return 3

    st2, body2, loc2 = c.request("POST", "/faucet", data={
        "csrf_token": csrf,
        "antibotlinks": " ".join(order),
        "cf-turnstile-response": tok,
    }, referer="/faucet")
    print(f"[claim] POST -> {st2} {loc2 or ''}", flush=True)

    fs2 = c.faucet_state()
    b1 = _balance(c)
    print(f"[verify] retry-flag: {fs2['retry']} | balance: {b1.get('tokens')} Tokens", flush=True)
    if str(b1.get("tokens")) != str(b0.get("tokens")):
        delta = int(str(b1["tokens"]).replace(",", "")) - int(str(b0["tokens"]).replace(",", ""))
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} CLAIMED {delta:+d} ({b0['tokens']} -> {b1['tokens']})\n"
        open(CLAIMS_LOG, "a").write(line)
        sess.save(c)
        print(f"*** CLAIM SUCCEEDED {delta:+d} Tokens ({b0['tokens']} -> {b1['tokens']}) ***")
        return 0
    print("claim rejected (retry:true) — puzzle/token/session windows all verified "
          "fresh; likely cooldown or new server rule.")
    return 1


def cmd_watch(args):
    done = 0
    for i in range(args.max):
        print(f"--- watch round {i + 1}/{args.max} ---", flush=True)
        rc = cmd_claim(argparse.Namespace(max_wait=args.max_wait))
        if rc == 0:
            done += 1
            if done >= args.claims:
                print("claimed enough — stopping")
                return 0
        time.sleep(args.interval)
    print(f"watch finished: {done} claim(s)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser("faucetz")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("claim")
    p.add_argument("--max-wait", type=int, default=3600, help="max cooldown wait (s)")
    sub.add_parser("watch").set_defaults(func=cmd_watch, claims=5, max=20, interval=120, max_wait=3600)
    p = sub.add_parser("watch2")
    p.add_argument("--claims", type=int, default=5)
    p.add_argument("--max", type=int, default=20)
    p.add_argument("--interval", type=int, default=120)
    p.add_argument("--max-wait", type=int, default=3600)
    args = ap.parse_args(argv)
    if args.cmd == "status":
        return cmd_status(args) or 0
    if args.cmd == "claim":
        return cmd_claim(args)
    if args.cmd == "watch":
        return cmd_watch(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
