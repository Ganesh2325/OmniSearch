"""Behaviour needed for third-party API-gateway MCP servers (JoJ API style) and the Yahoo pin. The fake follows the
gateway's documented behaviour (stateless, tools listed without a key, calls need one). Tool names are hypothetical."""

import json
from pathlib import Path

import pytest

from omnisearch import cli
from omnisearch.domain.models import ErrorKind, ExecutionStatus, ProviderError, ProviderStatus, SearchRequest
from omnisearch.mcp.adapter import build_arguments, select_tool
from omnisearch.mcp.client import ToolInfo
from omnisearch.mcp.config import AuthConfig, McpConfig, McpConfigError, McpServerConfig
from omnisearch.mcp.parse import parse_tool_result
from omnisearch.orchestration.executor import ExecutorConfig, SearchExecutor
from omnisearch.orchestration.retry import RetryPolicy
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from tests.conftest import FakeTransport, run
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result


# The gateway and Yahoo setups below were shipped earlier; they are still supported through configuration.
def _old_entry(url, **kw):
    base = dict(auth=AuthConfig(), json_only=True, verify_by_search=True, third_party=True, timeout_s=30, key_env="OMNISEARCH_KEY_JOJAPI",
                auto_select="single_query_tool", metered=True, keyless=False)
    return McpServerConfig(url=url, **{**base, **kw})


def legacy_config():
    return McpConfig({
        "google": _old_entry("https://mcp.jojapi.com/googlesearch-api", id="google"),
        "duckduckgo": _old_entry("https://mcp.jojapi.com/duckduckgo", id="duckduckgo"),
        "yahoo": _old_entry("https://yahooslurp.seoapi.com/mcp", id="yahoo", keyless=True, metered=False, key_env=None, auto_select="search_named_only"),
    })


SHIPPED = Path(__file__).resolve().parents[1] / "config" / "mcp_servers.json"
G, D, Y = "https://mcp.jojapi.com/googlesearch-api", "https://mcp.jojapi.com/duckduckgo", "https://yahooslurp.seoapi.com/mcp"
KEY = Credential("jk_test_1234567890")
ENVELOPE = json.dumps({"results": [{"title": "One", "link": "https://one.example/a", "description": "first"}, {"title": "Two", "link": "https://two.example/b"}]})


def gateway(tools=None, handler=None, **kw):
    tools = tools or [search_tool("search", query_prop="q", limit_prop="num")]
    handlers = {t["name"]: handler or (lambda a: text_result("HTTP 200\n" + ENVELOPE)) for t in tools}
    return FakeMcpServer(tools=tools, handlers=handlers, stateless=True, key_for_calls=KEY.reveal(), **kw)


def setup(routes):
    reg = ProviderRegistry(FakeTransport(routes), legacy_config())
    ex = SearchExecutor(reg, config=ExecutorConfig(timeout_per_provider=2, retry=RetryPolicy(max_attempts=3, base_delay=0, max_delay=0)))
    return reg, ex


# ---------------- end to end against the shipped config ----------------
@pytest.mark.parametrize("pid,url", [("google", G), ("duckduckgo", D)])
def test_stateless_gateway_search_with_key(pid, url):
    server = gateway()
    _, ex = setup({url: server})
    resp = run(ex.execute(pid, SearchRequest(query="agent frameworks", max_results=5), KEY))
    assert resp.ok, resp.error_message
    assert [r.url for r in resp.results] == ["https://one.example/a", "https://two.example/b"] and resp.results[0].snippet == "first"
    assert server.calls == [("search", {"q": "agent frameworks", "num": 5})]
    assert all("Mcp-Session-Id" not in r.headers for r in server.requests)
    assert resp.provider_data["third_party"] is True and resp.provider_data["mcp_host"] == "mcp.jojapi.com"


def test_wrong_key_is_an_auth_error_and_the_signup_text_never_becomes_a_result():
    _, ex = setup({G: gateway()})
    resp = run(ex.execute("google", SearchRequest(query="q"), Credential("jk_wrong_000000000")))
    assert resp.error_kind == ErrorKind.AUTH and resp.results == [] and "jk_wrong" not in resp.error_message
    assert resp.usage.requests == 0


