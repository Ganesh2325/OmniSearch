# OmniSearch

A unified search workspace: pick a search provider in the composer, run a query, and see that provider's real results inside one app. Compare providers on the same query and see which one fits.

## What works

| Engine | State |
|---|---|
| Google, Bing, Yahoo, DuckDuckGo, Brave | Through [SerpApi's MCP server](https://github.com/serpapi/serpapi-mcp). Need your SerpApi key (one for all five). |
| Exa, Tavily, Parallel, Firecrawl, You.com | Through their own MCP servers. Free, rate limited, without a key. Your own keys are optional. |
| xAI, OpenAI | Not built yet |

None has been run against the live servers from the build sandbox.

- **Only working setups are listed:** engines that are not built or have no key are left out of the website.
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

## Put it online

The repository includes a `Dockerfile` and a Render blueprint. Your keys are typed into Render's dashboard, never into git.

1. Sign in at [render.com](https://render.com) with GitHub.
2. **New → Blueprint**, then pick this repository.
3. Fill in the values it asks for: `OMNISEARCH_ACCESS_PASSWORD` (12 characters or more), `OMNISEARCH_KEY_SERPAPI`, and optionally the Firecrawl and You.com keys.
4. Deploy. Open the `https://….onrender.com` address it gives you. The browser asks for a user name (anything) and your password.

Anyone you give the password to can search. Searches that use your keys are capped at 25 a day (`OMNISEARCH_KEYED_DAILY_LIMIT`), all searches at 300 (`OMNISEARCH_DAILY_LIMIT`). The counts reset when the server restarts. Free Render services sleep after 15 minutes without visitors and take about a minute to wake. On another host, set `OMNISEARCH_PUBLIC_HOST` to your domain and serve it over HTTPS only.

This is suited to a small group. It has a shared password, not user accounts, and everyone sees the same analytics.

## Your API keys (developer, one time)

Keys live on the server. People using the website never see or enter them.

The quickest way is to paste all the lines at once, then test them:

```bash
cd backend
PYTHONPATH=src python3 -m omnisearch.cli import-keys    # paste, then Enter on an empty line
PYTHONPATH=src python3 -m omnisearch.cli check          # one search per engine
```

Or create the file `backend/.env` (git ignores it) yourself:

```
OMNISEARCH_KEY_SERPAPI=your-serpapi-key
OMNISEARCH_KEY_FIRECRAWL=your-firecrawl-key
OMNISEARCH_KEY_YOU=your-you-key
```

On Windows, run `notepad .env` in the `backend` folder, paste the lines, save, and restart the app. On a hosting service, set the same names as environment variables instead.

`SERPAPI` covers Google, Bing, Yahoo, DuckDuckGo and Brave. The other two are optional. This repository is **public**: never put a real key in a tracked file, an issue or a chat. If a key has been shared, create a new one and revoke the old.

The console listens only on your own computer. Letting other people use it needs hosting and access controls that are not built yet.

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
tests/e2e/run_ui_check.sh               # 59 browser checks against a loopback MCP server (needs Chromium + agent-browser)
```

## Documents
- `docs/provider-research.md`: what is known about each provider's API, status, pricing, and what is still unverified.
- `.kiro/specs/unified-search-workspace/`: requirements, design, tasks.
- `.kiro/steering/`: product, tech, architecture and quality rules.
