"""Proxy plumbing: parsing, per-container exit-IP verification, geo coherence.

Containers route ALL traffic through their proxy. The proxy's exit IP is
verified through the container's own browser (works for http/https/socks5),
and the container's locale/timezone are then aligned to the exit country —
fingerprint, headers, and IP always tell the same story.
"""
import json
import re
import urllib.parse


def parse(proxy_str: str) -> dict:
    """'socks5://user:pass@host:port' or 'host:port' (http) → playwright dict."""
    if not proxy_str or not str(proxy_str).strip():
        return {}
    s = str(proxy_str).strip()
    if "://" not in s:
        s = "http://" + s
    u = urllib.parse.urlsplit(s)
    scheme = (u.scheme or "http").lower()
    server = f"{scheme}://{u.hostname}:{u.port or (1080 if scheme.startswith('socks') else 8080)}"
    out = {"server": server}
    if u.username:
        out["username"] = urllib.parse.unquote(u.username)
    if u.password:
        out["password"] = urllib.parse.unquote(u.password)
    return out


def describe(proxy_str: str) -> dict:
    p = parse(proxy_str)
    if not p:
        return {"mode": "direct"}
    u = urllib.parse.urlsplit(p["server"])
    return {"mode": "proxy", "scheme": u.scheme, "host": u.hostname,
            "port": u.port, "auth": bool(p.get("username"))}


# Geo lookup via the container's own browser (honours the proxy automatically)
GEO_JS = r"""
async () => {
  try {
    const r = await fetch("https://ipwho.is/", {timeout: 10000});
    const j = await r.json();
    if (!j.success && j.success !== undefined) return {error: j.message || "geo failed"};
    return {query: j.ip, country: j.country, countryCode: j.country_code,
            timezone: j.timezone && j.timezone.id, isp: j.connection && j.connection.isp,
            org: j.connection && j.connection.org, as: j.connection && j.connection.asn,
            city: j.city};
  } catch (e) { return {error: String(e).slice(0, 120)}; }
}
"""


def geo_from_browser(engine, sid, timeout=45):
    """Fetch exit-IP geo THROUGH the container (proxy included) via page fetch."""
    return engine.evaluate_in(sid, GEO_JS, timeout_ms=timeout * 1000)


def align_identity(ident: dict, geo: dict) -> dict:
    """Rewrite identity locale/timezone/country from the proxy's exit geo."""
    if not geo or geo.get("error") or not geo.get("countryCode"):
        return ident
    cc = str(geo.get("countryCode", "")).upper()
    from .identity import GEO
    if cc in GEO:
        locale, tz, lang = GEO[cc]
        ident["languages"] = [locale, lang]
        ident["_locale"] = locale
        ident["_timezone"] = tz
        ident["_country"] = cc
    return ident


def validate(proxy_str: str) -> dict:
    """Parse + scheme sanity without launching anything."""
    try:
        p = parse(proxy_str)
        if not p:
            return {"ok": True, "mode": "direct"}
        u = urllib.parse.urlsplit(p["server"])
        if not u.hostname:
            return {"ok": False, "error": "missing host"}
        if not re.match(r"^(http|https|socks4|socks5)$", u.scheme):
            return {"ok": False, "error": f"unsupported scheme {u.scheme}"}
        return {"ok": True, **describe(proxy_str)}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}
