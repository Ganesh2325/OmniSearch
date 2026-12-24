# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## Current state

| Area | State |
|---|---|
| Exa, Parallel, Firecrawl search through their **hosted MCP servers** | Built. Keyless tier works without an API key. Tested against a fake MCP server over real HTTP, **not yet against the live servers**. |
| Brave, Tavily through their REST APIs | Built. Need keys. Tested against fixtures only. |
| Google, DuckDuckGo through **JoJ API** MCP servers (third party) | Pinned. Need a JoJ API key. Not yet run against the live servers. |
| Yahoo | Pinned to the URL supplied, but seoapi.com describes it as a Yahoo **crawler IP checker**, not web search. Expected to return no results. |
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

## Google, DuckDuckGo and Yahoo

```bash
export OMNISEARCH_KEY_JOJAPI=jk_...      # from your jojapi.com account; covers Google and DuckDuckGo
cd backend && PYTHONPATH=src python3 -m omnisearch.web
```

- Queries for these engines go to **mcp.jojapi.com** or **yahooslurp.seoapi.com**, third parties that are not Google, DuckDuckGo or Yahoo. The composer says so before you search. Check their terms and pricing before use.
- A provider turns **Available** only after a real search succeeds (these servers list tools without checking the key). Failed calls are not retried, to avoid double billing.
- If the tool cannot be identified, the error lists what the server offers. Pick one with `python3 -m omnisearch.cli mcp set-tool google TOOL`, then restart. `mcp tools google` shows each tool's parameters.
- **Yahoo:** only a tool with "search" in its name is ever called, so your query is not sent to an IP checker. You need a real Yahoo web-search MCP server to get results.

To pin a different server, use `mcp search`, `mcp pin` and `mcp verify` (official MCP registry).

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
tests/e2e/run_ui_check.sh               # 49 browser checks against a loopback MCP server (needs Chromium + agent-browser)
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
