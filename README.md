# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## Current state

| Area | State |
|---|---|
| Exa, Parallel, Firecrawl search through their **hosted MCP servers** | Built. Keyless tier works without an API key. Tested against a fake MCP server over real HTTP, **not yet against the live servers**. |
| Brave, Tavily through their REST APIs | Built. Need keys. Tested against fixtures only. |
| Google, DuckDuckGo, Yahoo through MCP | Slots exist but **no server is pinned**. See "Engines without an MCP server" below. |
| Bing, xAI, OpenAI | Not available. Statuses explain why. |
| MCP client, registry lookup, pinning, parsing | Built and tested |
| Concurrent compare, retries, circuit breaker, quotas | Built and tested |
| Analytics (latency, success rate, results, spend) | Built, computed from searches you actually ran. No sample data. |
| Relevance/accuracy benchmarks | Metrics code exists. **No human-reviewed datasets exist, so no scores are shown.** |
| FastAPI, PostgreSQL, Next.js UI, auth, key vault, extraction | Not built. See `.kiro/specs/unified-search-workspace/tasks.md`. |

The sandbox this was built in had no internet, so nothing here has talked to a live provider.

## Run the console

```bash
cd backend
PYTHONPATH=src python3 -m omnisearch.web        # then open http://localhost:8000
```

Python 3.11+, no packages to install. Exa, Parallel and Firecrawl work without keys at their free limits. Use **Providers → Test connection**, or just search. A provider shows **Available** only after a real call has succeeded.

Optional keys (never commit them): `export OMNISEARCH_KEY_BRAVE=...`, `OMNISEARCH_KEY_TAVILY`, and `OMNISEARCH_KEY_EXA` / `_PARALLEL` / `_FIRECRAWL` to lift the MCP rate limits.

The console binds to 127.0.0.1, checks Host and Origin, accepts JSON POSTs only, renders provider text as plain text, and never sends keys to the browser. Searches are recorded in `~/.omnisearch/telemetry.sqlite3` (provider, status, latency, result count, cost; **no query text**). Use **Analytics → Clear data** to delete it.

## Engines without an MCP server

Google, DuckDuckGo and Yahoo show *why* they are unavailable. To enable one you pick a server yourself, because the choice carries terms-of-service risk:

```bash
cd backend && export PYTHONPATH=src
python3 -m omnisearch.cli mcp search duckduckgo          # query the official MCP registry
python3 -m omnisearch.cli mcp pin duckduckgo --registry-name NAME --url URL --search-tool TOOL   # review, then add --yes
python3 -m omnisearch.cli mcp tools duckduckgo           # confirm the real tool names and parameters
python3 -m omnisearch.cli mcp verify                     # check every pin against the registry
```

`pin` refuses a URL that the registry does not list for that server, and writes nothing without `--yes`. Only hosted (HTTPS) servers are supported. Many DuckDuckGo servers scrape its HTML pages, which DuckDuckGo does not license, and Google's Custom Search API closes on 2027-01-01. Prefer a server that reaches these engines through a licensed provider.

## Command line

```bash
python3 -m omnisearch.cli providers
python3 -m omnisearch.cli search --provider exa "multi-agent frameworks"
python3 -m omnisearch.cli compare --providers exa,parallel "multi-agent frameworks"
python3 -m omnisearch.cli recommend "Find recent research papers about multi-agent AI frameworks"
```

## Verify

```bash
cd backend
python3 -m pytest tests -q              # no network
ruff check src tests
python3 -m mypy src --ignore-missing-imports
tests/e2e/run_ui_check.sh               # 40 browser checks against a loopback MCP server (needs Chromium + agent-browser)
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
