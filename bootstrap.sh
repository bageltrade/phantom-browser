#!/usr/bin/env bash
# Reproducible setup (sandbox pip/browser installs don't persist across sessions)
set -e
cd "$(dirname "$0")"
pip install -q -r requirements.txt
python3 -m patchright install chromium 2>/dev/null || python3 -m playwright install chromium
echo "bootstrap done — run: python3 -m phantom.server"
