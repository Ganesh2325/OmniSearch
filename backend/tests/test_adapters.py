import pytest

from omnisearch.domain.models import Capability, ErrorKind, ProviderError, ProviderStatus, ResponseType, SearchRequest
from omnisearch.mcp.config import McpConfig
from omnisearch.providers.base import Credential
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from omnisearch.providers.tavily.adapter import TavilyAdapter
from tests.conftest import FakeTransport, json_response, load_fixture, run

KEY = Credential("secret-key-ABCDEFGH")


def _search(adapter_cls, url, payload, request=None, status=200, headers=None):
    t = FakeTransport({url: json_response(payload, status, headers)})
    adapter = adapter_cls(t)
    resp = run(adapter.search(request or SearchRequest(query="agent architecture"), KEY))
    return resp, t.requests[0]


# ---------------- Brave ----------------
def test_brave_request_and_parse():
    req = SearchRequest(query=" agent architecture ", max_results=5, page=2, freshness="week", country="us", language="EN")
    resp, sent = _search(BraveAdapter, BraveAdapter.base_url, load_fixture("brave_web.sample.json"), req,
                         headers={"X-RateLimit-Remaining": "49", "Other": "x"})
    assert sent.method == "GET"
    assert sent.headers["X-Subscription-Token"] == "secret-key-ABCDEFGH"
    assert "Authorization" not in sent.headers
    assert sent.params["q"] == "agent architecture"
    assert sent.params["count"] == 5 and sent.params["offset"] == 1
    assert sent.params["freshness"] == "pw" and sent.params["country"] == "US" and sent.params["search_lang"] == "en"

    assert resp.provider == "brave" and resp.response_type == ResponseType.RAW_SEARCH_RESULTS
    assert len(resp.results) == 2  # result without URL is dropped
    first = resp.results[0]
    assert first.title == "Building agent systems & patterns"  # markup stripped, entities decoded
    assert "<" not in first.snippet and first.snippet == "A guide to agent architecture & design."
    assert first.rank == 6  # page 2 with 5 per page
    assert first.source_domain == "www.example.com"  # provider-supplied hostname preserved
    assert first.favicon_url == "https://imgs.search.brave.com/fav.png"
    assert first.published_at == "2025-03-01T10:00:00"
    assert first.highlights == ["Extra snippet one", "Extra snippet two"]
    assert first.metadata["language"] == "en"
    assert resp.next_page == 3  # more_results_available is true
    assert resp.usage.requests == 1 and resp.usage.input_tokens is None and resp.usage.output_tokens is None
    assert resp.provider_data["rate_limit_headers"] == {"x-ratelimit-remaining": "49"}
    assert resp.metrics.result_count == 2 and resp.metrics.latency_ms >= 0


def test_brave_rejects_too_many_pages_and_results():
    adapter = BraveAdapter(FakeTransport())
    with pytest.raises(ProviderError) as e:
        run(adapter.search(SearchRequest(query="q", page=11), KEY))
    assert e.value.kind == ErrorKind.BAD_REQUEST
    with pytest.raises(ProviderError):
        run(adapter.search(SearchRequest(query="q", max_results=21), KEY))


# ---------------- Tavily ----------------
def test_tavily_request_and_parse_with_answer():
    req = SearchRequest(query="who is messi", max_results=2, include_answer=True, include_domains=("wikipedia.org",), freshness="year", country="us")
    resp, sent = _search(TavilyAdapter, TavilyAdapter.base_url, load_fixture("tavily_search.sample.json"), req)
    body = sent.json_body
    assert sent.headers["Authorization"] == "Bearer secret-key-ABCDEFGH"
    assert body["include_answer"] is True and body["include_usage"] is True
    assert body["include_domains"] == ["wikipedia.org"] and body["time_range"] == "year"
    assert body["country"] == "united states" and body["topic"] == "general"

    assert resp.response_type == ResponseType.GROUNDED_ANSWER
    assert resp.answer.generated_by == "Tavily" and "Argentine" in resp.answer.text
    assert resp.results[0].snippet == "Extracted passage about Messi."  # original text, not rewritten
    assert resp.results[0].metadata["snippet_kind"] == "provider_extracted_content"
    assert resp.usage.credits == 1.0 and resp.usage.provider_reported
    assert resp.usage.billing_unit_hint == "tavily_search_basic"
    assert resp.usage.input_tokens is None


