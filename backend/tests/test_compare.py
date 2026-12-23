from omnisearch.analysis.compare import canonical_url, compare_responses
from omnisearch.domain.models import ErrorKind, ExecutionStatus, Metrics, ProviderResponse, SearchResult


def resp(provider, urls, latency=100, **kw):
    return ProviderResponse(provider=provider, query="q", metrics=Metrics(latency_ms=latency, result_count=len(urls)),
                            results=[SearchResult(title=f"t{i}", url=u, rank=i + 1) for i, u in enumerate(urls)], **kw)


def test_canonical_url_ignores_noise_but_not_meaningful_differences():
    base = canonical_url("https://example.com/a")
    assert canonical_url("http://www.Example.com/a/") == base
    assert canonical_url("https://example.com/a#section") == base
    assert canonical_url("https://example.com/a?utm_source=x&gclid=1") == base
    assert canonical_url("https://example.com:443/a") == base
    assert canonical_url("https://example.com/a?id=1") != base
    assert canonical_url("https://example.com/b") != base
    assert canonical_url("https://example.com/a?b=2&a=1") == canonical_url("https://example.com/a?a=1&b=2")


def test_unique_shared_overlap_and_duplicates():
    a = resp("brave", ["https://x.com/1", "https://y.com/2", "https://z.com/3"])
    b = resp("exa", ["https://www.x.com/1/", "https://w.com/4"])
    c = compare_responses([a, b])
    by = {p.provider: p for p in c.providers}
    assert by["brave"].unique_sources == 2 and by["brave"].shared_sources == 1
    assert by["exa"].unique_sources == 1 and by["exa"].shared_sources == 1
    assert c.total_results == 5 and c.distinct_sources == 4 and c.common_sources == 1
    assert c.duplicate_percentage == 20.0  # (5 - 4) / 5
    assert c.overlap[("brave", "exa")] == 0.25  # 1 shared / 4 in the union


def test_merged_view_keeps_provider_ranks_and_first_seen_record():
    a = resp("brave", ["https://x.com/1", "https://y.com/2"])
    b = resp("exa", ["https://y.com/2", "https://x.com/1"])
    c = compare_responses([a, b])
    m = {x.canonical_url: x for x in c.merged}
    x1 = m["https://x.com/1"]
    assert x1.providers == ["brave", "exa"] and x1.ranks == {"brave": 1, "exa": 2}
    assert x1.result.title == "t0"  # original record untouched
    assert c.merged[0].consolidated_score >= c.merged[1].consolidated_score


def test_failed_provider_is_reported_and_excluded_from_overlap():
    a = resp("brave", ["https://x.com/1"])
    bad = ProviderResponse(provider="exa", query="q", status=ExecutionStatus.ERROR, error_kind=ErrorKind.AUTH)
    c = compare_responses([a, bad])
    assert c.failed_providers == ["exa"] and c.overlap == {} and c.distinct_sources == 1
    assert {p.provider: p.status for p in c.providers}["exa"] == "error"
    only = {p.provider: p for p in c.providers}["brave"]
    assert only.unique_sources == 1 and only.shared_sources == 0


def test_domain_diversity_and_within_provider_duplicates():
    a = resp("brave", ["https://x.com/1", "https://x.com/2", "https://x.com/1/"])
    p = compare_responses([a]).providers[0]
    assert p.domains == 1 and p.domain_diversity == round(1 / 3, 4) and p.duplicate_within_provider == 1


def test_empty_inputs():
    c = compare_responses([])
    assert c.total_results == 0 and c.duplicate_percentage == 0.0 and c.merged == []
