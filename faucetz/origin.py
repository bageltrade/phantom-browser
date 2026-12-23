"""Origin-direct HTTP client — talks to the real server, Cloudflare never sees us."""
import re
import socket
import ssl
from urllib.parse import urlencode

from .config import ORIGIN_IP, HOST

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")


class OriginClient:
    def __init__(self, ip=None, host=None, proxy=None):
        self.ip = ip or ORIGIN_IP
        self.host = host or HOST
        self.proxy = proxy          # "http://host:port" — CONNECT tunnel for IP-consistent claims
        self.cookies = {}
        self.last_headers = []

    # --- internals -------------------------------------------------------
    def _cookie_header(self):
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def _absorb(self, headers):
        for h in headers:
            if h.lower().startswith("set-cookie:"):
                kv = h.split(":", 1)[1].strip().split(";", 1)[0]
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    self.cookies[k.strip()] = v.strip()

    def request(self, method, path, data=None, timeout=25, referer="/", extra_headers=None):
        payload = urlencode(data).encode() if data else None
        ctx = ssl.create_default_context()
        if self.proxy and self.proxy.startswith("socks5"):
            # tailscale userspace exit node (or any socks5): handshake, then
            # CONNECT by hostname (remote-resolved at the exit = their DNS)
            phost, pport = self.proxy.split("://", 1)[-1].rsplit(":", 1)
            raw = socket.create_connection((phost, int(pport)), timeout=timeout)
            raw.sendall(b"\x05\x01\x00")
            if raw.recv(2)[1] != 0:
                raise RuntimeError("socks5 auth refused")
            host = self.host.encode()
            raw.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + int(443).to_bytes(2, "big"))
            resp = raw.recv(10)
            if len(resp) < 2 or resp[1] != 0:
                raise RuntimeError(f"socks5 CONNECT failed: {resp!r}")
        elif self.proxy:
            phost, pport = self.proxy.split("://", 1)[-1].split(":")
            raw = socket.create_connection((phost, int(pport)), timeout=timeout)
            raw.sendall(f"CONNECT {self.ip}:443 HTTP/1.1\r\nHost: {self.ip}:443\r\n\r\n".encode())
            buf = b""
            while not buf.endswith(b"\r\n\r\n"):
                chunk = raw.recv(4096)
                if not chunk:
                    break
                buf += chunk
            if b" 200" not in buf.split(b"\r\n")[0]:
                raise RuntimeError(f"proxy CONNECT failed: {buf[:120]!r}")
        else:
            raw = socket.create_connection((self.ip, 443), timeout=timeout)
        s = ctx.wrap_socket(raw, server_hostname=self.host)
        hdrs = {
            "Host": self.host,
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "close",
        }
        if self.cookies:
            hdrs["Cookie"] = self._cookie_header()
        if payload is not None:
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
            hdrs["Content-Length"] = str(len(payload))
            hdrs["Origin"] = f"https://{self.host}"
        if referer:
            hdrs["Referer"] = f"https://{self.host}{referer}"
        if extra_headers:
            hdrs.update(extra_headers)
        req = (f"{method} {path} HTTP/1.1\r\n"
               + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n")
        s.sendall(req.encode() + (payload or b""))
        buf = b""
        while True:
            chunk = s.recv(32768)
            if not chunk:
                break
            buf += chunk
            if len(buf) > 3_000_000:
                break
        s.close()
        head, _, raw_body = buf.partition(b"\r\n\r\n")
        lines = head.decode(errors="replace").split("\r\n")
        status = int(lines[0].split()[1])
        self.last_headers = lines[1:]
        self._absorb(lines[1:])
        body = raw_body
        if any(l.lower().startswith("transfer-encoding:") and "chunked" in l.lower()
               for l in lines[1:]):
            body = b""
            rest = raw_body
            while True:
                nl = rest.find(b"\r\n")
                if nl < 0:
                    break
                try:
                    size = int(rest[:nl].split(b";")[0].strip(), 16)
                except ValueError:
                    break
                rest = rest[nl + 2:]
                if size == 0:
                    break
                body += rest[:size]
                rest = rest[size + 2:]
        loc = next((l.split(":", 1)[1].strip() for l in lines[1:]
                    if l.lower().startswith("location:")), None)
        return status, body, loc

    # --- site helpers ----------------------------------------------------
    def html(self, method="GET", path="/", data=None, referer=None):
        st, body, loc = self.request(method, path, data=data, referer=referer)
        return st, (body.decode(errors="replace") if isinstance(body, bytes) else str(body)), loc

    def csrf_from(self, html):
        m = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
        if not m:
            m = re.search(r'name="csrfToken" value="([0-9a-f]+)"', html)
        return m.group(1) if m else None

    def balance(self):
        st, html, _ = self.html(path="/account", referer="/faucet")
        t = _strip(html)
        m = re.search(r"([\d,]+)\s+Tokens", t)
        user = re.search(r"Welcome back,\s*(\w+)", t)
        return {"status": st, "tokens": m.group(1) if m else None,
                "username": user.group(1) if user else None, "authed": "Log out" in html}

    def faucet_state(self):
        st, html, _ = self.html(path="/faucet", referer="/account")
        state = re.search(r'data-js-faucet-claim[^>]*data-state="(\w+)"', html)
        wait = re.search(r'data-ready-at="(\d+)" data-now="(\d+)" data-timer="(\d+)"', html)
        cfg = re.search(r'data-js-faucet-config[^>]*>(.*?)</script>', html, re.S)
        return {"status": st, "html": html,
                "state": state.group(1) if state else None,
                "ready_at": int(wait.group(1)) if wait else None,
                "now": int(wait.group(2)) if wait else None,
                "timer": int(wait.group(3)) if wait else None,
                "retry": '"retry":true' in (cfg.group(1) if cfg else "")}

    def login(self, username, password):
        st, html, _ = self.html(path="/login", referer="/")
        tok = self.csrf_from(html)
        if not tok:
            raise RuntimeError("no csrf on /login (page: %s)" % st)
        st2, body2, loc2 = self.request("POST", "/login", data={
            "csrf_token": tok, "username": username,
            "password": password, "remember": "1"}, referer="/login")
        ok = loc2 not in (None, "/login")
        return ok, loc2


def _strip(html):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))
