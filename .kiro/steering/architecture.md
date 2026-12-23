# Architecture

```
Browser (Next.js) --> FastAPI --> SearchExecutor --> ProviderRegistry --> adapters --> Transport --> provider API
                         |             |  retry, timeout, circuit breaker, quota
                         |             +--> comparison, pricing, benchmark, routing (pure functions)
                         +--> PostgreSQL (users, sessions, executions, usage, pricing, benchmarks)
                         +--> Redis (cache where terms permit, rate limits, job status)
```

## Core package layout (`backend/src/omnisearch`)
- `domain/models.py`: normalized `SearchRequest`, `SearchResult`, `ProviderResponse`, `Usage`, capability and status enums.
- `providers/base.py`: `ProviderAdapter` template (validate, build_request, parse_response, error mapping, latency). `RestrictedAdapter` for providers with no legitimate integration.
- `providers/<id>/adapter.py`: one adapter per provider. `registry.py` derives honest status.
- `orchestration/`: `SearchExecutor` (single and concurrent compare, streaming in completion order), `retry`, `circuit_breaker`, `quota`.
- `analysis/compare.py`: canonical URLs, unique, shared and duplicate sources, overlap, reciprocal-rank-fusion merged view.
- `pricing/book.py`: price book, per-component cost attribution, FX that refuses to guess.
- `benchmarks/`: P@k, R@k, NDCG@k, MRR, percentiles, confidence intervals, runner that scores identical queries across providers.
- `routing/`: rule-based intent classifier, optional resolver, recommender.
- `security/url_guard.py`: SSRF guard with redirect validation.

## Invariants
- An executor call never raises a provider error. Failures return a `ProviderResponse` with status, so one provider cannot break another.
- Adapters never read the clock or network except through injected collaborators.
- Raw provider values that have no first-class field go into `SearchResult.metadata` / `ProviderResponse.provider_data`, not away.
