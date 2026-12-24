import asyncio
import math
from datetime import UTC, date, datetime

import pytest

from omnisearch.benchmarks import metrics as m
from omnisearch.benchmarks.runner import BenchmarkDataset, BenchmarkQuery, run_benchmark
from omnisearch.mcp.config import McpConfig
from omnisearch.orchestration.executor import ExecutorConfig, SearchExecutor
from omnisearch.orchestration.retry import RetryPolicy
from omnisearch.providers.base import Credential
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.registry import ProviderRegistry
from omnisearch.providers.tavily.adapter import TavilyAdapter
from tests.conftest import FakeTransport, json_response

J = {"a": 3, "b": 2, "c": 1, "d": 0, "e": 2}


def test_precision_recall_mrr_hand_computed():
    ranked = ["x", "a", "d", "b", "y"]
    assert m.precision_at_k(ranked, J, 5) == 2 / 5  # a and b are >= threshold 2
    assert m.precision_at_k(["a"], J, 10) == 0.1  # divides by k, penalising short lists
    assert m.recall_at_k(ranked, J, 5) == 2 / 3  # relevant set = {a, b, e}
    assert m.recall_at_k(ranked, {"z": 0}, 5) is None
    assert m.reciprocal_rank(ranked, J) == 0.5
    assert m.reciprocal_rank(["x", "y"], J) == 0.0


def test_ndcg_hand_computed():
    ranked = ["b", "a"]  # grades 2, 3
    dcg = (2**2 - 1) / math.log2(2) + (2**3 - 1) / math.log2(3)
    ideal = (2**3 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3) + (2**2 - 1) / math.log2(4) + (2**1 - 1) / math.log2(5)
    assert m.ndcg_at_k(ranked, J, 10) == pytest.approx(dcg / ideal)
    assert m.ndcg_at_k(["a", "b", "e", "c"], J, 10) == pytest.approx(1.0)  # ideal order
    assert m.ndcg_at_k(["x"], {"a": 0}, 10) is None


def test_unjudged_rate():
    assert m.unjudged_rate(["a", "x", "y", "d"], J, 4) == 0.5
    assert m.unjudged_rate([], J) == 0.0


def test_percentiles_match_linear_interpolation():
    vals = [100, 200, 300, 400, 500]
    assert m.percentile(vals, 50) == 300
    assert m.percentile(vals, 95) == pytest.approx(480)
    assert m.percentile([7], 95) == 7 and m.percentile([], 50) is None
    s = m.latency_summary(vals)
    assert s["n"] == 5 and s["mean"] == 300 and s["max"] == 500


def test_confidence_interval_and_labels():
    assert m.mean_ci95([0.5]) is None  # one sample: no spread
    mean, lo, hi = m.mean_ci95([0.4, 0.6, 0.5, 0.7, 0.3])
    assert mean == pytest.approx(0.5) and lo < 0.5 < hi
    assert (hi - lo) / 2 == pytest.approx(2.776 * 0.1581139 / math.sqrt(5), rel=1e-3)  # t(4)=2.776
    assert [m.confidence_label(n) for n in (1, 5, 20, 50)] == ["very_low", "low", "moderate", "good"]


def test_freshness_stats_reports_date_coverage():
    now = datetime(2026, 12, 1, tzinfo=UTC)
    s = m.freshness_stats(["2026-11-25", "2025-01-01T00:00:00Z", None, "garbage"], now, 30)
    assert s["dated"] == 2 and s["date_coverage"] == 0.5 and s["fresh_rate_among_dated"] == 0.5


# ---------------- runner ----------------
def _brave_payload(urls):
    return json_response({"web": {"results": [{"title": u, "url": u, "description": "d"} for u in urls]}})


def _tavily_payload(urls):
    return json_response({"results": [{"title": u, "url": u, "content": "c"} for u in urls]})


def _dataset():
    def mk(i, q, cat, j):
        return BenchmarkQuery(i, q, cat, j, "human_judgments", date(2026, 12, 1))

    return BenchmarkDataset("unit", "1", (
        mk("q1", "first", "general", {"https://a.com/1": 3, "https://b.com/2": 2}),
        mk("q2", "second", "general", {"https://c.com/1": 3}),
        mk("q3", "third", "academic", {"https://d.com/1": 3}),
    ))


def test_runner_uses_identical_queries_and_excludes_queries_a_provider_failed():
    def by_query(ok_urls, fail_on):
        async def handler(req):
            q = (req.params or {}).get("q") or req.json_body["query"]
            if q == fail_on:
                return json_response({"error": "boom"}, 400)
            return ok_urls(q)
        return handler

    urls_for = {"first": ["https://a.com/1", "https://x.com/9"], "second": ["https://c.com/1"], "third": ["https://d.com/1"]}
    t = FakeTransport({
        BraveAdapter.base_url: by_query(lambda q: _brave_payload(urls_for[q]), fail_on="never"),
        TavilyAdapter.base_url: by_query(lambda q: _tavily_payload(urls_for[q]), fail_on="second"),  # exa fails q2
    })
    ex = SearchExecutor(ProviderRegistry(t, McpConfig({})), config=ExecutorConfig(timeout_per_provider=2, retry=RetryPolicy(max_attempts=1)))
    creds = {"brave": Credential("brave-key-12345678"), "tavily": Credential("exa-key-12345678")}
    result = asyncio.run(run_benchmark(_dataset(), ["brave", "tavily"], ex, creds))

    # every provider was sent every query with the same settings
    sent = {(r.url.split("/")[2], (r.params or {}).get("q") or r.json_body["query"]) for r in t.requests}
    assert sent == {(h, q) for h in ("api.search.brave.com", "api.tavily.com") for q in ("first", "second", "third")}
    assert result.comparable_query_ids == ["q1", "q3"] and result.excluded_query_ids == ["q2"]

    general = {s.provider: s for s in result.summaries if s.category == "general"}
    assert general["brave"].n_queries == general["tavily"].n_queries == 1  # same query set for both
    assert general["tavily"].error_rate == 0.5 and general["brave"].error_rate == 0.0
    assert general["brave"].precision_at_10 == pytest.approx(0.1)  # 1 relevant of 10
    assert general["brave"].recall_at_10 == pytest.approx(0.5)  # 1 of 2 relevant
    assert general["brave"].confidence == "very_low"  # 1 query is not strong evidence
    assert general["brave"].mean_unjudged_rate == 0.5
    assert all(r.measurement_source == "benchmark" for r in result.runs)
    assert result.settings["max_results"] == 10


def test_dataset_validation():
    with pytest.raises(ValueError):
        BenchmarkQuery("x", "q", "nonsense", {}, "human_judgments", date.today())
    with pytest.raises(ValueError):
        BenchmarkQuery("x", "q", "general", {"u": 7}, "human_judgments", date.today())
    with pytest.raises(ValueError):
        BenchmarkQuery("x", "q", "general", {}, "vibes", date.today())
