# Provider research and verification state

> **Update 2026-12-24:** Exa, Parallel and Firecrawl now run through their hosted MCP servers (see the MCP section at the end). The REST notes below for Exa and Parallel describe the old integration and are kept for reference only.

Research date: 2026-12-23. The build sandbox had no direct network access, and the vendors' documentation hosts returned HTTP 403 to fetches. Findings come from web-search snippets of the vendor documentation. Where a fact came only from a third-party page, it is marked.

**No adapter has been run against a live provider API.** Every adapter is tested against hand-written fixtures (`backend/tests/fixtures/`) that follow the documented response shapes. An integration is only "verified" after the manual smoke test at the end of this file passes with a real key.

| Provider | Integration | Verification state |
|---|---|---|
| Brave | `GET /res/v1/web/search`, header `X-Subscription-Token` | Endpoint, header, `q`/`count`/`offset`/`freshness`/`country`/`search_lang` and the `web.results[]` shape are from Brave documentation and the official `brave-search-skills` repo snippets. Per-page `count` max 20 and `offset` max 9 are from memory of the docs; confirm. |
| Exa | `POST /search`, header `x-api-key` | `type`, `numResults` (1-100), `contents.highlights`, no pagination, and `costDollars` are from exa.ai doc snippets. Category names (`news`, `research paper`) and the `includeDomains`/`startPublishedDate` field names need confirmation. |
| Tavily | `POST /search`, `Authorization: Bearer` | Body parameters come from the docs.tavily.com reference snippet (`max_results`, `topic`, `time_range`, `include_domains`, `include_answer`, `include_favicon`, `include_usage`, `country`). Bearer auth is from memory of the docs. Credits per call are from docs.tavily.com/documentation/api-credits. |
| Parallel | `POST /v1/search`, header `x-api-key` | **Least verified.** `search_queries` required, modes `turbo/fast/basic/advanced`, `advanced_settings.max_results`/`source_policy` and the response keys (`url`, `title`, `publish_date`, `excerpts`) come from docs.parallel.ai snippets. The `x-api-key` header and the `source_policy.include_domains` field names are not confirmed. |
| Google | none | Custom Search JSON API is **closed to new customers** and shuts down 2027-01-01 (developers.google.com/custom-search/v1/overview). Vertex AI Search covers up to 50 domains only. Full-web search requires contacting Google. Status: `integration_restricted`. |
| Bing | none | Bing Search APIs **retired 2025-08-11** (Microsoft Lifecycle announcement). Successor "Grounding with Bing Search" is an Azure AI Agents tool that returns generated answers, not raw listings. Status: `integration_restricted`. |
| Yahoo | none | No first-party public web-search API found. Only third-party SERP-scraping resellers exist, which would relay scraped pages. Status: `partner_integration_required`. |
| DuckDuckGo | none yet | Only the Instant Answer API is public (topic summaries, not organic listings). An Instant Answer adapter is not written, so searches are disabled. Status: `limited_capability`. |
| Firecrawl | not started | Docs not reachable. Planned for Phase 7. Status: `coming_soon`. |
| xAI | not started | Planned for Phase 8. Status: `coming_soon`. |
| OpenAI | not started | Planned for Phase 8. Status: `coming_soon`. |

## Pricing (list prices, USD)

Prices live in `backend/config/pricing.json`, not in code. Each record has a source URL, verification date and type.

| Provider / product | Price | Unit | Type | Source |
|---|---|---|---|---|
| Brave Search | 0.005 | request | official | brave.com blog (Search plan, $5 per 1,000) |
| Exa `lite` / `auto` / `deep` | 0.004 / 0.007 / 0.012 | request | official | exa.ai pricing snippets. Exa also returns `costDollars` per response, which takes precedence. |
| Tavily | 0.008 | credit | manually_configured | Pay-as-you-go price from third-party summaries. Basic search = 1 credit, advanced = 2 (docs.tavily.com). |
| Parallel `fast` / `basic` | 0.001 / 0.005 | request | official | docs.parallel.ai/getting-started/pricing snippet; includes 10 results per request. |

