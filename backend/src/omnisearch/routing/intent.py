"""Deterministic query-intent classification with an optional resolver for ambiguous queries.

The rule classifier handles clear cases with no model call. ``classify`` calls the optional
``AmbiguityResolver`` only when rule confidence is below ``ambiguity_threshold``, so ordinary
searches never incur an LLM call.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from typing import Protocol


class Intent(enum.StrEnum):
    GENERAL = "general_information"
    ACADEMIC = "academic_research"
    TECHNICAL_DOCS = "technical_documentation"
    PROGRAMMING = "programming"
    LATEST_NEWS = "latest_news"
    CURRENT_EVENTS = "current_events"
    MARKET_RESEARCH = "market_research"
    COMPETITOR_RESEARCH = "competitor_research"
    COMPANY_INFO = "company_information"
    PRODUCT_RESEARCH = "product_research"
    SEMANTIC_DISCOVERY = "semantic_discovery"
    WEBSITE_DISCOVERY = "website_discovery"
    WEBPAGE_EXTRACTION = "webpage_extraction"
    DATA_COLLECTION = "data_collection"


# Benchmark category used to look up historical performance for each intent.
BENCHMARK_CATEGORY = {
    Intent.GENERAL: "general", Intent.ACADEMIC: "academic", Intent.TECHNICAL_DOCS: "technical",
    Intent.PROGRAMMING: "programming", Intent.LATEST_NEWS: "news", Intent.CURRENT_EVENTS: "news",
    Intent.MARKET_RESEARCH: "business", Intent.COMPETITOR_RESEARCH: "business", Intent.COMPANY_INFO: "business",
    Intent.PRODUCT_RESEARCH: "product", Intent.SEMANTIC_DISCOVERY: "general", Intent.WEBSITE_DISCOVERY: "general",
    Intent.WEBPAGE_EXTRACTION: "general", Intent.DATA_COLLECTION: "general",
}

_RULES: list[tuple[Intent, float, re.Pattern[str]]] = [
    (Intent.WEBPAGE_EXTRACTION, 3.0, re.compile(r"\b(extract|scrape|get the (text|content)|convert .* to markdown|read this (page|url))\b|https?://\S+", re.I)),
    (Intent.DATA_COLLECTION, 2.5, re.compile(r"\b(dataset|collect data|list of all|compile a list|table of|build a database|gather .* from)\b", re.I)),
    (Intent.ACADEMIC, 3.0, re.compile(r"\b(research papers?|papers? (on|about)|arxiv|peer[- ]reviewed|literature review|scholarly|journal articles?|citations? for|study|studies|systematic review)\b", re.I)),
    (Intent.PROGRAMMING, 2.5, re.compile(r"\b(python|javascript|typescript|rust|golang|java|c\+\+|sql|regex|stack ?overflow|how (do|to) .*(code|function|library|bug|error)|exception|traceback|npm|pip install|compile error|syntax)\b", re.I)),
    (Intent.TECHNICAL_DOCS, 2.5, re.compile(r"\b(documentation|docs|api reference|sdk|changelog|release notes|specification|rfc \d+|configuration guide|migration guide)\b", re.I)),
    (Intent.LATEST_NEWS, 3.0, re.compile(r"\b(latest|breaking|today'?s?|this week|news|headlines|just announced|recent(ly)? (announced|released))\b", re.I)),
    (Intent.CURRENT_EVENTS, 2.0, re.compile(r"\b(election|war|protests?|summit|earthquake|current events|happening (now|today))\b", re.I)),
    (Intent.COMPETITOR_RESEARCH, 3.0, re.compile(r"\b(competitors?|alternatives to|vs\.?|versus|compared to|rivals?)\b", re.I)),
    (Intent.MARKET_RESEARCH, 3.0, re.compile(r"\b(market (size|share|trends?|analysis|report)|industry (report|trends?)|tam|forecast|cagr)\b", re.I)),
    (Intent.COMPANY_INFO, 2.5, re.compile(r"\b(funding|series [a-d]|headquarters|ceo of|founded by|investors? in|annual report|about the company|company profile)\b", re.I)),
    (Intent.PRODUCT_RESEARCH, 2.5, re.compile(r"\b(best .* (for|under)|review(s)?|buy|price of|cheapest|top \d+ .*(tools|products|laptops|phones))\b", re.I)),
    (Intent.WEBSITE_DISCOVERY, 2.5, re.compile(r"\b(websites? (like|similar to)|sites like|find (websites|sites|blogs)|official (site|website) (of|for)|directory of)\b", re.I)),
    (Intent.SEMANTIC_DISCOVERY, 2.0, re.compile(r"\b(similar to|like this|find (companies|startups|tools|projects) (that|which|working)|explore|related to the idea)\b", re.I)),
]

_YEAR = re.compile(r"\b(202[5-9]|203\d)\b")


@dataclass(frozen=True)
class IntentResult:
    intent: Intent
    confidence: float  # 0..1; margin-based, not a calibrated probability
    signals: tuple[str, ...]
    secondary: tuple[Intent, ...] = ()
    source: str = "rules"  # "rules" | "resolver" | "default"


class AmbiguityResolver(Protocol):
    """Optional LLM-backed disambiguation. Must return one of the candidate intents."""

    async def resolve(self, query: str, candidates: list[Intent]) -> Intent | None: ...


def classify_rules(query: str) -> IntentResult:
    q = query.strip()
    scores: dict[Intent, float] = {}
    signals: dict[Intent, list[str]] = {}
    for intent, weight, pattern in _RULES:
        matches = [m.group(0) for m in pattern.finditer(q)]
        if matches:
            scores[intent] = scores.get(intent, 0.0) + weight * min(len(matches), 2)
            signals.setdefault(intent, []).extend(x.lower() for x in matches[:3])
    if _YEAR.search(q) and Intent.LATEST_NEWS in scores:
        scores[Intent.LATEST_NEWS] += 1.0
    if not scores:
        return IntentResult(Intent.GENERAL, 0.5, (), source="default")
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = (top_score - second_score) / top_score
    confidence = round(min(0.95, 0.5 + 0.3 * min(top_score / 6, 1) + 0.25 * margin), 3)
    return IntentResult(top, confidence, tuple(signals[top]), tuple(i for i, _ in ranked[1:3]))


async def classify(query: str, resolver: AmbiguityResolver | None = None, ambiguity_threshold: float = 0.65) -> IntentResult:
    result = classify_rules(query)
    if resolver is None or result.confidence >= ambiguity_threshold:
        return result
    candidates = [result.intent, *result.secondary] or [Intent.GENERAL]
    try:
        chosen = await resolver.resolve(query, candidates)
    except Exception:  # a resolver failure must never break search
        return result
    if chosen is None:
        return result
    return IntentResult(chosen, max(result.confidence, 0.7), result.signals, result.secondary, source="resolver")
