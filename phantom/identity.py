"""Per-container coherent identity generation.

Every container gets a stable, seeded identity where ALL signals agree:
UA version ↔ Sec-CH-UA ↔ platform ↔ GPU strings ↔ screen ↔ cores ↔ memory
↔ locale ↔ timezone ↔ proxy geo. Random per container, deterministic per id.
"""
import json
import random

# Real Linux/Mesa GPU pairs (vendor, renderer) — coherent with Linux x86_64 UA
GPU_POOL = [
    ("Mesa", "ANGLE (Intel, Mesa Intel(R) UHD Graphics 620 (CML GT2), "
             "OpenGL 4.6 (Core Profile) Mesa 24.0.9)"),
    ("Mesa", "ANGLE (Intel, Mesa Intel(R) Iris(R) Xe Graphics (TGL GT2), "
             "OpenGL 4.6 (Core Profile) Mesa 23.3.1)"),
    ("Mesa", "ANGLE (AMD, AMD Radeon RX 6600 (radeonsi navi23 LLVM 15.0.7), "
             "OpenGL 4.6 (Core Profile) Mesa 23.3.1)"),
    ("Mesa", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060/PCIe/SSE2, "
             "OpenGL 4.6 (Core Profile) Mesa 24.0.3)"),
    ("Mesa", "ANGLE (Intel, Mesa Intel(R) UHD Graphics (CML GT2), "
             "OpenGL 4.6 (Core Profile) Mesa 24.0.9)"),
]

SCREENS = [(1366, 768), (1440, 900), (1536, 864), (1600, 900), (1920, 1080)]

# country -> (locale, timezone, extra language)
GEO = {
    "US": ("en-US", "America/New_York", "en"),
    "GB": ("en-GB", "Europe/London", "en"),
    "DE": ("de-DE", "Europe/Berlin", "de"),
    "FR": ("fr-FR", "Europe/Paris", "fr"),
    "ES": ("es-ES", "Europe/Madrid", "es"),
    "BR": ("pt-BR", "America/Sao_Paulo", "pt"),
    "JP": ("ja-JP", "Asia/Tokyo", "ja"),
    "NG": ("en-NG", "Africa/Lagos", "en"),
    "IN": ("en-IN", "Asia/Kolkata", "en"),
    "CA": ("en-CA", "America/Toronto", "en"),
    "NL": ("nl-NL", "Europe/Amsterdam", "nl"),
    "SG": ("en-SG", "Asia/Singapore", "en"),
}


def generate(seed_str: str, browser_version: str, country: str = "",
             overrides: dict = None) -> dict:
    """Build a full stealth config for one container. Same seed → same identity."""
    rng = random.Random(hash(seed_str) & 0xFFFFFFFF)
    v = browser_version.split(".")[0]
    gpu_v, gpu_r = GPU_POOL[rng.randrange(len(GPU_POOL))]
    w, h = SCREENS[rng.randrange(len(SCREENS))]
    if country and country.upper() in GEO:
        locale, tz, lang = GEO[country.upper()]
    else:
        cc = rng.choice(list(GEO))
        locale, tz, lang = GEO[cc]
        country = cc
    ident = {
        "languages": [locale, lang],
        "platform": "Linux x86_64",
        "cores": rng.choice([4, 6, 8, 8, 12, 16]),
        "memory": rng.choice([4, 8, 8, 16]),
        "dpr": 1,
        "gpu_vendor": gpu_v,
        "gpu_renderer": gpu_r,
        "brands_ua": "",
        "platform_version": f"{rng.choice(['6.1','6.2','6.5','6.6','6.8'])}.{rng.randrange(0,60)}",
        "architecture": "x86",
        "bitness": "64",
        "wow64": False,
        "model": "",
        "mobile": False,
        "seed": rng.randrange(1, 2**31),
        "canvas_noise": True,
        "audio_noise": True,
        "screen": {"width": w, "height": h},
    }
    for k, val in (overrides or {}).items():
        if val not in (None, "", []):
            ident[k] = val
    ident["_country"] = (country or "").upper()
    ident["_locale"] = locale
    ident["_timezone"] = tz
    ident["_ua_hint_major"] = v
    return ident


def context_kwargs(ident: dict, browser_version: str, proxy: dict = "") -> dict:
    from .stealth import build_ua
    ua = build_ua(browser_version)
    v = browser_version.split(".")[0]
    locale = ident.get("_locale", "en-US")
    tz = ident.get("_timezone", "America/New_York")
    kw = {
        "user_agent": ua,
        "locale": locale,
        "timezone_id": tz,
        "viewport": {"width": ident["screen"]["width"],
                     "height": ident["screen"]["height"]},
        "device_scale_factor": ident.get("dpr", 1),
        "color_scheme": "light",
        "is_mobile": False,
        "has_touch": False,
        "extra_http_headers": {
            "Accept-Language": f"{locale},en;q=0.9",
            "Sec-CH-UA": f'"Chromium";v="{v}", "Google Chrome";v="{v}", '
                         f'"Not-A.Brand";v="99"',
            "Sec-CH-UA-Platform": '"Linux"',
            "Sec-CH-UA-Mobile": "?0",
        },
    }
    if proxy:
        kw["proxy"] = proxy
    return kw


def summarize(ident: dict) -> dict:
    keys = ("platform", "cores", "memory", "gpu_vendor", "screen",
            "languages", "seed", "_country", "_locale", "_timezone")
    return {k: ident.get(k) for k in keys}


def to_json(ident: dict) -> str:
    return json.dumps({k: v for k, v in ident.items() if not k.startswith("_")})
