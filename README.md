# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## What works

| Engine | State |
|---|---|
| Google, Bing, Yahoo, DuckDuckGo, Brave | Through [SerpApi's MCP server](https://github.com/serpapi/serpapi-mcp). Need your SerpApi key (one for all five). |
| Exa, Tavily, Parallel, Firecrawl, You.com | Through their own MCP servers. Free, rate limited, without a key. Your own keys are optional. |
| xAI, OpenAI | **Coming soon** |

None has been run against the live servers from the build sandbox.

- **One engine** or **Compare engines:** the same query goes to every ticked engine at once, each panel filling as it answers.
- **Layout:** equal-sized panels that wrap onto new rows, each scrolling on its own, so any number of engines fits.
- **Parallel chats:** start a new search while others are still running.
- **Recent results:** words like "latest" or "news" limit results to recent ones. Results without a date are never called recent.
- **Scorecard:** time, cost, result count, dates, sources only that engine found and your relevance ratings.
- **No technical details on screen:** connection, key and protocol messages appear only in the terminal running the server.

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

## Connect Google, Bing, Yahoo, DuckDuckGo and Brave

Open the app, click **Connect Google, Bing, Yahoo, DuckDuckGo and Brave**, paste your SerpApi connection link and press **Connect**. The app checks it with one search, saves the key to `.env` on your computer and connects all five without a restart. The box then disappears.

## Your API keys

This repository is **public**. Never paste a key into a file that git tracks, an issue or a chat. Save keys with:

```bash
cd backend                       # PowerShell: $env:PYTHONPATH="src" then use python
PYTHONPATH=src python3 -m omnisearch.cli set-key serpapi      # Google, Bing, Yahoo, DuckDuckGo, Brave
PYTHONPATH=src python3 -m omnisearch.cli set-key firecrawl
PYTHONPATH=src python3 -m omnisearch.cli set-key you
```

If no SerpApi key is found when the console starts, it asks you to paste it (the key or the whole link). It also reads `SERPAPI_API_KEY`, a `.env.txt` saved by Notepad, and moves a key typed into `mcp_servers.json` or `.env.example` into `.env` so it is not committed.

Input is hidden. Keys go to `.env` in the repository root, which git ignores, and are read by the server only. The browser never receives them. A test fails if a key-shaped string is committed. If a key has been shared anywhere, revoke it and create a new one.

## SerpApi usage

SerpApi's free plan is 250 searches a month. Each of the five engines uses one search per query, so a comparison with all five ticked uses 5, and *Find more results* uses 4. Untick engines you do not need. SerpApi is a third party that collects results from the engines' public pages; check that its terms suit your use.

## Engine status

On start the console connects to each usable engine and lists its tools (no query is sent), so working engines show **Available** without any clicks. An engine that answered your last search stays verified across restarts. A failed check or search changes the badge.

## If an engine fails

```bash
python3 -m omnisearch.cli mcp tools tavily      # what the server really offers
```

The screen shows only a plain message. The full reason, with any key removed, is printed in the terminal running the console; send that with the output above.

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
tests/e2e/run_ui_check.sh               # 68 browser checks against a loopback MCP server (needs Chromium + agent-browser)
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
