"""Parallel chats, recency, date filters, Deep search and the local DeepSeek client. All servers are fakes."""

import json
import threading
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from omnisearch.analysis.recency import classify, detect_window, parse_published
from omnisearch.domain.models import ErrorKind, ProviderError
from omnisearch.llm.deepseek import DeepSeek
from omnisearch.llm.expand import template_queries
from omnisearch.mcp.adapter import build_arguments
from omnisearch.mcp.client import ToolInfo
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.orchestration.executor import ExecutorConfig
from omnisearch.orchestration.retry import RetryPolicy
from omnisearch.providers.base import HttpResponse
from omnisearch.providers.registry import ProviderRegistry
from omnisearch.telemetry import Telemetry
from omnisearch.web.server import serve
from tests.conftest import FakeTransport, run
from tests.mcp_fakes import FakeMcpServer, text_result
from tests.test_web_console import EXA, Rig

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


# ---------------- recency ----------------
@pytest.mark.parametrize("query,window", [
    ("list me the latest news of the AI i need recent ones only", "month"), ("AI news today", "day"), ("what happened this week in AI", "week"),
    ("recent papers on agents", "month"), ("how does a transformer work", None),
])
def test_recency_is_detected_from_wording(query, window):
    assert detect_window(query) == window


@pytest.mark.parametrize("value,day", [
    ("2026-12-20", 20), ("2026-12-20T08:00:00.000Z", 20), ("December 20, 2026", 20), ("Dec 20 2026", 20), ("20 December 2026", 20),
    ("4 days ago", 20), ("yesterday", 23), ("Sun, 20 Dec 2026 10:00:00 GMT", 20), ("2026/12/20", 20),
])
def test_published_dates_are_read(value, day):
    assert parse_published(value, NOW).day == day


def test_undated_is_never_called_recent():
    assert parse_published("sometime", NOW) is None and parse_published(None, NOW) is None
    assert classify(None, "month", NOW) == "undated" and classify("N/A", "month", NOW) == "undated"
    assert classify("2026-12-01", "month", NOW) == "recent" and classify("2025-01-01", "month", NOW) == "older"


# ---------------- date filters and required ids ----------------
def tool(props, required=("query",)):
    return ToolInfo("web_search", "", {"type": "object", "properties": {k: v for k, v in props.items()}, "required": list(required)})


TODAY = date(2026, 12, 24)
S = {"type": "string"}


def test_only_the_tools_declared_date_filter_is_used():
    assert build_arguments(tool({"query": S, "tbs": S}), "q", 5, {}, "week", TODAY)["tbs"] == "qdr:w"
    assert build_arguments(tool({"query": S, "time_range": {"type": "string", "enum": ["day", "week"]}}), "q", 5, {}, "day", TODAY)["time_range"] == "day"
    assert build_arguments(tool({"query": S, "startPublishedDate": S}), "q", 5, {}, "month", TODAY)["startPublishedDate"] == "2026-11-23"
    assert build_arguments(tool({"query": S}), "q", 5, {}, "month", TODAY) == {"query": "q"}  # nothing invented
    news = build_arguments(tool({"query": S, "topic": {"type": "string", "enum": ["general", "news"]}}), "q", 5, {}, "week", TODAY)
    assert news["topic"] == "news"
    assert "tbs" not in build_arguments(tool({"query": S, "tbs": S}), "q", 5, {}, None, TODAY)


def test_parallel_style_tool_gets_queries_objective_window_and_session_id():
    t = tool({"objective": S, "search_queries": {"type": "array"}, "session_id": S, "model_name": S}, ("objective", "search_queries", "session_id"))
    args = build_arguments(t, "latest AI news", 10, {}, "week", TODAY)
    assert args["search_queries"] == ["latest AI news"] and args["session_id"].startswith("omnisearch-")
    assert args["objective"] == "latest AI news Only include results published after 2026-12-17."
    assert "model_name" not in args  # optional, so not sent


def test_tavily_keyless_header_is_sent_only_without_a_key():
    cfg = McpConfig.load(Path(__file__).resolve().parents[1] / "config" / "mcp_servers.json")
    server = FakeMcpServer(tools=[{"name": "tavily_search", "inputSchema": {"type": "object", "properties": {"query": S}, "required": ["query"]}}],
                           handlers={"tavily_search": lambda a: text_result("Title: T\nURL: https://t.example/1\n")})
    reg = ProviderRegistry(FakeTransport({"https://mcp.tavily.com/mcp": server}), cfg)
    from omnisearch.domain.models import SearchRequest
    from omnisearch.providers.base import Credential
    assert run(reg.get("tavily").search(SearchRequest(query="q"), None)).ok
    assert server.requests[0].headers["X-Tavily-Access-Mode"] == "keyless" and "Authorization" not in server.requests[0].headers
    server.requests.clear()
    assert run(reg.get("tavily").search(SearchRequest(query="q"), Credential("tvly-abcdefgh"))).ok
    assert "X-Tavily-Access-Mode" not in server.requests[0].headers


# ---------------- DeepSeek via Ollama ----------------
def ollama(models=("deepseek-r1:8b",), reply=None):
    async def chat(req):
        content = "<think>reasoning</think>" + json.dumps(reply)
        return HttpResponse(200, {}, json.dumps({"message": {"content": content}}).encode())

    tags = HttpResponse(200, {}, json.dumps({"models": [{"name": m} for m in models]}).encode())
    return FakeTransport({"http://127.0.0.1:11434/api/tags": tags, "http://127.0.0.1:11434/api/chat": chat})


