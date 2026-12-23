# faucetz — Cloudflare-proof faucet claim pipeline

Everything linked together: **Turnstile token minting** (vendored
[B00H0O/cloudflare-solver](https://github.com/B00H0O/cloudflare-solver), MIT — raw CDP real
Chrome, no driver layer, the only approach Turnstile's client gating accepts) +
**origin-direct HTTP** (Cloudflare edge fully bypassed via the MX-origin leak:
`mail.faucetpayz.com → 192.99.154.214`) + **self-learning antibot puzzle solver**
(template matching, no OCR engine) + **persistent session** with auto-relogin.

Proven live: +5 Tokens credited (226 → 231), see `REVERSE_ENGINEERING.md` §7–9.

## Setup

```bash
# 1. solver sidecar builds+launches automatically on first claim (needs cargo + chrome)
export CHROME_BIN=/path/to/chrome          # auto-detected if in the default places

# 2. credentials for (re)login — NEVER committed
export FPZ_USERNAME=tundefund0@gmail.com
export FPZ_PASSWORD='...'
# or: faucetz/data/credentials.json {"username": "...", "password": "..."}

# 3. go
python3 -m faucetz.cli status
python3 -m faucetz.cli claim
python3 -m faucetz.cli watch --claims 5 --interval 180
```

Session cookie (7-day remember) persists in `faucetz/data/session.json` (gitignored).
Learned puzzle templates: repo `faucetz/templates/` (committed) + `faucetz/data/templates/`
(gitignored overlay where new unknown styles land — label and move them into the bank).
