#!/usr/bin/env bash
# Browser check of the real console. Starts a loopback MCP server (test infrastructure), points the console at it
# through a temporary config, drives the page with agent-browser, prints PASS/FAIL per check, saves screenshots.
# Needs: agent-browser and a Chromium (set AGENT_BROWSER_EXECUTABLE_PATH if it cannot find one).
set -u
cd "$(dirname "$0")/../.."
PORT="${PORT:-8765}"; MCP_PORT="${MCP_PORT:-8771}"
SHOTS="${SHOTS:-$PWD/tests/e2e/screenshots}"
WORK="$(mktemp -d)"
export AGENT_BROWSER_SOCKET_DIR="${AGENT_BROWSER_SOCKET_DIR:-/tmp/ab}"
mkdir -p "$AGENT_BROWSER_SOCKET_DIR" "$SHOTS"
export PYTHONPATH=src:.
export OMNISEARCH_ENV_FILE=/dev/null  # real keys in .env must never be sent to the test servers

cat > "$WORK/mcp.json" <<EOF
{"servers": {
  "exa": {"url": "http://127.0.0.1:$MCP_PORT/exa", "keyless": true, "search_tools": ["web_search_exa"]},
  "parallel": {"url": "http://127.0.0.1:$MCP_PORT/parallel", "keyless": true, "search_tools": ["web_search"]},
  "firecrawl": {"url": "http://127.0.0.1:$MCP_PORT/firecrawl", "keyless": true, "search_tools": ["firecrawl_search"]},
  "tavily": {"url": "http://127.0.0.1:$MCP_PORT/tavily", "keyless": true, "search_tools": ["tavily_search"]},
  "you": {"url": "http://127.0.0.1:$MCP_PORT/you", "keyless": true, "search_tools": ["you-search"]},
  "google": {"url": "http://127.0.0.1:$MCP_PORT/serp", "key_env": "OMNISEARCH_KEY_SERPAPI", "search_tools": ["search"], "third_party": true, "metered": true, "serp": {"engines": ["google"], "query_param": "q"}},
  "bing": {"url": "http://127.0.0.1:$MCP_PORT/serp", "key_env": "OMNISEARCH_KEY_SERPAPI", "search_tools": ["search"], "third_party": true, "metered": true, "serp": {"engines": ["bing"], "query_param": "q"}},
  "yahoo": {"url": "http://127.0.0.1:$MCP_PORT/serp", "key_env": "OMNISEARCH_KEY_SERPAPI", "search_tools": ["search"], "third_party": true, "metered": true, "serp": {"engines": ["yahoo"], "query_param": "p"}},
  "duckduckgo": {"url": "http://127.0.0.1:$MCP_PORT/serp", "key_env": "OMNISEARCH_KEY_SERPAPI", "search_tools": ["search"], "third_party": true, "metered": true, "serp": {"engines": ["duckduckgo"], "query_param": "q"}},
  "brave": {"url": "http://127.0.0.1:$MCP_PORT/serp", "key_env": "OMNISEARCH_KEY_SERPAPI", "search_tools": ["search"], "third_party": true, "metered": true, "serp": {"engines": ["brave"], "query_param": "q"}}
}}
EOF

python3 -m tests.e2e.fake_mcp_http "$MCP_PORT" > "$WORK/mcp.log" 2>&1 &
MCP_PID=$!
env -u OMNISEARCH_KEY_SERPAPI -u SERPAPI_API_KEY -u SERPAPI_KEY -u OMNISEARCH_KEY_BRAVE -u OMNISEARCH_KEY_JOJAPI -u OMNISEARCH_KEY_TAVILY -u OMNISEARCH_KEY_EXA -u OMNISEARCH_KEY_PARALLEL -u OMNISEARCH_KEY_FIRECRAWL \
  OMNISEARCH_MCP_CONFIG="$WORK/mcp.json" OMNISEARCH_ALLOW_LOOPBACK_MCP=1 OMNISEARCH_DB="$WORK/telemetry.sqlite3" \
  python3 -m omnisearch.web --port "$PORT" > "$WORK/console.log" 2>&1 &
SRV=$!
trap 'kill $SRV $MCP_PID 2>/dev/null; rm -rf "$WORK"' EXIT
sleep 2

AB="agent-browser --session omni-ui"
$AB open "http://localhost:$PORT" > /dev/null 2>&1 || { echo "could not open browser"; cat "$WORK/console.log"; exit 2; }
$AB set viewport 1280 900 > /dev/null 2>&1
$AB eval "document.querySelector('#provider-button').click(); 1" > /dev/null 2>&1
$AB screenshot "$SHOTS/1-selector-open.png" > /dev/null 2>&1
$AB eval "document.querySelector('#provider-button').click(); 1" > /dev/null 2>&1
$AB eval "$(cat tests/e2e/inpage_check.js)" > "$WORK/result.txt" 2>&1
$AB set viewport 390 800 > /dev/null 2>&1
$AB screenshot "$SHOTS/3-mobile.png" > /dev/null 2>&1

python3 - "$WORK/result.txt" <<'EOF'
import json, sys
raw = open(sys.argv[1]).read().strip()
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
