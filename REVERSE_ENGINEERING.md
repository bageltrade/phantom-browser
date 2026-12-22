# faucetpayz.com — Reverse-Engineering Dossier

Compiled 2026-12 · sources: Wayback CDX snapshots (homepage 2023-07, `/login` 2025-05-03 & 2025-08-11 — identical), live origin probes (curl + phantom patchright Chrome 156), live container traffic. No credentials in this file.

## 1. Protection model (layered)

| Layer | Mechanism | Observed behavior |
|---|---|---|
| Edge | Cloudflare managed challenge | All **HTML** navigations challenge-eligible; non-browser TLS (curl) → instant `403` + `Cf-Mitigated: challenge` header |
| Edge | CF JavaScript Detections (`/cdn-cgi/challenge-platform/scripts/jsd/main.js`, `__CF$cv$params`) | Passive device signals on every page, no UI |
| Page | **Explicit Turnstile widget on /login** | `<div class="cf-turnstile" data-sitekey="0x4AAAAAAAB-TZt_lwYtViEL">` + `challenges.cloudflare.com/turnstile/v0/api.js` (async defer) |
| Site | Own device fingerprint cookies | `device_id`, `device_fp` (plus `ref`, `bs-theme`) set on first HTML responses — anti-multi-account faucet fraud |
| Net | **Static assets are NOT challenged** | `/assets/*` fetched directly from origin via curl → `200` (only HTML goes through the challenge). Key recon lever. |

Observed challenge flux: on a datacenter IP the challenge releases intermittently (~1-in-3 navigations after prior automated history; fresh proxy exits often release on 1st try). `cf_clearance` is minted per exit-IP — profile persistence across navigations is what actually holds a release.

## 2. Stack

- Custom PHP backend (per-render CSRF token `csrfToken`, 32-hex, session-bound; no framework generator meta)
- Theme: Dashox (Velzon-family) on Bootstrap 5.3.3, jQuery 3.6.0, Notyf 3.10 toasts, SweetAlert, metisMenu/simplebar/waves on older pages
- Analytics: GA `G-0E7RZ0BCR6`; ads: pubfuture (`cdn.pubfuture-ad.com`), bmcdn6.com loader
- Site JS `assets/dashox/js/oxdhome.js` = cosmetics only (header scroll, dark mode, referral copy) — **no AJAX login interception**

## 3. Login protocol (exact)

`GET /login` renders (per Wayback 2025-05 & 2025-08, byte-identical structure):

```html
<form method="POST">                       <!-- posts back to /login, native full-page -->
  <input type="hidden" name="csrfToken" value="…32-hex…">   <!-- minted per page render -->
  <input type="text"     name="username" id="username" placeholder="Username" required>
  <input type="password" name="password" id="password" placeholder="Password" required>
  <input type="number"   name="2fa"      id="2fa" placeholder="2FA Token" pattern="[0-9]*">  <!-- optional -->
  <input type="checkbox" name="remember" id="rememberMe" checked>
  <button type="submit" class="btn_gradient_one w-100">Login</button>
  <!-- Turnstile injects hidden input name="cf-turnstile-response" into this form at render -->
</form>
```

POST body: `csrfToken`, `username`, `password`, `2fa` (optional), `remember` (`on` when checked), `cf-turnstile-response` (Turnstile token). The Turnstile widget **must** produce a token or server-side validation fails. No XHR — success/failure is a server round-trip (toast via Notyf on error; redirect expected on success — confirm live).

## 4. Phantom sign-in runbook

1. `POST /container/new {"id": "…persistent-id…"}` — same id = same profile = restored `cf_clearance` + device cookies (big release advantage).
2. `POST /goto {"url": "https://faucetpayz.com/login"}` — auto CF release loop (paced Turnstile-safe clicks + verified-stuck reloads).
3. Engine auto-captcha solves the login **Turnstile** automatically (click strategy, token-first waits for `cf-turnstile-response`).
4. In ONE act (beats challenge flux between calls): type into `#username`, type into `#password`, click `button[type=submit]`, wait, read `location.href` + body. `act` auto-cloudflare covers a challenge on the POST response.
5. Verify: session cookie appears in `/cookies`, URL leaves `/login`.

## 5. Recon levers that worked (method notes)

- Wayback CDX per-path listing → full HTML of challenged pages without touching the challenge (`web.archive.org/web/<ts>id_/<url>` for raw original).
- Origin asset bypass: any `/assets/*` path fetched directly (curl/urllib) skips CF entirely → site JS source without a browser.
- Live `/cookies` + `/fp` from phantom containers → enumerate the site's own fingerprint cookie set.
- Non-browser probe: `403` + `Cf-Mitigated: challenge` confirms edge-only challenge (no origin error pages leak).
