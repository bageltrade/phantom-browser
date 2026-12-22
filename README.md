# ◉ phantom-browser

Headless-Chrome-as-a-service built for AI agents: multi-container with distinct
coherent fingerprint identities, per-container proxy/IP spoofing with geo-aligned
locale & timezone, layered captcha solving now fronted by a **vision-language
model** (NVIDIA nemotron VL) plus local strategies (Turnstile / reCAPTCHA v2+v3 /
hCaptcha / GeeTest / AWS WAF / arithmetic & image text), human-mode input,
persistent profiles, automatic Cloudflare handling, and crash recovery —
driven through a JSON API **and** an MCP server (stdio + HTTP transports).

**v0.4.0 upgrade — VLM captcha layer** (over v0.3.0's per-type strategies):

- New `phantom/vlm.py`: NVIDIA NIM client (OpenAI-compatible, reasoning-model
  aware — `reasoning_content` vs final `content`) for
  `nvidia/nemotron-3.5-super-vl-120b-a12b` at `https://integrate.api.nvidia.com/v1`.
- Three vision skills, wired into the cascade as the `vlm` strategy layer
  (after local click/math/slider, before the commercial solver):
  **read_text** — image/text captchas: model reads the code, engine types it
  **grid_cells** — image-grid captchas ("select all traffic lights"): model
  returns strict JSON `{rows, cols, cells:[[r,c]…]}`, engine clicks tile
  centers in absolute page coordinates (lands over iframes too), then Verify
  **slider_gap** — puzzle sliders: model estimates `{gap_fraction}`, engine
  drags with humanized easing to the exact offset
- Degradation is automatic and honest: if the VLM API is down (e.g. NVIDIA's
  image content-safety screening outage during development — text calls fine,
  image calls 503), the cascade notes `vlm: …` in `attempts` and continues
  with the local layers. `GET /vlm/probe` → `{text, vision}` health of both paths.
- Config: `config.json → "vlm_solver": {provider, model, base_url, api_key,
  timeout_s, max_tokens}` (key stays out of git; `config.example.json` ships empty).
- New fixtures: `tests/fixtures/text-svg.html` (SVG-text captcha no local
  strategy can read), `image-grid.html` (3×3 traffic-light grid), and
  `puzzle-slider.html` (gap-alignment slider). Battery: **43 passed / 0 failed**.

**v0.3.0 upgrades** over v0.2.0 (which added containers, proxies, MCP):

1. **Per-type captcha strategies** — the cascade now dispatches on the detected
   class instead of one generic click loop:
   `turnstile` → passive 12s, then ≥9s-spaced CDP-pierce clicks (CF resets
   verification when clicked mid-verify)
   `recaptcha-v2` / `hcaptcha` → pierce-or-geometry checkbox clicks
   `geetest` → humanized **slider drag** with overshoot-and-settle trajectory
   `image` → **arithmetic auto-solve** (parses "17 + 25 = ?", types the answer)
   `awswaf` → long passive patience (they clear themselves)
   `recaptcha-v3` → honest report: score-based, needs the solver API
   Every attempt is traced in the report's `attempts` list.
2. **Verify-after-every-strategy** — each layer re-detects and checks for a
   success marker before claiming victory; `captcha/submit` re-verifies too and
   reports `cleared`.
3. **Error handling hardening** — invalid JSON bodies → clean 400s; unknown
   containers/actions → structured 404s / per-action errors; every
   `Target crashed / closed` browser failure relaunches the container with its
   same identity + proxy and retries the operation once (`_submit_recover`).
4. **MCP grows to 15 tools** — new `phantom_captcha_current` (widget-region
   screenshot for agent-in-the-loop solving). Stdio + HTTP verified.
5. **Offline captcha test suite** — `tests/fixtures/*.html` simulate one page
   per captcha class (slider, checkboxes, iframe-pierce target, math form,
   self-clearing AWS WAF); the battery drives the *real* cascade against them.
   Battery: **39 passed / 0 failed**. Live proof: nowsecure.nl Turnstile
   solved end-to-end (cascade click) in v0.2.0, unchanged in v0.3.0.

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
| GET | `/captcha/status?container=` · `/captcha/current` (widget shot) · POST `/captcha/solve` · `/captcha/submit` `{text?\|token?}` | captcha lifecycle |
| GET | `/sessions` `/health` · POST `/session/new` `/session/close` | legacy aliases for containers |
| GET | `/` | live console (screenshot, click-through, type box, FP/captcha/containers tabs) |

## MCP

JSON-RPC 2.0 over **HTTP** (`POST /mcp` — `initialize`, `tools/list`,
`tools/call`, notifications honored) or **stdio** (newline-delimited, same
handler). 15 tools: `phantom_container_new, phantom_navigate, phantom_act,
phantom_screenshot, phantom_extract, phantom_content, phantom_cookies,
phantom_fingerprint, phantom_proxy_test, phantom_captcha_status,
phantom_captcha_current, phantom_captcha_solve, phantom_captcha_submit,
phantom_container_list, phantom_container_close`. Connect a client with:

```json
{ "command": "python3", "args": ["-m", "phantom.mcp_server"],
  "cwd": "/path/to/phantom-browser" }
```

## Captcha cascade

`/goto` (and `phantom_captcha_solve`) returns a report:
`{detected: turnstile|recaptcha-v2|recaptcha-v3|hcaptcha|geetest|awswaf|image|none,
 sitekey, solved, strategy, note}`.

Per-type, verify-every-step (all steps also appear in `attempts`):

1. **Passive settle** — managed challenges / AWS WAF often clear alone.
2. **Click** — checkbox widgets (Turnstile / reCAPTCHA v2 / hCaptcha): located
   inside closed shadow roots via CDP `DOM.getDocument(pierce: true)` +
   `DOM.getContentQuads`, humanized press-hold-release; Turnstile clicks are
   paced ≥9s apart because CF resets verification when clicked mid-verify.
   **Solves Cloudflare Turnstile** (verified live on nowsecure.nl).
3. **Interactive solvers** — GeeTest-style **slider drag** with overshoot and
   settle; arithmetic image-captchas auto-solved by parsing the question.
3b. **VLM layer** — `vlm_solver` configured (nemotron VL): reads image/text
   captchas, selects image-grid tiles, estimates puzzle-slider gaps.
4. **Commercial solver** — if `captcha_solver` is configured: Turnstile /
   reCAPTCHA v2+v3 / hCaptcha / GeeTest tokens injected via `INJECT_TOKEN_JS`.
5. **Agent-in-the-loop** — everything else: `/captcha/current` clips just the
   challenge region; your agent (or human) reads it and posts
   `/captcha/submit` `{text}` / `{token}`; the submit re-verifies and reports
   `cleared` honestly.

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
python3 tests/test_api.py    # live battery: 43 checks against a running server
```

Covers: multi-container identities (distinct fp/geo), storage isolation, all
four screenshot modes, **the full captcha cascade against 7 local fixture
pages** (`tests/fixtures/` — math, slider, both checkbox families, iframe
pierce target, turnstile div, self-clearing AWS WAF), captcha lifecycle,
the **VLM layer with live `/vlm/probe`** (strict `vlm`-strategy assertions
when the provider's vision path is up, honest-fallback assertions when it is
not), proxy test, error handling (400/404/unknown-action), MCP-over-HTTP with the
15-tool list, and container close. Stdio transport tested via a spawned
`python3 -m phantom.mcp_server` subprocess. Crash recovery (`Target crashed`
→ relaunch same identity → retry) is wired into goto/act/captcha paths.