def test_no_key_means_no_request_at_all():
    server = gateway()
    _, ex = setup({G: server})
    resp = run(ex.execute("google", SearchRequest(query="q"), None))
    assert resp.status == ExecutionStatus.SKIPPED and "OMNISEARCH_KEY_JOJAPI" in resp.error_message and server.requests == []


def test_metered_calls_are_never_retried_automatically():
    server = gateway(handler=lambda a: text_result("upstream exploded", is_error=True))
    _, ex = setup({G: server})
    resp = run(ex.execute("google", SearchRequest(query="q"), KEY))
    assert resp.error_kind == ErrorKind.UPSTREAM and len(server.calls) == 1 and resp.metrics.attempts == 1


def test_one_shared_key_covers_both_gateway_engines_and_can_be_overridden():
    reg, _ = setup({})
    creds = cli.load_credentials(reg, {"OMNISEARCH_KEY_JOJAPI": "jk_shared_123456", "OMNISEARCH_KEY_DUCKDUCKGO": "jk_own_123456789"})
    assert creds["google"].reveal() == "jk_shared_123456" and creds["duckduckgo"].reveal() == "jk_own_123456789"
    assert "exa" not in creds and "yahoo" not in creds


def test_status_needs_a_successful_search_not_just_a_tool_list():
    server = gateway()
    reg, _ = setup({G: server})
    assert reg.status("google", ConnectionState()).status == ProviderStatus.API_KEY_REQUIRED
    assert "OMNISEARCH_KEY_JOJAPI" in reg.status("google", ConnectionState()).detail
    view = reg.status("google", ConnectionState(has_credential=True))
    assert view.status == ProviderStatus.NOT_VERIFIED and "first search" in view.detail
    ok, message, _ = run(reg.get("google").check_connection(Credential("jk_wrong_000000000")))
    assert ok and "run a search to verify" in message and server.calls == []  # testing costs nothing


# ---------------- Yahoo pin ----------------
def test_yahoo_ip_checker_never_receives_the_query():
    server = FakeMcpServer(tools=[{"name": "check_ip", "inputSchema": {"type": "object", "properties": {"ip": {"type": "string"}}, "required": ["ip"]}}])
    reg, ex = setup({Y: server})
    resp = run(ex.execute("yahoo", SearchRequest(query="very private question"), None))
    assert resp.status == ExecutionStatus.SKIPPED and resp.error_kind == ErrorKind.NO_SEARCH_TOOL and "check_ip" in resp.error_message
    assert server.calls == [] and "very private question" not in json.dumps([r.json_body for r in server.requests])
    assert reg.status("yahoo", ConnectionState(False, False, ErrorKind.NO_SEARCH_TOOL)).status == ProviderStatus.LIMITED_CAPABILITY


def test_yahoo_would_work_if_the_server_really_had_a_search_tool():
    server = FakeMcpServer(tools=[search_tool("yahoo_search")], handlers={"yahoo_search": lambda a: text_result(ENVELOPE)})
    reg, ex = setup({Y: server})
    resp = run(ex.execute("yahoo", SearchRequest(query="q"), None))
    assert resp.ok and len(resp.results) == 2
    assert reg.get("yahoo").info.capabilities  # learned from a real success


# ---------------- tool selection ----------------
def tools(*names, prop="q"):
    return {n: ToolInfo(n, "", {"type": "object", "properties": {prop: {"type": "string"}}}) for n in names}


def test_auto_selection_only_when_unambiguous():
    assert select_tool(tools("search", "image_search", "news_search", "autocomplete"), (), "single_query_tool").name == "search"
    assert select_tool(tools("get_results", "get_images"), (), "single_query_tool").name == "get_results"
    assert select_tool(tools("search", "search_v2"), (), "single_query_tool") is None
    assert select_tool(tools("lookup", "other"), (), "single_query_tool") is None
    assert select_tool(tools("search_v2", "search"), ("search_v2",), "single_query_tool").name == "search_v2"  # explicit wins
    assert select_tool(tools("check"), (), "search_named_only") is None
    assert select_tool(tools("search"), (), "none") is None
    assert select_tool(tools("search", prop="ip"), (), "search_named_only") is None  # no query parameter


