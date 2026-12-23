# Cobalt userscript — FaucetPayz AutoClaimer

`faucetpayz-claimer.user.js` is the entire claim pipeline ported to run **inside the
Cobalt browser's WebView** (works in any userscript host: Cobalt Extensions → import,
Firefox w/ Tampermonkey, Kiwi, etc.).

## Why this beats everything on mobile
- The **Android WebView mints the Turnstile token natively** — real device, real
  fingerprint, no automation flags, nothing for CF's client gating or stub
  signatures to catch. The token appears in the hidden input like it does for a
  human user.
- The **puzzle solver is embedded** (49 templates, all 6 art style families, values
  1-10 + 50/101/202/500/505) — same normalization/largest-CC/soft-Dice/blob
  segmentation as the repo's `antibot.py`, verified byte-identical output on live
  puzzles.
- **On-device learning**: unknown art styles trigger a one-tap labeler; new
  templates persist in `localStorage` and merge with the embedded bank forever after.
- **Auto-claim loop**: mint → solve → POST → verify balance → wait for cooldown → repeat.
  Pause/resume from the on-page panel.

## Install (Cobalt)
1. Build Cobalt from this repo's sibling checkout (`poachdarling/Colbot`) or install your APK.
2. Extensions → Import userscript → pick `faucetpayz-claimer.user.js`.
3. Log into faucetpayz.com once in any profile (session cookie is what the script uses).
4. Open https://faucetpayz.com/faucet — the panel appears bottom-left and starts farming.

## Building the template bundle
After labeling new styles in the Python pipeline (`faucetz/data/templates/`), refresh
the embedded bank:

    python3 faucetz/cobalt/build.py

## Verification
`node` test harness: extract `TPL` + engine from the userscript, run against a live
puzzle dump, compare with `faucetz.antibot.solve_puzzle` — outputs are identical
(codes + phrase values, including the 2<->3 and alternative-assignment repairs).


## AdSurfer (`faucetpayz-ads.user.js`) — paid-to-click automation

Reverse-engineered from `ads.js v5.3.0-2`: each ad opens `/view/{uid}/{name}` (random
32-hex name) which records `(name, start)` in the session; after `duration + 2s`
`POST /ajax/verify` credits the view with `{csrf_token, uid, cf-turnstile-response, c=name}`.
The script runs the whole circuit (10 ads / ~55s watch time when stocked), chains the
rotating csrf tokens, mints each view's Turnstile token naturally in the WebView, and
loops. Repo-side equivalent: `faucetz/ads.py` + `python3 -m faucetz.cli ads`.
