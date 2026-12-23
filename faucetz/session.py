"""Session persistence + auto-relogin for the origin-direct pipeline."""
import base64
import json
import os
import re

from .config import SESSION_FILE, DATA_DIR
from .origin import OriginClient


def load():
    if os.path.exists(SESSION_FILE):
        try:
            return json.load(open(SESSION_FILE)).get("cookies", {})
        except Exception:
            return {}
    return {}


def save(client):
    os.makedirs(DATA_DIR, exist_ok=True)
    json.dump({"cookies": client.cookies}, open(SESSION_FILE, "w"), indent=1)


def credentials():
    """env FPZ_USERNAME/FPZ_PASSWORD or data/credentials.json (never committed)"""
    u, p = os.environ.get("FPZ_USERNAME"), os.environ.get("FPZ_PASSWORD")
    if u and p:
        return u, p
    cred = os.path.join(DATA_DIR, "credentials.json")
    if os.path.exists(cred):
        d = json.load(open(cred))
        return d.get("username"), d.get("password")
    return None, None


def ensure_auth(client=None):
    """returns (client, authed). Relogins when credentials are available."""
    c = client or OriginClient()
    c.cookies = load()
    b = c.balance()
    if b.get("authed"):
        return c, True
    u, p = credentials()
    if not (u and p):
        return c, False
    ok, loc = c.login(u, p)
    if ok:
        save(c)
        return c, True
    return c, False
