"""MCP client, result parsing, adapter, config and registry. Outputs below are hand-written to match common server
formats; they are not captured from live servers."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from omnisearch.domain.models import ErrorKind, ProviderError, ProviderStatus, SearchRequest
from omnisearch.mcp.adapter import build_arguments
from omnisearch.mcp.client import McpClient, ToolInfo
from omnisearch.mcp.config import AuthConfig, McpConfig, McpConfigError, McpServerConfig, validate_server_url
from omnisearch.mcp.parse import parse_tool_result
from omnisearch.mcp.registry import RegistryClient, parse_entry
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Credential, HttpResponse
from omnisearch.providers.exa.adapter import ExaAdapter
from omnisearch.providers.firecrawl.adapter import FirecrawlAdapter
from omnisearch.providers.parallel.adapter import ParallelAdapter
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from tests.conftest import FakeTransport, run
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result

URL = "https://mcp.example.test/mcp"
PRICING = Path(__file__).resolve().parents[1] / "config" / "pricing.json"

KV_TEXT = """Title: Multi-agent frameworks survey
URL: https://arxiv.org/abs/1
Published: 2025-02-01
Author: A. Author
Highlights: Highlight text one.
continues on a second line.

Title: Second result
URL: https://example.com/b
Text: Plain body for the second result.
"""
JSON_TEXT = json.dumps({"results": [
    {"title": "A", "url": "https://a.example/1", "description": "first <b>bold</b>", "published_date": "2025-01-01", "score": 0.5},
    {"title": "B", "url": "https://b.example/2", "excerpts": ["ex one", "ex two"]},
]})
MD_TEXT = """Here are results:

