#!/usr/bin/env bash
# phantom-browser background launcher (works in Termux/proot, Linux, anywhere)
cd "$(dirname "$0")"
if curl -s -m 2 localhost:8123/health >/dev/null 2>&1; then
  echo "phantom already up: $(curl -s -m 2 localhost:8123/health | grep -o '"version": "[^"]*"')"
  exit 0
fi
nohup python3 -m phantom.server > server.log 2>&1 &
PID=$!
echo "phantom starting (pid $PID) — waiting for readiness…"
for i in $(seq 1 60); do
  if curl -s -m 2 localhost:8123/health >/dev/null 2>&1; then
    echo "phantom READY → http://localhost:8123 · MCP: POST /mcp · stdio: python3 -m phantom.mcp_server"
    echo "  $(curl -s -m 2 localhost:8123/health | head -c 200)"
    exit 0
  fi
  sleep 1
done
echo "WARNING: not ready after 60s — check server.log"
tail -5 server.log
exit 1
