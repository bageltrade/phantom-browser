# ◉ phantom-browser

Headless-Chrome-as-a-service built for AI agents: coherent fingerprint stealth,
human-mode input, persistent sessions, and automatic Cloudflare handling —
driven through a dead-simple JSON API.

## Why two engines

| engine | JS patches (`add_init_script`) | best at |
|---|---|---|
| **patchright** (default) | ❌ no-op'd by design | Cloudflare / bot-check-heavy sites (CDP-level stealth, native values) |
| **playwright** | ✅ applied | sites that probe client-side JS fingerprints |

`config.json` → `"engine": "patchright" | "playwright"`. Sessions/profiles are
engine-scoped (`profiles/<engine>-<sid>`). Same API either way.

## Run

```bash
./bootstrap.sh                      # pip install + browser download
python3 -m phantom.server           # → http://0.0.0.0:8123
```

Config lives in `config.json` (see `config.example.json`): port, engine,
locale/timezone/viewport, proxy, `cf_timeout`, `max_sessions`,
`idle_close_secs`, `api_key` (empty = open), and the `stealth` block
(GPU strings, cores/memory, canvas/audio noise, seed).

## API

| method | path | body / query |
|---|---|---|
| POST | `/goto` | `{session?, url, timeout_ms?, solve?, screenshot?}` → page state + `cf` verdict + text + screenshot b64 |
| POST | `/act` | `{session?, actions:[…]}` — action types: `goto, click(selector/text/x+y), type(text, selector?, press_enter?), press(key), scroll(dy), move(x,y), wait(ms), extract_text, extract(selector, attr?), screenshot(full_page?), url, evaluate(js)` |
| GET | `/screenshot?session=&full=1` | PNG |
| GET | `/content?session=&mode=text\|html` | page content |
| GET | `/cookies?session=` | cookie jar (incl. `cf_clearance`) |
| GET | `/fp?session=` | live fingerprint self-report |
| POST | `/session/new` / `/session/close` | manage sessions |
| GET | `/sessions` `/health` | inventory / status |
| GET | `/` | live console (screenshot, click-through, type box, output, FP tab) |

## Cloudflare

`/goto` returns a verdict: `none` (no CF), `cleared` (challenge passed),
`challenge` (still stuck), `blocked` (denied — usually IP reputation).

- **Managed / non-interactive challenges** — solved automatically and fast
  (the canonical `nowsecure.nl` test clears from a *fresh* profile in seconds;
  `cf_clearance` persists in the profile so revisits skip the challenge).
- **Interactive "Verify you are human" checkbox** — located via CDP
  `DOM.getDocument(pierce: true)` (the widget sits in a closed shadow root),
  approached with humanized cursor motion and a press-hold-release click.
  Whether CF accepts depends on IP reputation & their mood; when it doesn't,
  the API says `challenge` honestly instead of pretending. Reliable auto-pass
  of interactive checkboxes generally needs a residential proxy and/or a
  commercial solver — wire one into `_try_turnstile` if you have one.

## Stealth (what the checks see)

- `navigator.webdriver` hidden; UA built from the real browser version (never
  `HeadlessChrome`); Sec-CH-UA headers coherent
- `window.chrome` runtime/app/csi/loadTimes present; UA-CH high-entropy values
  consistent; Permissions notifications not `prompt`; 5 native-style PDF
  plugins passing `instanceof PluginArray`; mimeTypes wired
- WebGL vendor/renderer = plausible desktop GPU (Mesa Intel UHD); canvas +
  AudioContext deterministic per-session noise; screen/outer/dpr coherent;
  `document.hasFocus()` true; cdc_/automation globals swept

`bot.sannysoft.com` from a fresh profile: **11/11 PASS** (screenshot in
`shots/sannysoft-playwright.png`, engine=playwright).

## Sessions & resources

Each session = a persistent Chrome profile (cookies, localStorage,
`cf_clearance` survive restarts). Hard cap `max_sessions` (oldest evicted),
idle reaper closes cold sessions — headless Chrome trees are memory-hungry;
on a 2 GB box keep ≤ 3-4 concurrent.

## Tests

```bash
python3 tests/test_api.py    # live battery against a running server
```
