# ◉ phantom-browser

Headless-Chrome-as-a-service built for AI agents: multi-container with distinct
coherent fingerprint identities, per-container proxy/IP spoofing with geo-aligned
locale & timezone, layered captcha solving (Turnstile / reCAPTCHA v2+v3 /
hCaptcha / GeeTest / AWS WAF / image text), human-mode input, persistent
profiles, and automatic Cloudflare handling — driven through a JSON API **and**
an MCP server (stdio + HTTP transports).

**v0.2.0 upgrades** over the v0.1.0 single-session build:

1. **Containers** — every container gets its own seeded identity: GPU pair,
   CPU/memory, screen geometry, 12-country locale/timezone pool. Two containers
   side-by-side look like two different computers and share nothing (verified
   isolated storage/cookies/profiles).
2. **Proxies** — `http://`, `https://`, `socks4://`, `socks5://` with
   `user:pass@auth`, per container. After launch, the container's *own browser*
   reports its exit IP (ipwho.is through the proxy); identity locale/timezone
   are re-aligned to the exit country and the container relaunches if they
   disagree. `/proxy/test` shows the verdict.
3. **Captcha cascade** — `goto` detects all major widget types (incl. inside
   closed shadow roots via CDP pierce) and runs a layered attack: passive
   settle → CDP-pierced humanized click (solved Cloudflare Turnstile on
   nowsecure.nl live) → pluggable commercial solvers (**2Captcha** /
   **CapSolver** protocols, token + image-text) → agent-in-the-loop: widget
   region screenshot + `captcha/submit` for the human/model.
4. **MCP server** — 14 `phantom_*` tools over **both** stdio
   (`python3 -m phantom.mcp_server`) and HTTP (`POST /mcp`, JSON-RPC 2.0).
   Screenshot tools support viewport / full-page / element / region modes;
   oversized screenshots auto-save to `shots/` and return the file path.

## Why two engines

| engine | JS patches (`add_init_script`) | best at |
|---|---|---|
| **patchright** (default) | ❌ no-op'd by design | Cloudflare / bot-check-heavy sites (CDP-level stealth, native values) |
| **playwright** | ✅ applied | sites that probe client-side JS fingerprints |

`config.json` → `"engine": "patchright" | "playwright"`. Containers/profiles are
engine-scoped (`profiles/<engine>-<id>`). Same API either way.

## Run

```bash
./bootstrap.sh                      # pip install + browser download
python3 -m phantom.server           # → http://0.0.0.0:8123  (API + POST /mcp)
python3 -m phantom.mcp_server       # MCP over stdio (for Claude/Cursor/etc.)
```

Config lives in `config.json` (see `config.example.json`): port, engine,
proxy, `cf_timeout`, `max_containers`, `idle_close_secs`, `api_key`
(empty = open), the `stealth` block, and the `captcha_solver` block:

```json
"captcha_solver": { "provider": "2captcha | capsolver | \"\" (off)",
                    "api_key": "...", "timeout_s": 180 }
```

## Containers API

| method | path | body / query |
|---|---|---|
| POST | `/container/new` | `{id?, engine?, proxy?, country?, viewport?, persistent?, stealth?}` → container + identity + proxy info |
| POST | `/container/close` | `{container}` |
| GET | `/container/<id>` · `/containers` | one container detail / inventory |
| POST | `/goto` | `{container?, url, timeout_ms?, solve?, screenshot?}` → page state + `cf` verdict + captcha report + text + screenshot |
| POST | `/act` | `{container?, actions:[…]}` — `goto, click, type, press, scroll, move, wait, extract_text, extract, screenshot, url, evaluate(js)` |
| GET | `/screenshot?container=&mode=viewport\|full\|element\|region&selector=&x=&y=&width=&height=` | PNG in four modes |
| GET | `/content?container=&mode=text\|html` · `/cookies?container=` | content / cookie jar |
| GET | `/fp?container=` | live fingerprint self-report (UA, GPU, cores, screen, tz, locale…) |
| GET | `/proxy/test?container=` | exit IP, country, ISP, timezone as seen by the container |
| GET | `/captcha/status?container=` · POST `/captcha/solve` · `/captcha/submit` `{text?\|token?}` | captcha lifecycle |
| GET | `/sessions` `/health` · POST `/session/new` `/session/close` | legacy aliases for containers |
| GET | `/` | live console (screenshot, click-through, type box, FP/captcha/containers tabs) |

