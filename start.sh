#!/usr/bin/env bash
# phantom-browser background launcher (works in Termux/proot, Linux, anywhere)
cd "$(dirname "$0")"
if curl -s -m 2 localhost:8123/health >/dev/null 2>&1; then
  echo "phantom already up: http://localhost:8123  (MCP: POST /mcp)"
  exit 0
fi
nohup python3 -m phantom.server > server.log 2>&1 &
echo "phantom starting (pid $!) → http://localhost:8123 · MCP: POST /mcp · logs: server.log"
