import asyncio

import pytest

from omnisearch.providers.registry import ProviderRegistry
from omnisearch.routing.intent import Intent, IntentResult, classify, classify_rules
from omnisearch.routing.recommend import ProviderProfile, recommend
from tests.conftest import FakeTransport


@pytest.mark.parametrize("query,expected", [
    ("Find recent research papers about multi-agent AI frameworks", Intent.ACADEMIC),
    ("latest news about the chip export rules", Intent.LATEST_NEWS),
    ("python asyncio gather swallowing exception", Intent.PROGRAMMING),
    ("FastAPI documentation for dependency injection", Intent.TECHNICAL_DOCS),
    ("competitors of Notion", Intent.COMPETITOR_RESEARCH),
    ("market size of vector databases CAGR", Intent.MARKET_RESEARCH),
    ("extract the content from https://example.com/post", Intent.WEBPAGE_EXTRACTION),
    ("what is photosynthesis", Intent.GENERAL),
])
def test_rule_classifier(query, expected):
    assert classify_rules(query).intent == expected


def test_default_is_low_confidence_general():
    r = classify_rules("what is photosynthesis")
    assert r.source == "default" and r.confidence == 0.5 and r.signals == ()


class SpyResolver:
    def __init__(self, answer):
        self.calls, self.answer = [], answer

    async def resolve(self, query, candidates):
        self.calls.append((query, candidates))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_resolver_is_not_called_for_confident_queries():
    spy = SpyResolver(Intent.GENERAL)
    r = asyncio.run(classify("python asyncio gather exception traceback", spy))
    assert r.intent == Intent.PROGRAMMING and spy.calls == []


def test_resolver_called_only_when_ambiguous_and_failures_are_contained():
    spy = SpyResolver(Intent.SEMANTIC_DISCOVERY)
    r = asyncio.run(classify("what is photosynthesis", spy))
    assert len(spy.calls) == 1 and r.intent == Intent.SEMANTIC_DISCOVERY and r.source == "resolver"
    broken = SpyResolver(RuntimeError("llm down"))
    r2 = asyncio.run(classify("what is photosynthesis", broken))
    assert r2.intent == Intent.GENERAL and r2.source == "default"


def profiles(connected=("brave", "exa", "tavily", "parallel"), **over):
    reg = ProviderRegistry(FakeTransport())
    out = []
    for a in reg.all():
        out.append(ProviderProfile(a.id, a.info.name, a.info.capabilities, reg.is_executable(a.id), a.id in connected, **over.get(a.id, {})))
    return out


def test_research_query_recommends_semantic_providers_with_reasons():
    intent = classify_rules("Find recent research papers about multi-agent AI frameworks")
    rec = recommend(intent, profiles())
    ids = [r.provider_id for r in rec.recommended]
    assert ids[0] == "exa"
    assert any("supports semantic search" in reason for reason in rec.recommended[0].reasons)
    scores = {r.provider_id: r.score for r in rec.recommended}
    assert "brave" not in scores or scores["brave"] < scores["exa"]  # lacking semantic search ranks lower
    assert "never run automatically" in rec.note


def test_unconnected_providers_are_listed_but_not_recommended():
    intent = classify_rules("Find recent research papers about multi-agent AI frameworks")
    rec = recommend(intent, profiles(connected=("tavily",)))
    assert [r.provider_id for r in rec.recommended] == ["tavily"]  # usable even without semantic capability
    assert {r.provider_id for r in rec.suitable_but_unavailable} >= {"exa", "parallel"}
    assert all("unavailable: not connected" in r.reasons[-1] for r in rec.suitable_but_unavailable)


def test_unauthorized_provider_is_never_recommended_for_execution():
    intent = classify_rules("latest news on chip exports")
    over = {"tavily": {"authorized": False}}
    rec = recommend(intent, profiles(**over))
    assert "tavily" not in [r.provider_id for r in rec.recommended]
    assert any(r.provider_id == "tavily" and "not authorized" in r.reasons[-1] for r in rec.suitable_but_unavailable)


def test_restricted_providers_are_never_recommended():
    rec = recommend(classify_rules("what is photosynthesis"), profiles(connected=("google", "bing", "brave")))
    assert all(r.provider_id not in ("google", "bing", "yahoo", "duckduckgo") for r in (*rec.recommended, *rec.suitable_but_unavailable))


def test_benchmark_data_only_counts_with_enough_samples():
    intent = IntentResult(Intent.ACADEMIC, 0.9, ("research papers",))
    thin = recommend(intent, profiles(**{"parallel": {"benchmark": {"academic": (0.99, 3)}}}))
    p = next(r for r in thin.recommended if r.provider_id == "parallel")
    assert any("benchmark data ignored: only 3" in x for x in p.reasons)
    strong = recommend(intent, profiles(**{"parallel": {"benchmark": {"academic": (0.99, 40)}}, "exa": {"benchmark": {"academic": (0.40, 40)}}}))
    assert strong.recommended[0].provider_id == "parallel"
    assert any("NDCG@10 0.99 on 40 academic" in x for x in strong.recommended[0].reasons)


def test_news_requires_news_or_freshness_capability():
    rec = recommend(classify_rules("latest news on elections"), profiles())
    ids = {r.provider_id for r in rec.recommended}
    assert "parallel" not in ids  # no news / freshness capability
    assert ids  # but others qualify
