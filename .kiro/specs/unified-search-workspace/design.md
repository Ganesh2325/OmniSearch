# Design: Unified Search Workspace

Items marked **[built]** exist in `backend/src/omnisearch` with tests. Everything else is design for the layers not yet built.

## 1. Architecture
Browser (Next.js) calls FastAPI. FastAPI authenticates, applies quotas, and hands requests to the core `SearchExecutor`, which runs provider adapters through a `Transport`. The browser never calls providers or sees keys. See `.kiro/steering/architecture.md` for the diagram and module map.

The core stays framework-free so it can be tested without a network. FastAPI, SQLAlchemy and Redis are adapters around it.

## 2. Data flow: single search
1. `POST /api/search {provider, query, filters}`; auth and CSRF checked; request validated by Pydantic.
2. Quota check-and-reserve **[built: `QuotaManager`]**.
3. Credential for (user, provider) loaded from the vault and wrapped in `Credential` **[built]**.
4. `SearchExecutor.execute` **[built]**: circuit-breaker check, adapter `search` under a per-provider timeout, bounded retry.
5. Adapter validates, builds the request, sends via `Transport`, maps HTTP status to `ProviderError`, parses to `ProviderResponse`, measures latency **[built]**.
6. Persist `search_query` + `provider_execution` + `search_result` rows + `api_usage` with cost from `PriceBook.cost_of` **[cost built; persistence open]**.
7. Return normalized JSON. Search history is stored according to the user's retention setting.

## 3. Data flow: compare
`POST /api/search/compare {providers[], query}` creates a search session and opens an SSE stream. `SearchExecutor.stream_compare` **[built]** yields each provider's response as it completes, so a slow provider never delays a fast one. Each event carries one provider's normalized response. After the last event, `compare_responses` **[built]** produces unique, shared and duplicate counts, pairwise overlap and the merged view, sent as a final `summary` event. Closing the stream cancels in-flight provider calls **[built: cancellation propagates]**.

## 4. Database design (PostgreSQL via SQLAlchemy + Alembic)
All user-owned tables carry `user_id` and every query filters on it. Benchmark tables are global and hold no user data.

| Table | Key columns | Constraints and indexes |
|---|---|---|
| `users` | id, email, password_hash, created_at | unique(email) |
| `user_settings` | user_id PK/FK, retention_days, store_history, default_provider, currency, allow_recommended_providers (jsonb of authorized ids) | FK cascade |
| `providers` | id (slug), name, category, docs_url, default_status, status_reason | seeded from adapter `ProviderInfo` |
| `provider_capabilities` | provider_id, capability | PK(provider_id, capability) |
| `user_provider_connections` | id, user_id, provider_id, status, last_test_at, last_test_ok, last_test_error_kind, key_hint | unique(user_id, provider_id) |
| `provider_credentials` | connection_id PK/FK, ciphertext, key_version, created_at | 1:1 cascade; never selected by list queries |
| `search_sessions` | id, user_id, mode (single/compare/recommend/research), title, created_at | idx(user_id, created_at desc) |
| `search_queries` | id, session_id, user_id, query_text, filters jsonb, created_at | idx(session_id) |
| `provider_executions` | id, query_id, provider_id, status, error_kind, latency_ms, attempts, result_count, response_type, provider_data jsonb, is_demo, started_at | idx(provider_id, started_at); idx(query_id) |
| `search_results` | id, execution_id, rank, title, url, canonical_url, snippet, published_at, source_domain, favicon_url, highlights jsonb, score, metadata jsonb | idx(execution_id, rank); idx(canonical_url) |
| `saved_results` | id, user_id, result snapshot columns, note, created_at | unique(user_id, canonical_url) |
| `collections`, `collection_items` | collection(user_id, name), item(collection_id, saved_result_id) | unique(user_id, name); cascade |
| `api_usage` | id, execution_id, user_id, provider_id, product, requests, credits, input_tokens, output_tokens, pages, cost_amount, currency, cost_basis | idx(user_id, created_at); idx(provider_id, created_at) |
| `pricing_records` | provider_id, product, billing_unit, unit_price, currency, effective_date, source_url, last_verified, pricing_type, notes | unique(provider_id, product, billing_unit, effective_date) |
| `benchmark_datasets`, `benchmark_queries`, `benchmark_judgments` | dataset(name, version, is_demo); query(category, method, test_date); judgment(query_id, canonical_url, grade 0-3, reviewer, method) | unique(query_id, canonical_url) |
| `benchmark_runs`, `benchmark_metrics` | run(dataset_id, started_at, settings jsonb); metric(run_id, provider_id, query_id, p10, r10, ndcg10, rr, latency_ms, ok, cost) | idx(run_id, provider_id) |
| `extraction_jobs`, `extracted_documents`, `exports` | job(user_id, provider_id, status, urls, duration_ms, cost); document(job_id, url, markdown, metadata jsonb, tables jsonb); export(user_id, format, object_key) | cascade from job |

