# Tasks

`[x]` = implemented and verified by the commands in `.kiro/steering/quality.md`. `[ ]` = not done. **Blocked** items need network access to package registries or provider documentation, which the build sandbox did not have (pip and npm returned 403, so FastAPI, SQLAlchemy, Next.js and React could not be installed or run).

Verification at last update: `pytest` 356 passed, `ruff` clean, `mypy` clean (67 files), browser check 60/60. No live provider has been run from the build sandbox.

## Phase 0: Audit and specification
- [x] 0.1 Audit repository (empty, no commits). Greenfield.
- [x] 0.2 Research provider APIs, status and pricing; record in `docs/provider-research.md`.
- [x] 0.3 Steering files and this spec.

## Phase 1: Product foundation (frontend)
- [x] 1.0 Interim stdlib local console (`omnisearch.web`): provider selector, single search, analytics from recorded searches, provider cards. Not the production UI.
- [ ] 1.1 **Blocked** Scaffold Next.js + TypeScript + Tailwind + shadcn/ui.
- [ ] 1.2 Design tokens, light/dark theme, app shell with compact sidebar and mobile nav.
- [ ] 1.3 `ProviderLogo`, `ProviderStatus`, `ProviderSelector`, `SearchComposer`.
- [ ] 1.4 Search workspace with session context.

## Phase 2: Provider infrastructure
- [x] 2.1 Domain model and capability/status enums.
- [x] 2.2 Adapter contract, `Credential`, `Transport`, error mapping, latency, rate-limit header capture.
- [x] 2.3 Registry with status derivation (`available` only after a passing test).
- [x] 2.4 Brave, Exa, Tavily, Parallel adapters (fixture-tested).
- [x] 2.5 Restricted adapters: Google, Bing, Yahoo, DuckDuckGo, Firecrawl, xAI, OpenAI with real status reasons.
- [x] 2.6 Stdlib transport (no redirects, http(s) only) tested over loopback HTTP.
- [ ] 2.7 **Blocked** Run each adapter against its live API with a real key; update `docs/provider-research.md`.
- [ ] 2.8 **Blocked** Credential vault with `cryptography` (AES-GCM/Fernet, key versioning) and KMS integration.
- [ ] 2.9 httpx-based `Transport` (optional replacement).

## Phase 2b: API and persistence
- [ ] 2b.1 **Blocked** FastAPI app, Pydantic schemas, error envelope, request-id middleware, health endpoint.
- [ ] 2b.2 **Blocked** SQLAlchemy models and Alembic migration for the schema in `design.md` section 4.
- [ ] 2b.3 Auth (registration, login, sessions, CSRF), account isolation tests.
- [ ] 2b.4 Provider connect/test/delete endpoints.

## Phase 2c: MCP integration
- [x] 2c.1 Streamable-HTTP MCP client (JSON and SSE replies, session id, session re-establish, error mapping), tested against a fake and over real loopback HTTP.
- [x] 2c.2 Pinned server config with URL validation (https only, no secrets in URL, loopback opt-in).
- [x] 2c.3 Schema-driven tool selection and arguments; tolerant output parser that fails loudly and keeps raw text.
- [x] 2c.4 Exa, Parallel, Firecrawl search over MCP. Old Exa and Parallel REST adapters removed.
- [x] 2c.5 Registry client plus CLI `mcp search | tools | verify | pin`; `pin` refuses URLs the registry does not list.
- [x] 2c.6 Google, DuckDuckGo, Yahoo as MCP slots with no server pinned (honest status and instructions).
- [x] 2c.7 Demo mode, demo data and hardcoded analytics removed; analytics now come from a local SQLite record of real searches.
- [ ] 2c.8 **Needs network** Run `mcp verify` and a real search against each live server; confirm tool names, parameters, auth header and output format; fill `verified_on`.
- [x] 2c.9 Pinned owner-supplied servers: JoJ API for Google and DuckDuckGo, seoapi.com for Yahoo (strict JSON parsing, no retries on metered calls, third-party disclosure, key redaction).
- [ ] 2c.9b **Needs network and a key** Confirm tool names and output for Google and DuckDuckGo.
- [ ] 2c.9c Yahoo: replace the pin with a real web-search server (the supplied one is a crawler IP checker).
- [ ] 2c.10 Firecrawl scrape/crawl and Exa/Parallel fetch tools for extraction (Phase 7).

