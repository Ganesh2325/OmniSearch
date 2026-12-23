"""Benchmark datasets and a runner that gives every provider the identical queries and settings."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import mean

from omnisearch.analysis.compare import canonical_url
from omnisearch.benchmarks import metrics as m
from omnisearch.domain.models import ProviderResponse, SearchRequest
from omnisearch.orchestration.executor import SearchExecutor
from omnisearch.providers.base import Credential

CATEGORIES = ("general", "academic", "technical", "news", "programming", "business", "product")
EVALUATION_METHODS = ("human_judgments", "reference_urls", "llm_judge_assisted")


@dataclass(frozen=True)
class BenchmarkQuery:
    id: str
    query: str
    category: str
    judgments: Mapping[str, int]  # canonical URL -> grade 0..3
    evaluation_method: str
    test_date: date
    reference_info: str = ""

    def __post_init__(self) -> None:
        if self.category not in CATEGORIES:
            raise ValueError(f"Unknown category {self.category!r}")
        if self.evaluation_method not in EVALUATION_METHODS:
            raise ValueError(f"Unknown evaluation method {self.evaluation_method!r}")
        if any(g not in (0, 1, 2, 3) for g in self.judgments.values()):
            raise ValueError("Judgment grades must be 0..3")


@dataclass(frozen=True)
class BenchmarkDataset:
    name: str
    version: str
    queries: tuple[BenchmarkQuery, ...]
    is_demo: bool = False  # demonstration data must be labelled in every view

    @classmethod
    def from_file(cls, path: str | Path) -> BenchmarkDataset:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        qs = tuple(
            BenchmarkQuery(
                id=q["id"], query=q["query"], category=q["category"],
                judgments={canonical_url(u): int(g) for u, g in q["judgments"].items()},
                evaluation_method=q["evaluation_method"], test_date=date.fromisoformat(q["test_date"]),
                reference_info=q.get("reference_info", ""),
            )
            for q in data["queries"]
        )
        return cls(data["name"], data["version"], qs, bool(data.get("is_demo", False)))


@dataclass
class QueryRun:
    query_id: str
    category: str
    provider: str
    ok: bool
    error_kind: str | None
    latency_ms: int | None
    result_count: int
    precision_at_10: float | None = None
    recall_at_10: float | None = None
    ndcg_at_10: float | None = None
    reciprocal_rank: float | None = None
    unjudged_rate: float | None = None
    cost_usd: float | None = None
    urls: list[str] = field(default_factory=list)
    run_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    measurement_source: str = "benchmark"  # never mixed with live operational measurements


@dataclass
class ProviderSummary:
    provider: str
    category: str
    n_queries: int
    precision_at_10: float | None
    recall_at_10: float | None
    ndcg_at_10: float | None
    mrr: float | None
    ndcg_ci95: tuple[float, float, float] | None
    confidence: str
    latency: dict
    error_rate: float
    mean_unjudged_rate: float | None


@dataclass
class BenchmarkResult:
    dataset: str
    version: str
    is_demo: bool
    providers: list[str]
    settings: dict
    runs: list[QueryRun]
    comparable_query_ids: list[str]
    excluded_query_ids: list[str]  # at least one provider failed, so the query is not used for comparison
    summaries: list[ProviderSummary]


async def run_benchmark(
    dataset: BenchmarkDataset,
    provider_ids: list[str],
    executor: SearchExecutor,
    credentials: Mapping[str, Credential],
    *,
    max_results: int = 10,
    cost_fn=None,
) -> BenchmarkResult:
    """Run every query against every provider with identical settings.

    ``cost_fn(ProviderResponse) -> float | None`` attributes cost; pass None to skip.
    """
    runs: list[QueryRun] = []
    for q in dataset.queries:
        req = SearchRequest(query=q.query, max_results=max_results, category_hint=q.category if q.category == "news" else None)
        responses = await executor.compare(provider_ids, req, credentials)
        for resp in responses:
            runs.append(_score(q, resp, cost_fn))

    ok_by_query: dict[str, set[str]] = defaultdict(set)
    for r in runs:
        if r.ok:
            ok_by_query[r.query_id].add(r.provider)
    comparable = [q.id for q in dataset.queries if ok_by_query[q.id] >= set(provider_ids)]
    excluded = [q.id for q in dataset.queries if q.id not in comparable]
    return BenchmarkResult(
        dataset=dataset.name, version=dataset.version, is_demo=dataset.is_demo, providers=list(provider_ids),
        settings={"max_results": max_results, "k": 10, "relevance_threshold": m.DEFAULT_THRESHOLD},
        runs=runs, comparable_query_ids=comparable, excluded_query_ids=excluded,
        summaries=summarize(runs, provider_ids, set(comparable)),
    )


def _score(q: BenchmarkQuery, resp: ProviderResponse, cost_fn) -> QueryRun:
    if not resp.ok:
        return QueryRun(q.id, q.category, resp.provider, False, resp.error_kind.value if resp.error_kind else "error", resp.metrics.latency_ms or None, 0)
    urls = [canonical_url(r.url) for r in resp.results]
    return QueryRun(
        query_id=q.id, category=q.category, provider=resp.provider, ok=True, error_kind=None,
        latency_ms=resp.metrics.latency_ms, result_count=len(urls),
        precision_at_10=m.precision_at_k(urls, q.judgments, 10),
        recall_at_10=m.recall_at_k(urls, q.judgments, 10),
        ndcg_at_10=m.ndcg_at_k(urls, q.judgments, 10),
        reciprocal_rank=m.reciprocal_rank(urls, q.judgments),
        unjudged_rate=m.unjudged_rate(urls, q.judgments, 10),
        cost_usd=cost_fn(resp) if cost_fn else None,
        urls=urls,
    )


def summarize(runs: list[QueryRun], provider_ids: list[str], comparable: set[str] | None = None) -> list[ProviderSummary]:
    """Per provider and category. Quality metrics use only ``comparable`` queries so providers are
    scored on the identical query set; error rate and latency use every attempt."""
    out: list[ProviderSummary] = []
    cats = sorted({r.category for r in runs})
    for pid in provider_ids:
        for cat in cats:
            mine = [r for r in runs if r.provider == pid and r.category == cat]
            if not mine:
                continue
            scored = [r for r in mine if r.ok and (comparable is None or r.query_id in comparable)]
            ndcgs = [r.ndcg_at_10 for r in scored if r.ndcg_at_10 is not None]
            recalls = [r.recall_at_10 for r in scored if r.recall_at_10 is not None]
            out.append(
                ProviderSummary(
                    provider=pid, category=cat, n_queries=len(scored),
                    precision_at_10=_avg([r.precision_at_10 for r in scored]),
                    recall_at_10=_avg(recalls),
                    ndcg_at_10=_avg(ndcgs),
                    mrr=_avg([r.reciprocal_rank for r in scored]),
                    ndcg_ci95=m.mean_ci95(ndcgs),
                    confidence=m.confidence_label(len(scored)),
                    latency=m.latency_summary([r.latency_ms for r in mine if r.ok and r.latency_ms is not None]),
                    error_rate=sum(1 for r in mine if not r.ok) / len(mine),
                    mean_unjudged_rate=_avg([r.unjudged_rate for r in scored]),
                )
            )
    return out


def _avg(values: Sequence[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return mean(vals) if vals else None
