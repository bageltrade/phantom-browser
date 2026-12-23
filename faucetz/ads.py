"""Paid-to-click ads automation (reverse-engineered from ads.js v5.3.0-2).

Flow per ad (verified against /assets/scripts/neo/ads.js):
  1. card -> uid (data-js-surf) + duration seconds
  2. client generates a random 32-hex window name
  3. GET /view/{uid}/{name}  — server records (name, start) in the session
     and bounces to the advertiser
  4. wait duration + 2s slack (server checks elapsed)
  5. POST /ajax/verify (XHR): csrf_token, uid, cf-turnstile-response, c=name
     -> JSON {status:200 => credited, message, csrf_token (next)}
  6. one view at a time — the session holds a single window name
"""
import json as _json
import re, time, secrets

from .origin import OriginClient

SLACK = 2.0


def list_ads(client, html=None):
    if html is None:
        _, html, _ = client.html(path="/ads", referer="/account")
    cards = re.findall(r'href="/view/([a-f0-9]{32})"[^>]*data-js-duration="(\d+)"', html)
    # de-dup (cards render twice: desktop + mobile markup)
    seen, out = set(), []
    for uid, dur in cards:
        if uid not in seen:
            seen.add(uid)
            out.append({"uid": uid, "duration": int(dur)})
    return out


def surf_csrf(client, html=None):
    if html is None:
        _, html, _ = client.html(path="/ads", referer="/account")
    m = re.search(r'id="surfForm"[\s\S]{0,300}?name="csrf_token"\s+value="([a-f0-9]{64})"', html)
    return m.group(1) if m else None


def view_ad(client, uid, duration, token, csrf):
    """One full view cycle. Returns (ok, message, next_csrf)."""
    name = secrets.token_hex(16)
    st, body, loc = client.request("GET", f"/view/{uid}/{name}", referer="/ads",
                                   extra_headers={"X-Requested-With": "XMLHttpRequest"})
    time.sleep(duration + SLACK)
    ok, msg, csrf = verify(client, uid, name, token, csrf)
    return ok, msg, csrf


def verify(client, uid, name, token, csrf):
    """Verify-only (the view stamp persists while retry:true — free retries)."""
    st2, body2, loc2 = client.request("POST", "/ajax/verify",
        data={"csrf_token": csrf, "uid": uid,
              "cf-turnstile-response": token, "c": name},
        referer="/ads",
        extra_headers={"X-Requested-With": "XMLHttpRequest"})
    try:
        js = _json.loads(body2)
    except Exception:
        return False, f"non-json verify response ({st2}): {body2[:120]}", csrf
    ok = js.get("status") == 200
    return ok, js.get("message", ""), js.get("csrf_token", csrf)