## Phase 2d: Keyless engines, parallel chats, comparison
- [x] 2d.1 Exa, Tavily, Parallel, Firecrawl keyless over MCP; other engines shown as coming soon.
- [x] 2d.2 Parallel chats, side-by-side compare, scorecard, user relevance ratings.
- [x] 2d.3 Recency detection, date filtering, client-side paging, related queries.
- 2d.4 Removed at the owner's request: DeepSeek (its hosted API is paid).
- [x] 2d.6 You.com over MCP; local `.env` key storage; key redaction and a committed-secret test.
- [x] 2d.7 You.com logo added, redrawn from the image the owner supplied.
- [x] 2d.8 Engines are checked on start and a successful search is remembered across restarts.
- [x] 2d.9 Screen shows results only: no status pills, key or connector details; errors are plain and logged server-side.
- [x] 2d.10 Comparison layout for any number of engines (checked with 5, 10 and 14); short previews with Show more.
- [x] 2d.11 A link inside a notice is no longer turned into a search result.
- [x] 2d.12 Google, Bing, Yahoo, DuckDuckGo and Brave through SerpApi's MCP server; new Exa logo.
- [ ] 2d.13 **Needs network** Confirm SerpApi's Brave engine name and live response shapes.
- [x] 2d.14 Missing key shows 'Not connected' and is asked for at start-up; engine descriptions on the Providers page; Check now buttons removed.
- 2d.15 Removed at the owner's request: connecting from the page. Keys are set by the developer on the server (`backend/.env` or environment).
- [x] 2d.16 Public mode (password, host allow-list, daily caps) with Dockerfile and Render blueprint. Container build not run (no container runtime in the sandbox).
- [ ] 2d.17 Owner deploys and verifies the hosted site.
- [ ] 2d.5 **Needs network** Verify the four live servers.

## Phase 3: Search execution
- [x] 3.1 Single-provider execution with timeout, bounded retry, breaker, error containment.
- [ ] 3.2 `POST /api/search`, persistence of sessions/queries/executions/results, history endpoints.
- [ ] 3.3 Result card, list, pagination, loading, empty, error, retry, cancel UI.

## Phase 4: Comparison
- [x] 4.1 Concurrent execution, completion-order streaming, partial failure, cancellation.
- [x] 4.2 Canonical URL, unique/shared/duplicate/overlap, merged view with preserved ranks.
- [ ] 4.3 `POST /api/search/compare` with SSE; `EngineComparisonView` with side-by-side and consolidated modes.

## Phase 5: Analytics and benchmarking
- [x] 5.1 Price book, cost attribution by component, estimates for 1,000 and 10,000, sourced FX.
- [x] 5.2 Benchmark metrics (P@k, R@k, NDCG@k, MRR, percentiles, CI, confidence, freshness) with hand-computed tests.
- [x] 5.3 Benchmark runner with identical queries across providers and exclusion of non-comparable queries.
- [ ] 5.4 Persist usage and benchmark runs; analytics endpoints with `source` tags.
- [ ] 5.5 Human-reviewed benchmark datasets per category (needs reviewers; do not ship invented judgments).
- [ ] 5.6 Dashboard charts, filters, drill-down, CSV/JSON export, admin pricing editor.

## Phase 6: Search intelligence
- [x] 6.1 Rule-based intent classifier; optional resolver called only when ambiguous.
- [x] 6.2 Recommender with capability fit, benchmark (min sample size), latency, cost; explanations; never auto-executes.
- [ ] 6.3 LLM resolver implementation (needs a configured provider and key).
- [ ] 6.4 `POST /api/search/recommend`, recommendation UI, research mode (R11).

## Phase 7: Extraction
- [x] 7.1 SSRF guard with redirect validation (tested, incl. numeric-IP obfuscation).
- [ ] 7.2 Firecrawl adapter (search, scrape, crawl); Tavily Extract; Exa Contents.
- [ ] 7.3 Extraction jobs, status, cost; Markdown/JSON/CSV export; `ExtractionPanel`.

## Phase 8: Remaining providers
- [ ] 8.1 xAI web search (grounded answers). 8.2 OpenAI Responses web search. 8.3 DuckDuckGo Instant Answer (limited capability). 8.4 Re-check Google, Bing, Yahoo status; integrate only through permitted routes.

## Phase 9: Production readiness
- [x] 9.1 Per-user quota and spend guard (core).
- [ ] 9.2 Structured logging with correlation ids, health checks.
- [ ] 9.3 Frontend and e2e tests (the 12 workflows in the brief), accessibility audit.
- [ ] 9.4 Dockerfiles, docker-compose (Postgres, Redis), CI, deployment docs.
- [ ] 9.5 Security review of auth, vault and API layers; per-provider terms review for caching and storage.