def test_tavily_news_topic_and_no_answer_is_raw():
    payload = load_fixture("tavily_search.sample.json")
    payload["answer"] = None
    resp, sent = _search(TavilyAdapter, TavilyAdapter.base_url, payload, SearchRequest(query="x", category_hint="news", country="us"))
    assert sent.json_body["topic"] == "news" and "country" not in sent.json_body
    assert resp.response_type == ResponseType.RAW_SEARCH_RESULTS and resp.answer is None


def test_tavily_unmapped_country_is_a_clear_error():
    with pytest.raises(ProviderError) as e:
        run(TavilyAdapter(FakeTransport()).search(SearchRequest(query="q", country="ZZ"), KEY))
    assert e.value.kind == ErrorKind.BAD_REQUEST


# ---------------- cross-cutting adapter behaviour ----------------
@pytest.mark.parametrize("cls", [BraveAdapter, TavilyAdapter])
class TestErrorMapping:
    def _err(self, cls, status, payload=None, headers=None):
        t = FakeTransport({cls.base_url: json_response(payload or {"error": "boom"}, status, headers)})
        with pytest.raises(ProviderError) as e:
            run(cls(t).search(SearchRequest(query="q"), KEY))
        return e.value

    def test_auth(self, cls):
        e = self._err(cls, 401)
        assert e.kind == ErrorKind.AUTH and not e.retryable
        assert "secret-key" not in e.message

    def test_rate_limit_carries_retry_after(self, cls):
        e = self._err(cls, 429, headers={"Retry-After": "3"})
        assert e.kind == ErrorKind.RATE_LIMIT and e.retryable and e.retry_after == 3.0

    def test_server_error_is_retryable(self, cls):
        e = self._err(cls, 503)
        assert e.kind == ErrorKind.UPSTREAM and e.retryable

    def test_bad_request_not_retryable(self, cls):
        e = self._err(cls, 422)
        assert e.kind == ErrorKind.BAD_REQUEST and not e.retryable

    def test_redirect_is_not_followed_or_trusted(self, cls):
        e = self._err(cls, 302)
        assert e.kind == ErrorKind.UPSTREAM and not e.retryable

    def test_non_json_body(self, cls):
        from omnisearch.providers.base import HttpResponse
        t = FakeTransport({cls.base_url: HttpResponse(200, {}, b"<html>oops</html>")})
        with pytest.raises(ProviderError) as e:
            run(cls(t).search(SearchRequest(query="q"), KEY))
        assert e.value.kind == ErrorKind.PARSE

    def test_missing_credential(self, cls):
        with pytest.raises(ProviderError) as e:
            run(cls(FakeTransport()).search(SearchRequest(query="q"), None))
        assert e.value.kind == ErrorKind.NOT_CONFIGURED

    def test_empty_query_rejected_before_any_request(self, cls):
        t = FakeTransport()
        with pytest.raises(ProviderError) as e:
            run(cls(t).search(SearchRequest(query="   "), KEY))
        assert e.value.kind == ErrorKind.BAD_REQUEST and t.requests == []

    def test_test_connection_reports_failure_without_leaking_key(self, cls):
        t = FakeTransport({cls.base_url: json_response({"error": "bad"}, 401)})
        ok, msg = run(cls(t).test_connection(KEY))
        assert ok is False and "secret-key" not in msg

    def test_test_connection_success(self, cls):
        t = FakeTransport({cls.base_url: json_response({"results": [], "web": {"results": []}})})
        ok, _ = run(cls(t).test_connection(KEY))
        assert ok is True and t.requests[0].url == cls.base_url