Not modelled: Brave Answers (token billing), Exa content fees beyond 10 results, Parallel extra results, subscription plans and free tiers. INR conversion is disabled until an operator configures a sourced exchange rate.

## Manual live smoke test (run per provider before calling it verified)

```bash
cd backend
export PYTHONPATH=src
export OMNISEARCH_KEY_BRAVE=...      # one provider at a time
python -m omnisearch.cli search --provider brave "multi-agent frameworks" --max-results 5
python -m omnisearch.cli search --provider brave --json "test" | head -60   # inspect raw fields
```

Check: results render with correct titles and URLs, `X-RateLimit-*` headers appear under `provider_data.rate_limit_headers`, and the cost line matches the provider dashboard. Record the date and result in this file.

## MCP servers (added 2026-12-24)

The sandbox could not reach `registry.modelcontextprotocol.io`, so **no pin has been checked against the registry or a live server**. `verified_on` is null in `backend/config/mcp_servers.json` until `python3 -m omnisearch.cli mcp verify` and a real search have passed.

| Engine | Server | Basis | Auth | Open questions |
|---|---|---|---|---|
| Exa | `https://mcp.exa.ai/mcp` | exa.ai docs snippets: hosted, keyless at a free rate limit | optional key; header name `x-api-key` assumed | tool name `web_search_exa`; output format unknown |
| Parallel | `https://mcp.parallel.ai/mcp` | docs.parallel.ai snippets: keyless at lower limits; key as Bearer | optional `Authorization: Bearer` | tool name `web_search`; a separate keyless host `search-mcp.parallel.ai/mcp` also exists |
| Firecrawl | `https://mcp.firecrawl.dev/v2/mcp` | docs.firecrawl.dev snippets: keyless shared limits, key or OAuth for more | optional Bearer; never put the key in the URL | tool name `firecrawl_search`; registry name `io.github.firecrawl/firecrawl-mcp-server` from a search snippet |
| Google | none pinned | No Google-published MCP server found. Servers found wrap the Custom Search API, which shuts down 2027-01-01 | n/a | Needs a registry server that reaches Google through a licensed route |
| DuckDuckGo | none pinned | Community servers exist (most read DuckDuckGo HTML, which is unlicensed scraping) and a hosted commercial one (HasData) | n/a | Choice and ToS risk belong to whoever pins one |
| Yahoo | none pinned | Only Yahoo Finance data servers found; no web-search server | n/a | none |

**Why tool names are discovered, not hardcoded:** the client calls `tools/list`, picks the first configured name the server really lists, and fills only the parameters that tool's `inputSchema` declares. A renamed tool or parameter produces a clear error naming what the server offers (`mcp tools <id>` prints it).

**Why output parsing is tolerant but strict about failure:** MCP tool output is free text. The parser reads structured JSON, JSON in text, `Title:/URL:` blocks and markdown links. If none match, the search fails with the raw output attached. It never shows an empty success. The formats above were written from common server behaviour and **must be checked against real output**:

```bash
cd backend && export PYTHONPATH=src
python3 -m omnisearch.cli mcp tools exa
python3 -m omnisearch.cli search --provider exa --json "multi-agent frameworks" | head -80
```

If a server's output is not parsed, send the raw output (it is in `provider_data.raw_output`) and the parser will be extended.

**Cost over MCP:** keyless calls are the provider's free tier and priced at $0. Calls made with your own key are billed by the provider on your account, and the MCP reply carries no per-call cost, so they show as *unpriced* rather than guessed.

## Google, DuckDuckGo, Yahoo pins (added 2026-12-24, URLs supplied by the project owner)

This section replaces the "none pinned" rows above. The pages themselves returned 403 from the build sandbox, so facts come from search snippets.