Relational columns hold everything queried or aggregated. JSONB holds only provider-specific metadata that is displayed, not filtered on. Deleting a session cascades to queries, executions, results and usage rows (usage is kept in aggregate when retention is configured). Operational analytics read `provider_executions` and `api_usage`. Benchmark analytics read `benchmark_metrics`. The two are never merged in one chart without a visible label.

## 5. API design
Endpoints follow the brief. Additional rules: all request and response bodies are Pydantic models; list endpoints use cursor pagination; async work returns `202` with a job id and exposes status at `GET .../{id}`; errors use one envelope `{error: {code, message, request_id}}`.

| Endpoint | Notes |
|---|---|
| `POST /api/search`, `/compare`, `/recommend` | recommend only returns suggestions and explanations; it never executes |
| `GET /api/search/{id}`, `/history`; `POST /api/search/{id}/cancel` | history is user-scoped |
| `POST /api/extraction`, `GET /api/extraction/{job_id}` | URLs pass the SSRF guard before a job is accepted |
| `GET /api/providers`, `/{id}`; `POST /{id}/connect`, `/{id}/test`; `DELETE /{id}/connection` | `connect` accepts a key once and returns only a masked hint |
| `GET /api/analytics/{overview,providers,costs,performance}` | each response includes `source: live | benchmark | demo` |
| `GET /api/benchmarks`; `POST /api/benchmarks/run` | run is an admin-only background job |
| `GET /api/usage`, `/api/pricing`; `PUT /api/admin/pricing` | pricing edits create new dated records, never overwrite |

## 6. Provider integration strategy
One adapter per provider implements `build_request` and `parse_response`; the base class handles validation, timing, status mapping and rate-limit header capture **[built]**. Phase order follows the brief: Brave, Exa, Tavily, Parallel first **[built, fixture-tested]**. Providers without a legitimate API use `RestrictedAdapter`, which reports the real status and refuses to run **[built]**. Grounded-answer providers (Tavily with `include_answer`, later xAI and OpenAI) set `response_type=grounded_answer` and put generated text in `answer`, separate from `results` **[built for Tavily]**.

## 7. UI architecture (Next.js App Router)
Routes: `/` (new search), `/history`, `/saved`, `/collections`, `/compare`, `/intelligence`, `/usage`, `/settings/providers`, `/settings`. A compact sidebar and the search workspace share one layout. Server state uses TanStack Query; compare streams via `EventSource`. Components: `SearchComposer`, `ProviderSelector` (combobox, keyboard accessible, shows status and capability badges), `ProviderLogo` (uses licensed assets with a text fallback), `ProviderStatus`, `SearchResultCard`, `SearchResultList`, `SearchLoadingState`, `SearchErrorState`, `SearchModeSelector`, `EngineComparisonView`, `PerformanceDashboard`, `CostAnalytics`, `BenchmarkChart`, `UsageSummary`, `ProviderSettingsCard`, `SearchHistory`, `SavedSearchCollection`, `ExtractionPanel`. Filter controls are generated from `supported_filters` returned by `GET /api/providers`, so an unsupported filter cannot render. Provider logos must come from each vendor's brand kit; none are bundled yet.

## 8. Security
- Auth: argon2id password hashes, HttpOnly SameSite=Lax session cookie, CSRF token on mutating requests, CORS allow-list.
- Secrets: keys encrypted with AES-GCM or Fernet under a KMS-managed data key, key version stored per row; decrypted only inside the request that needs it **[vault open; `Credential` built]**.
- SSRF: `UrlGuard` before extraction and any server-side fetch; provider API calls never follow redirects **[built]**.
- Untrusted content: adapters strip markup to text **[built]**; the UI renders text nodes only and opens links with `rel="noopener noreferrer"`.
- Abuse: per-user quotas and spend cap **[built]**; IP rate limiting at the edge.
- Privacy: disclosure banner; retention and delete controls; query text excluded from logs.

## 9. Performance
Async I/O everywhere; compare runs providers concurrently **[built]**; per-provider timeouts and breaker **[built]**; cache identical queries per (provider, filters) for a short TTL only where terms permit (per-provider flag, default off); cursor pagination; indexes above.

## 10. Analytics design
- **Operational (live)**: from `provider_executions` and `api_usage`: request counts, success, timeout and error rates, P50/P95 latency **[`latency_summary` built]**, spend by component, availability as the share of successful executions in a window.
- **Benchmark**: from `benchmark_metrics` computed by `run_benchmark` **[built]**. Charts show category, n, confidence label and CI. Quality, cost and latency are never collapsed into one score.
- **Coverage**: unique, shared, duplicate and overlap from `compare_responses` **[built]**; "relevant source" counts use judgments.
- **Metric explanations**: each chart carries a definition of its metric (P@10, R@10, NDCG@10, MRR) and its evaluation method. LLM-judged scores are labelled assisted, not ground truth.
- **Cost**: every figure is "list price x measured usage" or provider-reported, tagged `official | manually_configured | estimated`; never called an invoice **[built]**.
- **Export**: CSV and JSON of the underlying rows behind any chart.