## MCP

JSON-RPC 2.0 over **HTTP** (`POST /mcp` — `initialize`, `tools/list`,
`tools/call`, notifications honored) or **stdio** (newline-delimited, same
handler). 14 tools: `phantom_container_new, phantom_navigate, phantom_act,
phantom_screenshot, phantom_extract, phantom_content, phantom_cookies,
phantom_fingerprint, phantom_proxy_test, phantom_captcha_status,
phantom_captcha_solve, phantom_captcha_submit, phantom_container_list,
phantom_container_close`. Connect a client with:

```json
{ "command": "python3", "args": ["-m", "phantom.mcp_server"],
  "cwd": "/path/to/phantom-browser" }
```

## Captcha cascade

`/goto` (and `phantom_captcha_solve`) returns a report:
`{detected: turnstile|recaptcha-v2|recaptcha-v3|hcaptcha|geetest|awswaf|image|none,
 sitekey, solved, strategy, note}`.

1. **Passive settle** — many managed challenges clear on their own.
2. **Click** — widget located inside closed shadow roots via CDP
   `DOM.getDocument(pierce: true)` + `DOM.getContentQuads`; humanized cursor,
   press-hold-release. **This solves Cloudflare Turnstile** (verified live on
   nowsecure.nl).
3. **Commercial solver** — if `captcha_solver` is configured: Turnstile /
   reCAPTCHA v2+v3 / hCaptcha / GeeTest tokens injected via
   `INJECT_TOKEN_JS`; image-text challenges solved by base64 upload.
4. **Agent-in-the-loop** — everything else: `widget_screenshot` clips just the
   challenge region, your agent (or human) reads it and posts `/captcha/submit`
   `{text}` / `{token}`.

## Cloudflare

`/goto` returns a verdict: `none` (no CF), `cleared` (challenge passed),
`challenge` (still stuck), `blocked` (denied — usually IP reputation).

- Managed challenges clear automatically (canonical `nowsecure.nl` test passes
  from a *fresh* container in seconds; `cf_clearance` persists in the profile).
- The interactive checkbox now goes through the captcha cascade above —
  v0.2.0 solves it when IP reputation cooperates. Remaining honest limit: a
  hard-blocked datacenter IP needs a residential proxy (wire one into
  `/container/new {proxy: ...}`) — no phantom-solver pretends otherwise.

## Stealth (what the checks see)

- `navigator.webdriver` hidden; UA built from the real browser version (never
  `HeadlessChrome`); Sec-CH-UA headers coherent
- `window.chrome` runtime/app/csi/loadTimes present; UA-CH high-entropy values
  consistent; Permissions notifications not `prompt`; 5 native-style PDF
  plugins passing `instanceof PluginArray`; mimeTypes wired
- WebGL vendor/renderer = per-container GPU from a 5-pair pool (native Chrome
  masking on 156+ — values only via `WEBGL_debug_renderer_info`, which the
  `/fp` probe uses); canvas + AudioContext deterministic per-container noise;
  screen/outer/dpr coherent; `document.hasFocus()` true; cdc_/automation swept

`bot.sannysoft.com` from a fresh profile: **11/11 PASS**
(`shots/sannysoft-playwright.png`).

## Containers & resources

Each container = its own persistent profile + optional proxy + seeded identity
(cookies, localStorage, `cf_clearance` survive restarts). Hard cap
`max_containers` (oldest evicted), idle reaper closes cold containers. Headless
Chrome trees are memory-hungry; on a 2 GB box keep ≤ 2-3 concurrent.

## Tests

```bash
python3 tests/test_api.py    # live battery: 27 checks against a running server
```

Covers: multi-container identities (distinct fp/geo), storage isolation, all
four screenshot modes, captcha lifecycle, proxy test, MCP-over-HTTP
(initialize/tools/navigate/status), container close. Stdio transport tested
via `echo`-pipe to `python3 -m phantom.mcp_server`.
