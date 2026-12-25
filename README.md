# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## What works

| Engine | State |
|---|---|
| Exa, Tavily, Parallel, Firecrawl, You.com | Searched through their hosted MCP servers. **No API key needed** (free, rate limited). Your own keys are optional. Not yet verified against the live servers from the build sandbox. |
| Google, DuckDuckGo, Yahoo, Brave, Bing, xAI, OpenAI | Shown as **Coming soon** |

- **One engine** or **Compare engines**: the same query goes to every ticked engine at once, each column filling as it answers.
- **Parallel chats:** start a new search while others are still running.
- **Recent results:** words like "latest" or "news" apply a past-month filter (choose it under *Time*). Results without a date are never called recent.
- **More data:** *More results* (or *Find more results*) also runs up to 3 related queries. Results are paged 10 at a time.
- **Scorecard:** time, cost, result count, recent and newest dates, sources only that engine found, and your relevance ratings. No single "winner" is declared.

## Run it

Needs Python 3.11+. No packages to install.

```bash
git pull
cd backend
PYTHONPATH=src python3 -m omnisearch.web        # http://localhost:8000
```

Windows PowerShell:

```powershell
git pull
cd backend
$env:PYTHONPATH="src"
python -m omnisearch.web
```

## Your API keys (optional)

This repository is **public**. Never paste a key into a file that git tracks, an issue or a chat. Save keys with:

```bash
cd backend                       # PowerShell: $env:PYTHONPATH="src" then use python
PYTHONPATH=src python3 -m omnisearch.cli set-key firecrawl
PYTHONPATH=src python3 -m omnisearch.cli set-key you
```

Input is hidden. Keys go to `.env` in the repository root, which git ignores, and are read by the server only. The browser never receives them. A test fails if a key-shaped string is committed. If a key has been shared anywhere, revoke it and create a new one.

## Engine status

On start the console connects to each usable engine and lists its tools (no query is sent), so working engines show **Available** without any clicks. An engine that answered your last search stays verified across restarts. A failed check or search changes the badge.

## If an engine fails

```bash
python3 -m omnisearch.cli mcp tools tavily      # what the server really offers
```

Send that output with the error message, or the "raw output" shown under the failed result.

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
tests/e2e/run_ui_check.sh               # 41 browser checks against a loopback MCP server (needs Chromium + agent-browser)
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