def test_credential_never_reprs_secret():
    assert "secret-key-ABCDEFGH" not in repr(KEY) and "secret-key-ABCDEFGH" not in str(KEY)
    with pytest.raises(ValueError):
        Credential("   ")


# ---------------- registry / honest status ----------------
def test_registry_has_all_eleven_in_brief_order():
    reg = ProviderRegistry(FakeTransport(), McpConfig({}))
    assert reg.ids() == ["google", "bing", "yahoo", "duckduckgo", "brave", "exa", "tavily", "parallel", "firecrawl", "xai", "openai"]


def test_unavailable_providers_never_report_available_and_never_search():
    reg = ProviderRegistry(FakeTransport(), McpConfig({}))  # no MCP servers pinned
    for pid in ("google", "bing", "yahoo", "duckduckgo", "exa", "parallel", "firecrawl", "xai", "openai"):
        assert not reg.is_executable(pid)
        view = reg.status(pid, ConnectionState(has_credential=True, last_test_ok=True))  # even a "passing" test cannot fake it
        assert view.status != ProviderStatus.AVAILABLE and view.detail
        with pytest.raises(ProviderError) as e:
            run(reg.get(pid).search(SearchRequest(query="q"), KEY))
        assert e.value.kind == ErrorKind.UNSUPPORTED
        assert reg.get(pid).info.capabilities == frozenset()  # advertises nothing it cannot do
    assert reg.status("google", ConnectionState()).status == ProviderStatus.INTEGRATION_RESTRICTED
    assert reg.status("bing", ConnectionState()).status == ProviderStatus.INTEGRATION_RESTRICTED
    assert reg.status("yahoo", ConnectionState()).status == ProviderStatus.PARTNER_INTEGRATION_REQUIRED
    assert reg.status("duckduckgo", ConnectionState()).status == ProviderStatus.LIMITED_CAPABILITY
    for pid in ("exa", "parallel", "firecrawl"):
        assert reg.status(pid, ConnectionState()).status == ProviderStatus.NOT_CONFIGURED
    for pid in ("xai", "openai"):
        assert reg.status(pid, ConnectionState()).status == ProviderStatus.COMING_SOON


def test_available_requires_credential_and_successful_test():
    from omnisearch.domain.models import ErrorKind as K
    reg = ProviderRegistry(FakeTransport(), McpConfig({}))
    s = reg.status
    assert s("brave", ConnectionState()).status == ProviderStatus.API_KEY_REQUIRED
    assert s("brave", ConnectionState(has_credential=True)).status == ProviderStatus.API_KEY_REQUIRED  # saved, untested
    assert s("brave", ConnectionState(True, True)).status == ProviderStatus.AVAILABLE
    assert s("brave", ConnectionState(True, False, K.AUTH)).status == ProviderStatus.API_KEY_REQUIRED
    assert s("brave", ConnectionState(True, False, K.UPSTREAM)).status == ProviderStatus.TEMPORARILY_UNAVAILABLE


def test_declared_filters_match_adapter_behaviour():
    # The UI shows only filters in supported_filters; make sure they line up with capabilities.
    reg = ProviderRegistry(FakeTransport(), McpConfig({}))
    for a in reg.all():
        if "domains" in a.info.supported_filters:
            assert Capability.DOMAIN_FILTERING in a.info.capabilities
        if "freshness" in a.info.supported_filters:
            assert Capability.FRESHNESS_FILTERING in a.info.capabilities
        if "country" in a.info.supported_filters:
            assert Capability.REGION_FILTERING in a.info.capabilities
        if "language" in a.info.supported_filters:
            assert Capability.LANGUAGE_FILTERING in a.info.capabilities
