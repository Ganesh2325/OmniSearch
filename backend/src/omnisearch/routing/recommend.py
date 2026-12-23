"""Provider recommendation. Recommends only; never executes a search.

Scoring (weights are explicit so the explanation can state them):
  capability fit 0.45 | historical benchmark 0.30 | intent prior 0.10 | latency 0.075 | cost 0.075
Missing inputs are excluded and weights renormalised, and the explanation says so.
The intent prior is a small, declared heuristic about which providers are designed for which task;
it is not a claim about result quality and is overridden by benchmark data when enough samples exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from omnisearch.domain.models import Capability
from omnisearch.routing.intent import BENCHMARK_CATEGORY, Intent, IntentResult

MIN_BENCHMARK_SAMPLES = 10

# Hard requirements: a provider lacking these cannot do the job at all, so it is excluded.
REQUIRED = {
    Intent.LATEST_NEWS: [{Capability.NEWS_SEARCH, Capability.FRESHNESS_FILTERING}],
    Intent.CURRENT_EVENTS: [{Capability.NEWS_SEARCH, Capability.FRESHNESS_FILTERING}],
    Intent.WEBPAGE_EXTRACTION: [{Capability.CONTENT_EXTRACTION}],
    Intent.DATA_COLLECTION: [{Capability.CONTENT_EXTRACTION, Capability.WEBSITE_CRAWLING}],
}
DEFAULT_REQUIRED = [{Capability.RAW_WEB_RESULTS}]

# Soft preferences: lacking one lowers the capability-fit score but does not exclude the provider,
# so a user with only a keyword-style provider still gets a usable recommendation.
PREFERRED = {
    Intent.ACADEMIC: {Capability.SEMANTIC_SEARCH},
    Intent.SEMANTIC_DISCOVERY: {Capability.SEMANTIC_SEARCH},
    Intent.COMPETITOR_RESEARCH: {Capability.SEMANTIC_SEARCH},
    Intent.MARKET_RESEARCH: {Capability.SEMANTIC_SEARCH},
    Intent.COMPANY_INFO: {Capability.SEMANTIC_SEARCH},
}
SOFT_MISS_FIT = 0.5

# Declared design-intent priors (provider_id -> 0..1) per intent. Only providers that pass capability fit are scored.
PRIORS: dict[Intent, dict[str, float]] = {
    Intent.ACADEMIC: {"exa": 1.0, "parallel": 0.7, "tavily": 0.6},
    Intent.SEMANTIC_DISCOVERY: {"exa": 1.0, "parallel": 0.6},
    Intent.COMPETITOR_RESEARCH: {"exa": 0.9, "parallel": 0.8, "tavily": 0.7},
    Intent.MARKET_RESEARCH: {"parallel": 0.8, "tavily": 0.8, "exa": 0.7},
    Intent.COMPANY_INFO: {"exa": 0.9, "parallel": 0.7, "tavily": 0.6},
    Intent.LATEST_NEWS: {"tavily": 0.9, "exa": 0.7},
    Intent.CURRENT_EVENTS: {"tavily": 0.9, "exa": 0.7},
    Intent.GENERAL: {"brave": 0.8, "tavily": 0.6},
    Intent.TECHNICAL_DOCS: {"brave": 0.7, "tavily": 0.7, "exa": 0.6},
    Intent.PROGRAMMING: {"brave": 0.7, "exa": 0.7, "tavily": 0.6},
}


@dataclass(frozen=True)
class ProviderProfile:
    id: str
    name: str
    capabilities: frozenset[Capability]
    executable: bool  # an adapter exists that can run searches
    connected: bool  # user has a key and the last test passed
    authorized: bool = True  # user allowed OmniSearch to use it for recommended runs
    status_reason: str | None = None
    median_latency_ms: float | None = None  # from measured data
    cost_per_request_usd: float | None = None
    benchmark: dict[str, tuple[float, int]] = field(default_factory=dict)  # category -> (ndcg@10, n queries)


@dataclass(frozen=True)
class Recommendation:
    provider_id: str
    score: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RecommendationResult:
    intent: IntentResult
    recommended: tuple[Recommendation, ...]  # usable now, ordered
    suitable_but_unavailable: tuple[Recommendation, ...]  # would fit, but not connected/authorized/executable
    note: str = "Recommendations never run automatically. Choose a provider manually to override."


def recommend(intent: IntentResult, profiles: list[ProviderProfile], top_n: int = 3) -> RecommendationResult:
    needs = REQUIRED.get(intent.intent, DEFAULT_REQUIRED)
    category = BENCHMARK_CATEGORY[intent.intent]
    priors = PRIORS.get(intent.intent, {})

    fits: list[tuple[ProviderProfile, list[str]]] = []
    for p in profiles:
        if not p.executable:
            continue
        reasons: list[str] = []
        ok = True
        for group in needs:
            hit = group & p.capabilities
            if not hit:
                ok = False
                break
            reasons.append("supports " + ", ".join(sorted(c.value.replace("_", " ") for c in hit)))
        if ok:
            fits.append((p, reasons))

    latencies = [p.median_latency_ms for p, _ in fits if p.median_latency_ms]
    costs = [p.cost_per_request_usd for p, _ in fits if p.cost_per_request_usd is not None]

    scored: list[tuple[Recommendation, ProviderProfile]] = []
    for p, reasons in fits:
        reasons = list(reasons)
        wanted = PREFERRED.get(intent.intent, set())
        missing = wanted - p.capabilities
        if wanted and not missing:
            reasons.append("supports " + ", ".join(sorted(c.value.replace("_", " ") for c in wanted)))
        elif missing:
            reasons.append("lacks " + ", ".join(sorted(c.value.replace("_", " ") for c in missing)) + " (fits less well)")
        parts: dict[str, tuple[float, float]] = {"capability": (0.45, SOFT_MISS_FIT if missing else 1.0)}  # weight, value
        bench = p.benchmark.get(category)
        if bench and bench[1] >= MIN_BENCHMARK_SAMPLES:
            parts["benchmark"] = (0.30, bench[0])
            reasons.append(f"NDCG@10 {bench[0]:.2f} on {bench[1]} {category} benchmark queries")
        elif bench:
            reasons.append(f"benchmark data ignored: only {bench[1]} {category} queries (need {MIN_BENCHMARK_SAMPLES})")
        if p.id in priors:
            parts["prior"] = (0.10, priors[p.id])
            reasons.append(f"designed for {intent.intent.value.replace('_', ' ')} tasks (declared heuristic)")
        if p.median_latency_ms and len(latencies) > 1:
            lo, hi = min(latencies), max(latencies)
            parts["latency"] = (0.075, 1.0 if hi == lo else 1 - (p.median_latency_ms - lo) / (hi - lo))
            reasons.append(f"median latency {p.median_latency_ms:.0f} ms")
        if p.cost_per_request_usd is not None and len(costs) > 1:
            lo, hi = min(costs), max(costs)
            parts["cost"] = (0.075, 1.0 if hi == lo else 1 - (p.cost_per_request_usd - lo) / (hi - lo))
            reasons.append(f"${p.cost_per_request_usd * 1000:.2f} per 1,000 requests (list price)")
        total_w = sum(w for w, _ in parts.values())
        score = sum(w * v for w, v in parts.values()) / total_w
        scored.append((Recommendation(p.id, round(score, 4), tuple(reasons)), p))

    scored.sort(key=lambda t: (-t[0].score, t[1].id))
    usable = [r for r, p in scored if p.connected and p.authorized]
    blocked = []
    for r, p in scored:
        if p.connected and p.authorized:
            continue
        why = "not connected" if not p.connected else "not authorized for recommended searches"
        blocked.append(Recommendation(r.provider_id, r.score, (*r.reasons, f"unavailable: {why}")))
    return RecommendationResult(intent, tuple(usable[:top_n]), tuple(blocked[:top_n]))
