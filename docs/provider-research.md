# Provider research and verification state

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