1. [Alpha page](https://alpha.example/a) - the alpha summary
2. [Beta page](https://beta.example/b)
   Beta summary on the next line
"""


def tool(name="web_search"):
    return ToolInfo(name, "", {"type": "object", "properties": {"query": {"type": "string"}, "numResults": {"type": "number"}}, "required": ["query"]})


# ---------------- client ----------------
def make_client(server, headers=None):
    return McpClient(FakeTransport({URL: server}), URL, "Fake", headers)


def test_handshake_order_headers_and_tool_call():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result("ok")})
    c = make_client(server)
    tools = run(c.ensure_ready())
    assert list(tools) == ["web_search"] and c.server_info["name"] == "fake-mcp" and c.handshake_ms is not None
    methods = [r.json_body.get("method") for r in server.requests]
    assert methods == ["initialize", "notifications/initialized", "tools/list"]
    init = server.requests[0]
    assert init.json_body["params"]["protocolVersion"] == "2025-06-18" and "Mcp-Session-Id" not in init.headers
    after = server.requests[1]
    assert after.headers["Mcp-Session-Id"] == "sess-1" and after.headers["MCP-Protocol-Version"] == "2025-06-18"
    assert run(c.call_tool("web_search", {"query": "x"}))["content"][0]["text"] == "ok"
    assert server.calls == [("web_search", {"query": "x"})]
    run(c.call_tool("web_search", {"query": "y"}))
    assert server.initializations == 1  # session reused


def test_sse_replies_are_parsed_and_server_notifications_ignored():
    server = FakeMcpServer(sse=True, handlers={"web_search": lambda a: text_result("via sse")})
    assert run(make_client(server).call_tool("web_search", {"query": "x"}))["content"][0]["text"] == "via sse"


def test_auth_header_sent_only_when_configured_and_never_in_errors():
    server = FakeMcpServer(require_header=("authorization", "Bearer sekret-key-123"))
    with pytest.raises(ProviderError) as e:
        run(make_client(server).ensure_ready())
    assert e.value.kind == ErrorKind.AUTH and "sekret" not in e.value.message
    ok = make_client(server, {"Authorization": "Bearer sekret-key-123"})
    assert run(ok.ensure_ready())


@pytest.mark.parametrize("status,kind", [(429, ErrorKind.RATE_LIMIT), (503, ErrorKind.UPSTREAM), (403, ErrorKind.AUTH), (400, ErrorKind.BAD_REQUEST)])
def test_http_errors_are_mapped(status, kind):
    server = FakeMcpServer()
    server.http_error = status
    with pytest.raises(ProviderError) as e:
        run(make_client(server).ensure_ready())
    assert e.value.kind == kind


def test_non_json_reply_is_a_parse_error():
    t = FakeTransport({URL: HttpResponse(200, {"Content-Type": "text/html"}, b"<html>nope</html>")})
    with pytest.raises(ProviderError) as e:
        run(McpClient(t, URL, "Fake").ensure_ready())
    assert e.value.kind == ErrorKind.PARSE


def test_expired_session_is_re_established_once():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result("fresh")})
    c = make_client(server)
    run(c.ensure_ready())
    server.expire_next_call = True
    assert run(c.call_tool("web_search", {"query": "x"}))["content"][0]["text"] == "fresh"
    assert server.initializations == 2


def test_jsonrpc_errors_are_mapped():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result("x")})
    c = make_client(server)
    run(c.ensure_ready())
    server.rpc_error = {"code": -32602, "message": "bad params"}
    with pytest.raises(ProviderError) as e:
        run(c.call_tool("web_search", {}))
    assert e.value.kind == ErrorKind.BAD_REQUEST and "bad params" in e.value.message


# ---------------- parsing ----------------
def test_parse_key_value_blocks():
    r = parse_tool_result(text_result(KV_TEXT), 10)
    assert [x.url for x in r] == ["https://arxiv.org/abs/1", "https://example.com/b"]
    assert r[0].title == "Multi-agent frameworks survey" and r[0].published_at == "2025-02-01"
    assert r[0].snippet == "Highlight text one. continues on a second line."
    assert r[1].snippet == "Plain body for the second result." and [x.rank for x in r] == [1, 2]


def test_parse_json_text_strips_markup_and_keeps_fields():
    r = parse_tool_result(text_result(JSON_TEXT), 10)
    assert r[0].snippet == "first bold" and r[0].published_at == "2025-01-01" and r[0].score == 0.5
    assert r[1].highlights == ["ex one", "ex two"] and r[1].snippet == "ex one"


def test_parse_structured_content_and_nested_lists():
    res = {"content": [], "structuredContent": {"data": {"web": [{"title": "T", "url": "https://t.example/x", "description": "d", "position": 3}]}}}
    r = parse_tool_result(res, 10)
    assert r[0].url == "https://t.example/x" and r[0].metadata["position"] == 3


def test_parse_markdown_links():
    r = parse_tool_result(text_result(MD_TEXT), 10)
    assert [(x.title, x.url) for x in r] == [("Alpha page", "https://alpha.example/a"), ("Beta page", "https://beta.example/b")]
    assert r[0].snippet == "the alpha summary" and r[1].snippet == "Beta summary on the next line"


def test_parse_bare_urls_with_previous_line_as_title():
    r = parse_tool_result(text_result("Some Title\nhttps://bare.example/page\n"), 10)
    assert r[0].title == "Some Title" and r[0].url == "https://bare.example/page"


def test_parse_limits_dedupes_and_truncates_long_text():
    items = [{"title": f"t{i}", "url": f"https://x.example/{i % 3}", "text": "w " * 800} for i in range(9)]
    r = parse_tool_result(text_result(json.dumps(items)), 2)
    assert len(r) == 2 and len({x.url for x in r}) == 2
    assert r[0].snippet.endswith("…") and len(r[0].snippet) <= 601 and r[0].metadata["content_chars"] > 1000


def test_hostile_markup_is_flattened():
    r = parse_tool_result(text_result(json.dumps([{"title": "<img src=x onerror=1>Hi", "url": "https://h.example", "text": "<script>alert(1)</script>body"}])), 5)
    assert "<" not in r[0].title and "<" not in r[0].snippet


def test_javascript_urls_are_not_results():
    with pytest.raises(ProviderError):
        parse_tool_result(text_result(json.dumps([{"title": "x", "url": "javascript:alert(1)"}])), 5)


def test_explicit_no_results_is_empty_not_an_error():
    assert parse_tool_result(text_result("No results found for your query."), 5) == []


def test_unreadable_output_fails_loudly_and_keeps_raw_text():
    with pytest.raises(ProviderError) as e:
        parse_tool_result(text_result("Something completely unstructured without any links " * 20), 5)
    assert e.value.kind == ErrorKind.PARSE and "unstructured" in e.value.raw


# ---------------- argument building ----------------
def test_arguments_follow_the_tools_declared_schema():
    assert build_arguments(tool(), "q", 7, {}) == {"query": "q", "numResults": 7}
    t = ToolInfo("x", "", {"properties": {"objective": {"type": "string"}, "search_queries": {"type": "array"}, "mode": {"type": "string"}}, "required": ["search_queries"]})
    assert build_arguments(t, "q", 5, {"mode": "fast", "undeclared": 1}) == {"objective": "q", "search_queries": ["q"], "mode": "fast"}
    single = ToolInfo("x", "", {"properties": {"term": {"type": "string"}}, "required": ["term"]})
    assert build_arguments(single, "q", 5, {}) == {"term": "q"}


def test_arguments_refuse_to_guess():
    with pytest.raises(ProviderError, match="no query parameter"):
        build_arguments(ToolInfo("x", "", {"properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a", "b"]}), "q", 5, {})
    with pytest.raises(ProviderError, match="requires parameters"):
        build_arguments(ToolInfo("x", "", {"properties": {"query": {"type": "string"}, "site": {"type": "string"}}, "required": ["query", "site"]}), "q", 5, {})


# ---------------- adapter ----------------
def adapter_for(cls, server, **cfg):
    sid = cls.server_id
    config = McpConfig({sid: McpServerConfig(id=sid, url=URL, keyless=cfg.pop("keyless", True), search_tools=cfg.pop("search_tools", ("web_search",)), **cfg)})
    return cls(FakeTransport({URL: server}), config)


def test_keyless_search_returns_results_and_is_priced_as_free_tier():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV_TEXT)})
    a = adapter_for(ExaAdapter, server)
    resp = run(a.search(SearchRequest(query="agent frameworks", max_results=5), None))
    assert resp.ok and resp.provider == "exa" and len(resp.results) == 2 and resp.metrics.latency_ms >= 0
    assert server.calls == [("web_search", {"query": "agent frameworks", "numResults": 5})]
    assert resp.provider_data["mcp_tool"] == "web_search" and resp.provider_data["keyless"] is True
    cost = PriceBook.from_file(PRICING).cost_of("exa", resp.usage)
    assert cost.total == Decimal(0) and cost.basis == "price_book"
    assert not [h for h in server.requests[0].headers if h.lower() in ("authorization", "x-api-key")]


def test_keyed_search_sends_header_and_leaves_cost_unpriced():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV_TEXT)}, require_header=("Authorization", "Bearer key-abcdef12"))
    a = adapter_for(ParallelAdapter, server)
    resp = run(a.search(SearchRequest(query="q"), Credential("key-abcdef12")))
    assert resp.ok and resp.provider_data["keyless"] is False
    cost = PriceBook.from_file(PRICING).cost_of("parallel", resp.usage)
    assert cost.total is None and cost.basis == "unpriced"  # billed by the provider; MCP reports no per-call cost


def test_wrong_key_is_an_auth_error_without_the_key():
    server = FakeMcpServer(require_header=("x-api-key", "right-key-12345"))
    a = adapter_for(ExaAdapter, server, auth=AuthConfig("x-api-key", ""))
    with pytest.raises(ProviderError) as e:
        run(a.search(SearchRequest(query="q"), Credential("wrong-key-99999")))
    assert e.value.kind == ErrorKind.AUTH and "wrong-key" not in e.value.message


def test_session_is_reused_across_searches_and_per_credential():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV_TEXT)})
    a = adapter_for(FirecrawlAdapter, server)
    run(a.search(SearchRequest(query="a"), None))
    run(a.search(SearchRequest(query="b"), None))
    assert server.initializations == 1 and len(server.calls) == 2


def test_missing_search_tool_lists_what_the_server_has():
    server = FakeMcpServer(tools=[search_tool("other_tool")])
    with pytest.raises(ProviderError) as e:
        run(adapter_for(ExaAdapter, server).search(SearchRequest(query="q"), None))
    assert e.value.kind == ErrorKind.NO_SEARCH_TOOL and "other_tool" in e.value.message and not e.value.retryable


@pytest.mark.parametrize("text,kind", [("Rate limit exceeded, retry later", ErrorKind.RATE_LIMIT), ("Unauthorized: invalid API key", ErrorKind.AUTH), ("boom", ErrorKind.UPSTREAM)])
def test_tool_errors_are_classified(text, kind):
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(text, is_error=True)})
    with pytest.raises(ProviderError) as e:
        run(adapter_for(ExaAdapter, server).search(SearchRequest(query="q"), None))
    assert e.value.kind == kind


def test_unparseable_output_is_an_error_not_an_empty_success():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result("gibberish " * 100)})
    with pytest.raises(ProviderError) as e:
        run(adapter_for(ExaAdapter, server).search(SearchRequest(query="q"), None))
    assert e.value.kind == ErrorKind.PARSE and e.value.raw.startswith("gibberish")


def test_mcp_providers_refuse_filters_they_cannot_apply():
    a = adapter_for(ExaAdapter, FakeMcpServer())
    for kw in ({"include_domains": ("a.com",)}, {"country": "US"}, {"language": "en"}):
        with pytest.raises(ProviderError) as e:
            run(a.search(SearchRequest(query="q", **kw), None))
        assert e.value.kind == ErrorKind.UNSUPPORTED


def test_keyed_server_without_key_is_not_configured():
    a = adapter_for(ExaAdapter, FakeMcpServer(), keyless=False)
    with pytest.raises(ProviderError) as e:
        run(a.search(SearchRequest(query="q"), None))
    assert e.value.kind == ErrorKind.NOT_CONFIGURED


def test_connection_check_reports_tools_and_failures():
    ok, msg, kind = run(adapter_for(ExaAdapter, FakeMcpServer()).check_connection(None))
    assert ok and kind is None and "keyless" in msg and "web_search" in msg
    bad = FakeMcpServer()
    bad.http_error = 503
    ok, msg, kind = run(adapter_for(ExaAdapter, bad).check_connection(None))
    assert not ok and kind == ErrorKind.UPSTREAM
    ok, msg, kind = run(adapter_for(ExaAdapter, FakeMcpServer(tools=[search_tool("zzz")])).check_connection(None))
    assert not ok and kind == ErrorKind.NO_SEARCH_TOOL


def test_unpinned_engines_are_not_searchable_and_say_why():
    reg = ProviderRegistry(FakeTransport(), McpConfig({}))
    for pid in ("google", "duckduckgo", "yahoo"):
        a = reg.get(pid)
        assert not a.executable and a.info.capabilities == frozenset()
        v = reg.status(pid, ConnectionState(has_credential=True, last_test_ok=True))
        assert v.status != ProviderStatus.AVAILABLE and "No MCP server is pinned" in v.detail
        with pytest.raises(ProviderError) as e:
            run(a.search(SearchRequest(query="q"), Credential("k" * 12)))
        assert e.value.kind == ErrorKind.UNSUPPORTED


def test_pinning_a_server_makes_a_slot_searchable():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(MD_TEXT)})
    cfg = McpConfig({"google": McpServerConfig(id="google", url=URL, keyless=False, search_tools=("web_search",))})
    reg = ProviderRegistry(FakeTransport({URL: server}), cfg)
    a = reg.get("google")
    assert a.executable and reg.status("google", ConnectionState()).status == ProviderStatus.API_KEY_REQUIRED
    resp = run(a.search(SearchRequest(query="q"), Credential("some-key-123456")))
    assert resp.ok and resp.provider == "google"


def test_keyless_status_is_never_available_before_a_real_call():
    reg = ProviderRegistry(FakeTransport(), McpConfig.load(Path(__file__).resolve().parents[1] / "config" / "mcp_servers.json"))
    for pid in ("exa", "parallel", "firecrawl"):
        assert reg.is_executable(pid)
        assert reg.status(pid, ConnectionState()).status == ProviderStatus.NOT_VERIFIED
        assert reg.status(pid, ConnectionState(False, True)).status == ProviderStatus.AVAILABLE
        assert reg.status(pid, ConnectionState(False, False, ErrorKind.UPSTREAM)).status == ProviderStatus.TEMPORARILY_UNAVAILABLE


# ---------------- config ----------------
@pytest.mark.parametrize("url", [
    "http://mcp.example.com/mcp", "https://user:pw@mcp.example.com/mcp", "https://mcp.example.com/mcp?apiKey=abc", "https://mcp.example.com/mcp?token=abc",
    "https://mcp.example.com/fc-abcdef123456/mcp", "https://10.0.0.5/mcp", "https://192.168.1.1/mcp", "https://169.254.169.254/mcp",
    "https://printer.local/mcp", "https://db.internal/mcp", "ftp://mcp.example.com/mcp", "https:///nohost", "http://127.0.0.1:9000/mcp", "http://localhost/mcp",
])
def test_unsafe_mcp_urls_are_rejected(url):
    with pytest.raises(McpConfigError):
        validate_server_url(url)


def test_loopback_needs_explicit_opt_in():
    assert validate_server_url("http://127.0.0.1:9000/mcp", allow_loopback=True)
    with pytest.raises(McpConfigError):
        validate_server_url("http://10.0.0.5/mcp", allow_loopback=True)  # opt-in covers loopback only


def test_shipped_config_is_valid_and_honest():
    cfg = McpConfig.load(Path(__file__).resolve().parents[1] / "config" / "mcp_servers.json")
    for sid in ("exa", "parallel", "firecrawl", "tavily"):
        s = cfg.get(sid)
        assert s.configured and s.keyless and s.url.startswith("https://") and s.search_tools and s.source
        assert s.verified_on is None  # nothing is claimed as verified until checked against a live server
    for sid in ("google", "duckduckgo"):
        s = cfg.get(sid)
        assert s.url.startswith("https://mcp.jojapi.com/") and s.key_env == "OMNISEARCH_KEY_JOJAPI" and not s.keyless
        assert s.third_party and s.metered and s.json_only and s.verify_by_search and s.verified_on is None
    y = cfg.get("yahoo")
    assert not y.configured and y.url == "https://yahooslurp.seoapi.com/mcp" and y.auto_select == "search_named_only" and y.third_party and y.verified_on is None


def test_pin_round_trip_writes_atomically(tmp_path):
    p = tmp_path / "mcp.json"
    p.write_text(json.dumps({"_comment": "keep", "servers": {}}))
    cfg = McpConfig.load(p)
    cfg.pin(McpServerConfig(id="duckduckgo", url="https://mcp.example.com/mcp", search_tools=("search",), registry_name="com.example/ddg"))
    again = McpConfig.load(p).get("duckduckgo")
    assert again.url == "https://mcp.example.com/mcp" and again.registry_name == "com.example/ddg" and json.loads(p.read_text())["_comment"] == "keep"
    with pytest.raises(McpConfigError):
        cfg.pin(McpServerConfig(id="x", url="http://evil.example/mcp"))
    assert not (tmp_path / "mcp.tmp").exists()


# ---------------- registry ----------------
REGISTRY_JSON = {"servers": [
    {"server": {"name": "com.example/ddg", "description": "DDG search", "version": "1.0.0", "repository": {"url": "https://github.com/example/ddg"},
                "remotes": [{"type": "streamable-http", "url": "https://mcp.example.com/mcp", "headers": [{"name": "Authorization", "isSecret": True}]}],
                "packages": [{"registryType": "npm", "identifier": "@example/ddg-mcp"}]}, "_meta": {}},
    {"server": {"name": "com.example/ddg", "description": "DDG search", "version": "0.9.0", "remotes": []}},
    {"server": {"name": "io.github.someone/local-only", "description": "x", "version": "1", "packages": [{"registryType": "pypi", "identifier": "pkg"}]}},
    {"nonsense": True},
]}


def reg_client(payload=REGISTRY_JSON, status=200):
    return RegistryClient(FakeTransport({"https://registry.modelcontextprotocol.io/v0/servers": HttpResponse(status, {}, json.dumps(payload).encode())}))


def test_registry_search_parses_remotes_and_marks_packages_informational():
    entries = run(reg_client().search("ddg"))
    by = {e.name: e for e in entries}
    assert set(by) == {"com.example/ddg", "io.github.someone/local-only"}
    e = by["com.example/ddg"]
    assert e.version == "1.0.0" and e.remotes[0].url == "https://mcp.example.com/mcp" and e.remotes[0].headers == ("Authorization",)
    assert e.packages == ("npm:@example/ddg-mcp",) and by["io.github.someone/local-only"].remotes == ()


def test_registry_request_shape_and_https_only():
    t = FakeTransport({"https://registry.modelcontextprotocol.io/v0/servers": HttpResponse(200, {}, b'{"servers": []}')})
    run(RegistryClient(t).search("duckduckgo", 5))
    assert t.requests[0].params == {"search": "duckduckgo", "limit": 5}
    with pytest.raises(ValueError):
        RegistryClient(t, "http://registry.example.com/v0/servers")


def test_verify_pin_against_registry():
    c = reg_client()
    ok = McpServerConfig(id="duckduckgo", url="https://mcp.example.com/mcp/", registry_name="com.example/ddg")
    assert run(c.verify(ok))[0] is True
    assert run(c.verify(McpServerConfig(id="d", url="https://evil.example/mcp", registry_name="com.example/ddg")))[0] is False  # URL not listed
    assert run(c.verify(McpServerConfig(id="d", url="https://mcp.example.com/mcp", registry_name="com.example/missing")))[0] is False
    assert run(c.verify(McpServerConfig(id="d", url="https://mcp.example.com/mcp")))[0] is False  # no registry name


def test_registry_errors_surface():
    with pytest.raises(ProviderError):
        run(reg_client(status=503).search("x"))
    with pytest.raises(ProviderError):
        run(reg_client(payload={"servers": "bad"}).search("x"))
    assert parse_entry({"server": {"description": "no name"}}) is None


def test_cli_pin_refuses_urls_the_registry_does_not_list_and_needs_confirmation(tmp_path, monkeypatch, capsys):
    from omnisearch import cli
    p = tmp_path / "mcp.json"
    p.write_text(json.dumps({"servers": {}}))
    monkeypatch.setattr("omnisearch.mcp.config.DEFAULT_CONFIG", p)
    monkeypatch.setattr(cli, "UrllibTransport", lambda: FakeTransport({"https://registry.modelcontextprotocol.io/v0/servers": HttpResponse(200, {}, json.dumps(REGISTRY_JSON).encode())}))
    base = ["mcp", "pin", "duckduckgo", "--registry-name", "com.example/ddg", "--search-tool", "search"]
    assert cli.main([*base, "--url", "https://evil.example/mcp", "--yes"]) == 1
    assert "not one of the registry's remotes" in capsys.readouterr().out
    assert cli.main([*base, "--url", "https://mcp.example.com/mcp"]) == 2  # no --yes: nothing written
    assert json.loads(p.read_text())["servers"] == {}
    assert cli.main([*base, "--url", "https://mcp.example.com/mcp", "--yes"]) == 0
    assert json.loads(p.read_text())["servers"]["duckduckgo"]["url"] == "https://mcp.example.com/mcp"


# ---------------- a link in a reply is not a result ----------------
@pytest.mark.parametrize("reply", [
    '{"query": "q", "results": [], "notice": "More at https://tavily.com"}',
    '{"query":"q","message":"Keyless limit reached, sign up at https://tavily.com"}',
    "Sign up for an API key at https://tavily.com",
    '{"answer": "see https://tavily.com", "status": 200}',
])
def test_a_stray_link_is_never_turned_into_a_result(reply):
    try:
        found = parse_tool_result(text_result(reply), 10)
    except ProviderError as exc:
        assert exc.kind in (ErrorKind.PARSE, ErrorKind.RATE_LIMIT, ErrorKind.AUTH, ErrorKind.UPSTREAM)
    else:
        assert found == []
