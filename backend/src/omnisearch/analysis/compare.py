"""Cross-provider comparison: duplicate, unique and overlapping sources.

All figures here describe *returned* results. Relevance-weighted figures
("relevant sources") need judgments and live in ``omnisearch.benchmarks``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from omnisearch.domain.models import ProviderResponse, SearchResult

_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {"gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src"}
RRF_K = 60


def canonical_url(url: str) -> str:
    """Normalize a URL for duplicate detection only. Never shown instead of the original URL."""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    scheme = "https" if p.scheme in ("http", "https") else p.scheme
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = p.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    path = p.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = urlencode(
        sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in _TRACKING_KEYS and not k.lower().startswith(_TRACKING_PREFIXES))
    )
    return urlunsplit((scheme, netloc, path, query, ""))


@dataclass
class ProviderCoverage:
    provider: str
    result_count: int
    distinct_sources: int
    unique_sources: int  # returned by this provider only
    shared_sources: int  # also returned by at least one other provider
    domains: int
    domain_diversity: float  # distinct domains / results
    duplicate_within_provider: int
    latency_ms: int
    status: str


@dataclass
class MergedResult:
    canonical_url: str
    result: SearchResult  # first-seen provider record, preserved unmodified
    providers: list[str]
    ranks: dict[str, int]  # provider -> that provider's original rank
    consolidated_score: float  # reciprocal rank fusion; an OmniSearch ordering, NOT a provider ranking


@dataclass
class Comparison:
    providers: list[ProviderCoverage]
    merged: list[MergedResult]
    total_results: int
    distinct_sources: int
    common_sources: int  # returned by two or more providers
    duplicate_percentage: float  # duplicated entries / total entries
    overlap: dict[tuple[str, str], float] = field(default_factory=dict)  # Jaccard on canonical URLs
    failed_providers: list[str] = field(default_factory=list)


def compare_responses(responses: list[ProviderResponse]) -> Comparison:
    ok = [r for r in responses if r.ok]
    failed = [r.provider for r in responses if not r.ok]

    per_provider_urls: dict[str, list[str]] = {}
    merged: dict[str, MergedResult] = {}
    for resp in ok:
        urls: list[str] = []
        for res in resp.results:
            key = canonical_url(res.url)
            urls.append(key)
            m = merged.get(key)
            if m is None:
                m = merged[key] = MergedResult(key, res, [], {}, 0.0)
            if resp.provider not in m.providers:
                m.providers.append(resp.provider)
                m.ranks[resp.provider] = res.rank
                m.consolidated_score += 1.0 / (RRF_K + res.rank)
        per_provider_urls[resp.provider] = urls

    coverage: list[ProviderCoverage] = []
    for resp in responses:
        if not resp.ok:
            coverage.append(ProviderCoverage(resp.provider, 0, 0, 0, 0, 0, 0.0, 0, resp.metrics.latency_ms, resp.status.value))
            continue
        urls = per_provider_urls[resp.provider]
        distinct = set(urls)
        others = set().union(*(set(u) for p, u in per_provider_urls.items() if p != resp.provider)) if len(per_provider_urls) > 1 else set()
        unique = len(distinct - others)
        domains = {r.source_domain for r in resp.results if r.source_domain}
        coverage.append(
            ProviderCoverage(
                provider=resp.provider,
                result_count=len(urls),
                distinct_sources=len(distinct),
                unique_sources=unique,
                shared_sources=len(distinct & others),
                domains=len(domains),
                domain_diversity=round(len(domains) / len(urls), 4) if urls else 0.0,
                duplicate_within_provider=len(urls) - len(distinct),
                latency_ms=resp.metrics.latency_ms,
                status=resp.status.value,
            )
        )

    total = sum(len(u) for u in per_provider_urls.values())
    overlap: dict[tuple[str, str], float] = {}
    for a, b in combinations(per_provider_urls, 2):
        sa, sb = set(per_provider_urls[a]), set(per_provider_urls[b])
        union = sa | sb
        overlap[(a, b)] = round(len(sa & sb) / len(union), 4) if union else 0.0

    ordered = sorted(merged.values(), key=lambda m: (-m.consolidated_score, min(m.ranks.values())))
    return Comparison(
        providers=coverage,
        merged=ordered,
        total_results=total,
        distinct_sources=len(merged),
        common_sources=sum(1 for m in merged.values() if len(m.providers) > 1),
        duplicate_percentage=round((total - len(merged)) / total * 100, 2) if total else 0.0,
        overlap=overlap,
        failed_providers=failed,
    )