def test_arguments_for_nested_and_defaulted_schemas():
    nested = ToolInfo("s", "", {"properties": {"query": {"type": "object", "properties": {"q": {"type": "string"}, "limit": {"type": "string"}}, "required": ["q"]}}, "required": ["query"]})
    assert build_arguments(nested, "hello", 5, {}) == {"query": {"q": "hello", "limit": "5"}}
    defaulted = ToolInfo("s", "", {"properties": {"q": {"type": "string"}, "region": {"type": "string", "default": "wt-wt"}}, "required": ["q", "region"]})
    assert build_arguments(defaulted, "hello", 5, {}) == {"q": "hello", "region": "wt-wt"}


# ---------------- strict parsing ----------------
@pytest.mark.parametrize("text,kind", [
    ('{"error": "Invalid API key", "docs": "https://docs.example/keys"}', ErrorKind.AUTH),
    ('{"success": false, "message": "Rate limit exceeded"}', ErrorKind.RATE_LIMIT),
    ('HTTP 500 {"status": "error", "message": "backend failed"}', ErrorKind.UPSTREAM),
    ("Please sign up at https://jojapi.com to get an API key", ErrorKind.AUTH),
    ("[Home](https://jojapi.com) welcome", ErrorKind.PARSE),
])
def test_json_only_never_turns_messages_into_results(text, kind):
    with pytest.raises(ProviderError) as e:
        parse_tool_result(text_result(text), 5, json_only=True)
    assert e.value.kind == kind


def test_json_only_reads_results_and_real_empties():
    assert [r.url for r in parse_tool_result(text_result(ENVELOPE), 5, json_only=True)] == ["https://one.example/a", "https://two.example/b"]
    assert parse_tool_result(text_result('{"message": "success", "results": []}'), 5, json_only=True) == []
    wrapped = {"content": [], "structuredContent": {"status": 200, "body": {"organic_results": [{"title": "T", "url": "https://t.example"}]}}}
    assert parse_tool_result(wrapped, 5, json_only=True)[0].url == "https://t.example"


# ---------------- config and CLI ----------------
def test_config_cannot_send_arbitrary_environment_variables(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"servers": {"google": {"url": "https://mcp.example.com/x", "key_env": "AWS_SECRET_ACCESS_KEY"}}}))
    with pytest.raises(McpConfigError):
        McpConfig.load(p)


def test_set_tool_updates_the_pin_and_keeps_its_safety_flags(tmp_path, monkeypatch):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"servers": {"google": {"url": "https://mcp.jojapi.com/googlesearch-api", "key_env": "OMNISEARCH_KEY_JOJAPI",
                                                    "json_only": True, "metered": True, "third_party": True, "timeout_s": 30}}}))
    monkeypatch.setattr("omnisearch.mcp.config.DEFAULT_CONFIG", p)
    assert cli.main(["mcp", "set-tool", "google", "search_v2"]) == 0
    s = McpConfig.load(p).get("google")
    assert s.search_tools == ("search_v2",) and s.json_only and s.metered and s.third_party and s.key_env == "OMNISEARCH_KEY_JOJAPI" and s.timeout_s == 30
    assert cli.main(["mcp", "set-tool", "bing", "x"]) == 1


@pytest.mark.parametrize("text,is_error", [("bad key jk_test_1234567890 supplied", True), ("nothing useful, key jk_test_1234567890 " * 30, False)])
def test_an_echoed_key_is_redacted(text, is_error):
    server = FakeMcpServer(tools=[search_tool("search", query_prop="q")], handlers={"search": lambda a: text_result(text, is_error=is_error)}, stateless=True)
    _, ex = setup({G: server})
    resp = run(ex.execute("google", SearchRequest(query="q"), KEY))
    assert not resp.ok and KEY.reveal() not in json.dumps([resp.error_message, resp.provider_data])
