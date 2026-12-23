#!/usr/bin/env bash
# Starts the console in DEMO mode, drives it with agent-browser, prints PASS/FAIL per check, saves screenshots.
# Needs: agent-browser and a Chromium. Set AGENT_BROWSER_EXECUTABLE_PATH if agent-browser cannot find one.
set -u
cd "$(dirname "$0")/../.."
PORT="${PORT:-8765}"
SHOTS="${SHOTS:-$PWD/tests/e2e/screenshots}"
export AGENT_BROWSER_SOCKET_DIR="${AGENT_BROWSER_SOCKET_DIR:-/tmp/ab}"
mkdir -p "$AGENT_BROWSER_SOCKET_DIR" "$SHOTS"

PYTHONPATH=src python3 -m omnisearch.web --demo --port "$PORT" > /tmp/omnisearch-console.log 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT
sleep 2

AB="agent-browser --session omni-ui"
$AB open "http://localhost:$PORT" > /dev/null 2>&1 || { echo "could not open browser"; exit 2; }
$AB set viewport 1100 900 > /dev/null 2>&1
$AB eval "document.querySelector('#provider-button').click(); 1" > /dev/null 2>&1
$AB screenshot "$SHOTS/1-selector-open.png" > /dev/null 2>&1
$AB eval "document.querySelector('#provider-button').click(); 1" > /dev/null 2>&1
$AB eval "$(cat tests/e2e/inpage_check.js)" > /tmp/omnisearch-ui-result.txt 2>&1
$AB screenshot --full "$SHOTS/2-compare-results.png" > /dev/null 2>&1
$AB set viewport 390 800 > /dev/null 2>&1
$AB screenshot "$SHOTS/3-mobile.png" > /dev/null 2>&1

python3 - <<'EOF'
import json, sys
raw = open("/tmp/omnisearch-ui-result.txt").read().strip()
try:
    data = json.loads(raw)
    if isinstance(data, str):
        data = json.loads(data)
except Exception:
    print("Could not parse browser output:\n", raw[:2000]); sys.exit(2)
for c in data["checks"]:
    print(("PASS  " if c["pass"] else "FAIL  ") + c["name"] + ("" if c["pass"] else f"   [{c.get('extra')}]"))
print("\n" + data["summary"], "| page errors:", data["errors"])
sys.exit(1 if data["failed"] or data["errors"] else 0)
EOF
