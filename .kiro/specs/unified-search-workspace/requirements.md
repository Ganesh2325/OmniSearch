# Requirements: Unified Search Workspace (OmniSearch)

Status legend used in the last column: **Done** = implemented and tested in `backend/` core. **Core** = provider-independent logic done, API/UI layer not built. **Open** = not started.

## Functional requirements

| ID | Requirement | Acceptance criteria | Status |
|---|---|---|---|
| R1 | Provider selection controls execution | Given provider X is selected, only adapter X receives a request. Given two providers, both run concurrently. | Done (`test_executor`) |
| R2 | Eleven providers listed with category, status, capabilities | `ProviderRegistry` lists Google, Bing, Yahoo, DuckDuckGo, Brave, Exa, Tavily, Parallel, Firecrawl, xAI, OpenAI in order, each with category, description, capabilities, status. | Done |
| R3 | Honest provider status | `available` only when a credential exists and the last connection test passed. Providers without a legitimate API show restricted, partner, limited or coming-soon status with the reason. They never run a search. | Done (`test_adapters`) |
| R4 | Real API integrations: Brave, Exa, Tavily, Parallel | Each adapter builds the documented request, parses the documented response, maps errors, reports usage. | Core. Fixture-tested only; no live run yet (see `docs/provider-research.md`) |
| R5 | Remaining integrations (Firecrawl, xAI, OpenAI, DuckDuckGo Instant Answer) | Adapters implement the provider's official API; response type distinguishes grounded answers from listings. | Open |
| R6 | Normalized result contract | Every response uses `ProviderResponse`. Provider-specific fields survive in `metadata` / `provider_data`. Titles, URLs, snippets and ranks are not rewritten (markup is stripped to plain text, original text kept). | Done |
| R7 | Single-engine search UI with provider selector in the composer | Composer has query input, provider dropdown with logo, name, category, status, description, capability badges, search button. Only supported filters render. | Open (UI) |
| R8 | Result cards, pagination, load more, cancel, retry, loading/empty/error states | Cards show rank, favicon, domain, title, snippet, date, URL, provider, open and save actions. Pagination only where the provider supports it. | Core (pagination fields, error mapping); UI open |
| R9 | Compare mode | Same query runs on 2+ providers concurrently; per-provider results, counts, unique, shared and duplicate sources, latency, cost; side-by-side and consolidated views; one provider failing does not block others. | Core Done; UI/API open |
| R10 | Automatic recommendation | Rule-based intent classification; optional resolver only when confidence is low; recommendation explains why; unconnected or unauthorized providers are never recommended for execution; manual choice overrides. | Done (`test_routing`) |
| R11 | Research mode | Optional multi-source research flow, separate from single search. | Open |
| R12 | Analytics: usage, spend, latency P50/P95, success/timeout rates, availability, coverage | Every figure derives from stored `provider_executions`; demo data is labelled. | Core (formulas); storage/UI open |
| R13 | Cost model | Per-request, per-1,000, per-10,000 estimates; per-component breakdown (request, credits, input tokens, output tokens, pages); no token charges for request-billed providers; price records carry provider, product, unit, price, currency, effective date, source, last verified, type; prices editable without code changes; estimate vs actual labelled; INR needs a sourced FX rate. | Done (`test_pricing`); admin UI open |
| R14 | Benchmarking | Datasets with query, category, date, judgments, method. Identical queries and settings for all providers. P@10, R@10 (when reference exists), NDCG@10, MRR, latency distribution, error rate, sample size and confidence. Only queries every compared provider answered are used for comparison. Live and benchmark data are distinguishable. | Core Done (`test_benchmarks`); persistence, scheduling, UI open |
| R15 | Extraction | Select URLs, extract via Firecrawl/Tavily/Exa, export Markdown/JSON/CSV, show status, duration, cost; no crawling beyond the requested page. | SSRF guard Done; adapters, jobs, export open |
| R16 | Accounts and isolation | Registration, login, per-user history, saved results, collections, deletion. A user can never read another user's data. | Open |
| R17 | Provider connections (BYOK) | Per-provider card, masked key, test connection, status. Keys encrypted at rest, never in browser storage, responses or logs. | `Credential` type Done; vault, API, UI open |
| R18 | API surface | Endpoints listed in the brief with typed schemas, pagination, job ids, SSE for partial results. | Open |
| R19 | Persistence | Schema in `design.md` section 4 with FKs, indexes, uniques, cascades. | Open (designed) |

## Non-functional requirements

| ID | Requirement | Acceptance criteria | Status |
|---|---|---|---|
| N1 | Reliability | Independent per-provider timeout; bounded exponential backoff with jitter honoring `Retry-After`; circuit breaker; partial results; cancellation propagates to in-flight calls. | Done |
| N2 | Abuse and cost protection | Per-user per-minute and daily limits, compare-size cap, optional daily spend cap, reserved atomically. | Core Done; wiring to auth open |
| N3 | SSRF protection | Only http/https on ports 80/443; no userinfo; every resolved address public; numeric-IP obfuscation blocked; redirects re-validated; hop cap. | Done (`test_url_guard`) |
| N4 | Secret handling | No key in logs, errors, reprs or API responses. API redirect following disabled so keys cannot leak to another host. | Done for core; vault open |
| N5 | Untrusted content | Provider text rendered as plain text; markup stripped in adapters; no HTML execution. | Core Done; UI sanitization test open |
| N6 | Observability | Structured logs with request correlation id; health endpoint. | Open |
| N7 | Accessibility and responsiveness | Keyboard-operable provider selector, WCAG AA contrast, mobile layout. | Open |
| N8 | Quality gates | pytest, ruff and mypy clean; frontend typecheck, lint, unit and e2e tests. | Backend Done; frontend open |
| N9 | Privacy | Disclosure that queries go to the selected provider; retention setting; delete history. | Open |
| N10 | Caching and terms | Provider data is cached or stored only where the provider's terms allow; raw payload retention is configurable. | Open (needs per-provider terms review) |
