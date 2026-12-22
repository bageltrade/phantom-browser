# ◉ phantom-browser on Termux (Android) — step by step

phantom-browser runs headless Chrome on your phone/tablet inside a proot
Ubuntu (Playwright/patchright Chromium builds are standard-glibc Linux
binaries, so proot is the reliable route on Android's Bionic libc).
Both MCP transports auto-start with the service:

- **HTTP MCP** — served by the main server itself: `POST http://<phone>:8123/mcp`
- **stdio MCP** — `python3 -m phantom.mcp_server`, spawned by your MCP client
  (config below) using the same engine, config, and containers.

## 0. Requirements

- Android 8+ with ~2 GB free RAM (2 containers comfortable) and ~1.5 GB storage
- [Termux from F-Droid](https://f-droid.org/en/packages/com.termux/) —
  **not** the Play Store build (outdated/broken)

## 1. Termux base

```bash
pkg update -y && pkg upgrade -y
pkg install -y proot-distro curl git
termux-setup-storage        # only if you want files visible from Android
```

## 2. Ubuntu inside proot

```bash
proot-distro install ubuntu
proot-distro login ubuntu
```

You are now root inside Ubuntu on your phone (prompt changes).

## 3. System + Python deps (inside Ubuntu)

```bash
apt update -y
apt install -y python3 python3-pip python3-venv git curl wget ca-certificates \
  libnss3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
  libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 \
  fonts-liberation fonts-noto-color-emoji
# Ubuntu 24.04+ (noble/resolute/…): libasound2 is virtual — use the t64 name
apt install -y libasound2t64 || apt install -y libasound2
```

If any lib name ever drifts again on a newer Ubuntu, don't chase it — step 5's
`--with-deps` installs Chrome's full dependency set automatically. This list is
only for minimal/offline setups.

## 4. Get phantom-browser

```bash
cd /root
git clone https://github.com/bageltrade/phantom-browser.git
cd phantom-browser
pip3 install -r requirements.txt
```

## 5. Chromium for patchright (arm64 build)

`--with-deps` apt-installs Chrome's whole dependency set by itself — if you
run this, step 3's lib list is optional:

```bash
python3 -m patchright install --with-deps chromium
```

## 6. Configure (optional)

```bash
cp config.example.json config.json
nano config.json
```

- `"port": 8123` — keep; binds `0.0.0.0` so LAN devices can reach it
- `"api_key": "..."` — set one if other devices share your WiFi
- `"max_containers": 2` — good default on phones
- `"auto_captcha": {"enabled": true, "rounds": 2, "on_act": true, "auto_submit": true}` —
  zero-touch captcha solving (on by default; captchas auto-solve on every navigation)
- `"captcha_solver": {"provider": "2captcha|capsolver", "api_key": "..."}` —
  optional: makes image/text captchas fully automatic too

## 7. Start — the ONE-WORD launcher (critical, read this)

**Do NOT** run `proot-distro login ubuntu -- bash -c "... ./start.sh"` as a
one-shot command: when that command exits, the proot session dies and takes
the server with it — `READY` prints, then everything evaporates. That is the
#1 Termux gotcha.

Instead create a Termux-side launcher that keeps the proot session itself in
the background. In **Termux** (`~` prompt):

```bash
mkdir -p $PREFIX/bin
cat > $PREFIX/bin/phantom <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
if curl -s -m 2 localhost:8123/health >/dev/null 2>&1; then
  echo "phantom already up: $(curl -s -m 2 localhost:8123/health | head -c 160)"
  exit 0
fi
nohup proot-distro login ubuntu -- bash -c 'cd /root/phantom-browser && exec python3 -m phantom.server' > "$PREFIX/phantom.log" 2>&1 &
echo "phantom starting in background — waiting for readiness…"
for i in $(seq 1 90); do
  if curl -s -m 2 localhost:8123/health >/dev/null 2>&1; then
    echo "phantom READY → localhost:8123 · MCP: POST /mcp"
    curl -s -m 2 localhost:8123/health | head -c 160; echo
    exit 0
  fi
  sleep 1
done
echo "not ready after 90s — last log lines:"; tail -8 "$PREFIX/phantom.log"
EOF
chmod +x $PREFIX/bin/phantom
```

Now the lifecycle is one word, from Termux:

```bash
phantom                    # start (or report already-up) + wait for READY
curl -s localhost:8123/health
curl -s localhost:8123/mcp | head -c 400    # HTTP MCP info + 30-tool list
pkill -f phantom.server    # stop
```

Inside-Ubuntu maintenance shell: `proot-distro login ubuntu` (`exit` to leave).

**Phone's WiFi IP** (no `ip` command needed — Android blocks netlink to
Termux; this socket trick works):

```bash
proot-distro login ubuntu -- python3 -c "import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0])"
```

## 8. MCP client config

**stdio transport** (client runs on the phone, e.g. Termux CLI agents):

```json
{
  "mcpServers": {
    "phantom": {
      "command": "proot-distro",
      "args": ["login", "ubuntu", "--", "bash", "-lc",
               "cd /root/phantom-browser && python3 -m phantom.mcp_server"]
    }
  }
}
```

**HTTP transport** (client on your laptop, phone on the same WiFi — find the
phone IP in Termux with `ip addr show wlan0`):

```json
{
  "mcpServers": {
    "phantom": {
      "url": "http://192.168.1.42:8123/mcp"
    }
  }
}
```

(For clients that only speak stdio remotely: `npx mcp-remote http://<phone-ip>:8123/mcp`.)

Quick sanity check of HTTP MCP from any terminal:

```bash
curl -s -X POST http://localhost:8123/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | head -c 300
```

## 9. Auto-start on boot (Termux:Boot)

1. Install **Termux:Boot** from F-Droid, open it once.
2. Create the boot script:

```bash
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/phantom.sh <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
sleep 20
phantom
EOF
chmod +x ~/.termux/boot/phantom.sh
```

3. Reboot — the API + HTTP MCP come up automatically; stdio launches on
   demand whenever your MCP client spawns it.

## 10. Verify everything

```bash
proot-distro login ubuntu -- bash -c \
  "cd /root/phantom-browser && python3 tests/test_api.py"
```

Expect `47 passed / 0 failed` (first run creates containers; give it ~2 min).

## Troubleshooting

| symptom | fix |
|---|---|
| `Exec format error` from chromium | you're outside proot — run everything inside `proot-distro login ubuntu` |
| chromium won't launch, missing .so | `python3 -m patchright install --with-deps chromium` again inside Ubuntu |
| `/container/new` hangs | phone RAM tight — close apps, set `max_containers: 1` |
| can't reach from laptop | same WiFi? `ip addr show wlan0` for the IP; check `api_key` |
| boot script didn't run | open Termux:Boot app once after install; check `~/.termux/boot` perms |
| after `git pull`: battery fails `health.version` | server still runs the old code (see `uptime_s` in `/health`) — restart: `pkill -f phantom.server` then `phantom` |
| `READY` prints but nothing connects afterwards | you ran the one-shot `proot-distro login ... ./start.sh` — the proot session died when the command exited. Use the `phantom` launcher from step 7 (background proot session) |
| `ip addr` says Permission denied | Android blocks netlink to Termux — use the socket-trick one-liner in step 7 |
| proxies / VPN | free public proxies die within minutes; for stable exits use a paid residential proxy via `POST /container/new {"proxy": "http://user:pass@host:port"}` — exit IP is verified per container and identity auto-realigns |

Power tip: `termux-wake-lock` (in the boot script) stops Android from killing
the server when the screen sleeps.