def test_deepseek_status_expand_and_judge():
    d = DeepSeek(ollama(reply={"queries": ["AI model releases", "AI policy news", "AI model releases"]}))
    assert run(d.status())["model"] == "deepseek-r1:8b"
    assert run(d.expand("latest AI news", TODAY)) == ["AI model releases", "AI policy news"]
    j = DeepSeek(ollama(reply={"grades": {"1": 3, "2": 9}}))
    assert run(j.judge("q", [{"title": "a"}, {"title": "b"}, {"title": "c"}])) == [3, None, None]  # out of range and missing are not invented


def test_deepseek_missing_model_or_server_is_reported():
    assert run(DeepSeek(ollama(models=("llama3",))).status())["available"] is False

    async def refused(req):
        raise ProviderError(ErrorKind.NETWORK, "refused")

    state = run(DeepSeek(FakeTransport({"http://127.0.0.1:11434": refused})).status())
    assert state["available"] is False and "ollama pull" in state["detail"]


def test_deepseek_refuses_remote_hosts():
    with pytest.raises(ValueError):
        DeepSeek(FakeTransport(), base_url="http://ollama.example.com:11434")


def test_template_queries_are_dated_and_distinct():
    q = template_queries("latest AI news", TODAY)
    assert len(set(q)) == 3 and q[0] == "latest AI news December 2026"


# ---------------- web console ----------------
class DatedRig(Rig):
    def __init__(self, llm=None):
        super().__init__()
        self.close()
        text = ("Title: New\nURL: https://n.example/new\nPublished: " + date.today().isoformat() + "\n\n"
                "Title: Old\nURL: https://n.example/old\nPublished: 2020-01-01\n\nTitle: Unknown\nURL: https://n.example/unknown\n")
        self.exa = FakeMcpServer(handlers={"web_search": lambda a: text_result(text)})
        self.transport = FakeTransport({EXA: self.exa})
        cfg = McpConfig({"exa": McpServerConfig(id="exa", url=EXA, keyless=True, search_tools=("web_search",))})
        self.httpd = serve("127.0.0.1", 0, env={}, mcp_config=cfg, transport=self.transport, telemetry=Telemetry(":memory:"), llm=llm,
                           executor_config=ExecutorConfig(timeout_per_provider=5, retry=RetryPolicy(max_attempts=1)))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]


@pytest.fixture
def dated():
    r = DatedRig(llm=DeepSeek(ollama(reply={"grades": {"1": 2}})))
    yield r
    r.close()


def test_recent_wording_tags_every_result_without_dropping_any(dated):
    _, d = dated.j("POST", "/api/search", {"provider": "exa", "query": "latest AI news"})
    assert d["window"] == "month" and d["window_detected"] is True
    assert [(r["title"], r["recency"]) for r in d["results"]] == [("New", "recent"), ("Old", "older"), ("Unknown", "undated")]
    _, any_time = dated.j("POST", "/api/search", {"provider": "exa", "query": "latest AI news", "freshness": "any"})
    assert any_time["window"] is None and any_time["results"][0]["recency"] is None
    _, week = dated.j("POST", "/api/search", {"provider": "exa", "query": "agents", "freshness": "week"})
    assert week["window"] == "week" and week["window_detected"] is False and week["provider_data"]["date_filter"] == "local"


def test_related_queries_run_together_and_merge_without_duplicates(dated):
    _, d = dated.j("POST", "/api/search", {"provider": "exa", "query": "agents", "queries": ["agents news", "agents report"]})
    assert d["metrics"]["calls"] == 3 and len(d["results"]) == 3 and [r["rank"] for r in d["results"]] == [1, 2, 3]
    assert sorted(a["query"] for _, a in dated.exa.calls) == ["agents", "agents news", "agents report"]
    assert dated.j("POST", "/api/search", {"provider": "exa", "query": "q", "queries": ["a", "b", "c", "d"]})[0] == 400
    assert dated.j("POST", "/api/search", {"provider": "exa", "query": "q", "queries": [""]})[0] == 400
    assert dated.j("POST", "/api/search", {"provider": "exa", "query": "q", "compare_id": "../x"})[0] == 400


def test_judge_and_expand_endpoints(dated):
    _, d = dated.j("POST", "/api/judge", {"query": "q", "items": [{"title": "t", "snippet": "s"}]})
    assert d["grades"] == [2] and "not ground truth" in d["note"]
    assert dated.j("POST", "/api/judge", {"query": "q", "items": []})[0] == 400
    _, e = dated.j("POST", "/api/expand", {"query": "agents"})  # fake model returns no "queries": fall back, and say so
    assert len(e["queries"]) == 3 and e["source"].startswith("templates")


def test_many_parallel_searches_on_one_engine_all_succeed(dated):
    """Regression: MCP session locks belong to one event loop, and requests arrive on many threads."""
    results, errors = [], []

    def go(i):
        try:
            results.append(dated.j("POST", "/api/search", {"provider": "exa", "query": f"q{i}"})[1]["status"])
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == [] and results == ["success"] * 25 and dated.exa.initializations == 1
