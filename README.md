# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## Current state

This repository contains the **backend core** only. The web UI, HTTP API and database are specified but not built.

| Area | State |
|---|---|
| Provider adapters: Brave, Exa, Tavily, Parallel | Built. Tested against hand-written fixtures. **Not yet run against live APIs.** |
| Google, Bing, Yahoo, DuckDuckGo, Firecrawl, xAI, OpenAI | Registered with real status. Google, Bing and Yahoo have no legitimate public integration. DuckDuckGo's public API is Instant Answer only. Firecrawl, xAI and OpenAI are not built. None can run a search. |
| Concurrent compare, retries, circuit breaker, quotas | Built and tested |
| Duplicate, unique and overlapping source analysis | Built and tested |
| Price book and cost attribution | Built and tested. Prices are data in `backend/config/pricing.json`. |
| Benchmark metrics and runner | Built and tested. No benchmark datasets are shipped, so no accuracy numbers exist yet. |
| Intent classification and provider recommendation | Built and tested |
| SSRF guard for extraction | Built and tested |
| FastAPI, PostgreSQL, Redis, Next.js UI, auth, key vault, extraction adapters, dashboards | Not built. See `.kiro/specs/unified-search-workspace/tasks.md`. |

The sandbox this was built in had no access to package registries or vendor documentation sites, so the frameworks above could not be installed or run. The core therefore depends only on the Python 3.11 standard library.

## Local web console (verify it in your browser)

A small standard-library web UI for checking the behaviour by hand. It is a dev console, not the production app.

```bash
cd backend
PYTHONPATH=src python -m omnisearch.web --demo      # then open http://localhost:8000
```

- `--demo` serves canned data, every result and the page banner is labelled DEMO, and no provider can show "Available". Add `simulate-error:exa` to a query to watch one provider fail while the others succeed.
- Without `--demo` it uses real providers. Set keys first (`export OMNISEARCH_KEY_BRAVE=...`), restart, and use **Test connection** on a provider card. Only a passing test shows "Available".
- It binds to 127.0.0.1 only, checks the Host and Origin headers, accepts JSON POSTs only, and renders provider text as plain text. Keys never reach the browser.
- Automated browser check (needs Chromium and `agent-browser`): `backend/tests/e2e/run_ui_check.sh` runs 40 checks against the demo server.

## Try it (command line)

```bash
cd backend
export PYTHONPATH=src
python -m omnisearch.cli providers
python -m omnisearch.cli recommend "Find recent research papers about multi-agent AI frameworks"
python -m omnisearch.cli estimate --provider brave --product brave_search --requests 10000

# With your own key (see ../.env.example):
export OMNISEARCH_KEY_BRAVE=...
python -m omnisearch.cli search --provider brave "multi-agent frameworks"
python -m omnisearch.cli compare --providers brave,exa "multi-agent frameworks"
```

## Verify

```bash
cd backend
python -m pytest tests -q          # 209 tests, no network
ruff check src tests
python -m mypy src --ignore-missing-imports
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