| Engine | URL | What is known | Not known |
|---|---|---|---|
| Google | `https://mcp.jojapi.com/googlesearch-api` | [docs.jojapi.com/consumers/mcp](https://docs.jojapi.com/consumers/mcp): stateless Streamable HTTP, `Authorization: Bearer jk_...`, tools are listed without a key and calls need one. Each API endpoint is one tool. | Tool names, parameters, output shape, price |
| DuckDuckGo | `https://mcp.jojapi.com/duckduckgo` | Same gateway | Same |
| Yahoo | `https://yahooslurp.seoapi.com/mcp` | [seoapi.com/yahooslurp](https://seoapi.com/yahooslurp/) describes an API that checks whether an IP belongs to Yahoo! Slurp, Yahoo's crawler. **Not web search.** | Whether the server lists any search tool |

The JoJ listings are marketplace APIs by third-party providers. How they obtain results, and whether Google or DuckDuckGo permit it, is not established. That risk is the operator's.

Check live: `mcp tools google`, `mcp tools duckduckgo`, `mcp tools yahoo`, then one search each.

## Update: keyless engines only (owner's choice: MCP connectors, no API keys)

| Engine | Server | Keyless basis |
|---|---|---|
| Tavily (moved from REST to MCP) | `https://mcp.tavily.com/mcp` with header `X-Tavily-Access-Mode: keyless` | [docs.tavily.com keyless](https://docs.tavily.com/documentation/keyless). Tool name `tavily_search` not yet seen live. |
| Exa | `https://mcp.exa.ai/mcp` | Free rate limit. Exa's EU region requires authentication. |
| Parallel | `https://mcp.parallel.ai/mcp` | Free at lower limits. |
| Firecrawl | `https://mcp.firecrawl.dev/v2/mcp` | Keyless shared limits. |

- Google and DuckDuckGo pins (JoJ API) need a paid key, so they show "Coming soon". Setting `OMNISEARCH_KEY_JOJAPI` still enables them.
- Yahoo is disabled: the owner saw the supplied server list only `validate_ip`.
- Date filters are passed to a server only when its tool declares one (`tbs`, `time_range`, `freshness`, `startPublishedDate`, ...). Every result is also checked locally against its reported date.

## Update: You.com added (2026-12-25)

- MCP: `https://api.you.com/mcp` with `Authorization: Bearer <key>`; free profile `https://api.you.com/mcp/free`, 100 queries/day ([You.com MCP docs](https://you.com/docs/agents/mcp-server)). Tool `you-search`. Parameter names and output shape have **not been seen on the live server**.
- Keyed price: $5 per 1,000 calls, from a [third-party summary](https://www.joinmassive.com/blog/youcom-search-api) citing You.com's docs. Marked `manually_configured`.
- Firecrawl: an owner key can be set locally; it is sent as a Bearer header. Keyed calls have no configured price, so they show as unpriced.
- Logo: the build sandbox could not reach you.com, so no You.com artwork is committed. `cli fetch-logo you` downloads it on the user's machine.

## Update: Google, Bing, Yahoo, DuckDuckGo, Brave through SerpApi (2026-12-26, owner's choice)

- MCP: `https://mcp.serpapi.com/mcp`, `Authorization: Bearer <key>`. One `search` tool with `params` and `mode` ([serpapi-mcp](https://github.com/serpapi/serpapi-mcp)). The key is never put in the URL.
- Query parameter: `q`, except Yahoo `p`. Date filter: Google `tbs`, DuckDuckGo `df`, Bing `filters`; Yahoo and Brave are filtered locally.
- Brave's engine name is **not confirmed**: the app tries `brave`, then `brave_search` if the first is rejected as unknown.
- Only `organic_results` (else `news_results`) are read.
- Free plan 250 searches/month; price book uses $25 per 1,000 (third-party summaries of serpapi.com/pricing).
- Legal note: Google sued SerpApi over scraping and [dropped the case](https://searchengineland.com/google-drops-lawsuit-against-serpapi-504645) on 2026-12-17, without prejudice.
- This replaces the JoJ API, seoapi.com and Brave REST setups. **Nothing has been run against the live server.**
