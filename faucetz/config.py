"""faucetz — Cloudflare-proof faucet claim pipeline (no browser engine needed).

Chain: B00H0O/cloudflare-solver sidecar mints Turnstile tokens over raw CDP
real Chrome → origin-direct HTTP client (Cloudflare edge fully bypassed via the
MX-origin leak) → template-matching antibot puzzle solver → claim POST.

All tunables via env (defaults shown):
  FPZ_ORIGIN_IP   192.99.154.214     origin server (outside Cloudflare)
  FPZ_HOST        faucetpayz.com
  FPZ_DATA        <pkg>/data         session.json, claims.log, learned templates
  FPZ_SITEKEY     0x4AAAAAAAB-TZt_lwYtViEL
  FPZ_SOLVER      http://localhost:1407
  CHROME_BIN      auto-detected (playwright cache chrome-for-testing)
"""
import os

PKG = os.path.dirname(os.path.abspath(__file__))

ORIGIN_IP = os.environ.get("FPZ_ORIGIN_IP", "192.99.154.214")
HOST = os.environ.get("FPZ_HOST", "faucetpayz.com")
SITEKEY = os.environ.get("FPZ_SITEKEY", "0x4AAAAAAAB-TZt_lwYtViEL")
FAUCET_URL = f"https://{HOST}/faucet"
DATA_DIR = os.environ.get("FPZ_DATA", os.path.join(PKG, "data"))
TPL_REPO = os.path.join(PKG, "templates")
TPL_LEARN = os.path.join(DATA_DIR, "templates")
SESSION_FILE = os.path.join(DATA_DIR, "session.json")
CLAIMS_LOG = os.path.join(DATA_DIR, "claims.log")
SOLVER_URL = os.environ.get("FPZ_SOLVER", "http://localhost:1407").rstrip("/")
SOLVER_DIR = os.path.join(PKG, "turnstile-solver")
SOLVER_BIN = os.environ.get(
    "FPZ_SOLVER_BIN", os.path.join(SOLVER_DIR, "target", "release", "turnstile-solver"))
CHROME_CANDIDATES = [
    os.environ.get("CHROME_BIN", ""),
    "/home/user/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome",
    "/home/user/.cache/ms-playwright/chromium-1243/chrome-linux64/chrome",
    "/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome",
    "/usr/bin/google-chrome", "/usr/bin/chromium",
]

for d in (DATA_DIR, TPL_LEARN):
    os.makedirs(d, exist_ok=True)


def chrome_bin():
    for c in CHROME_CANDIDATES:
        if c and os.path.exists(c):
            return c
    return None
