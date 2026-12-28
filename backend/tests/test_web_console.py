"""The local console over real loopback HTTP. Provider traffic goes to fake servers injected by the test only;
the product code has no demo or canned-data path."""

import http.client
import json
import threading

import pytest

from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.orchestration.executor import ExecutorConfig
from omnisearch.orchestration.retry import RetryPolicy
from omnisearch.telemetry import Telemetry
from omnisearch.web.server import serve
from tests.conftest import FakeTransport, json_response, load_fixture
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result
from tests.rest_brave import BraveAdapter

EXA, PAR, FIRE = "https://mcp.exa.test/mcp", "https://mcp.parallel.test/mcp", "https://mcp.firecrawl.test/mcp"
KV_EXA = "Title: Exa one\nURL: https://shared.example/a\nText: exa snippet\n\nTitle: Exa two\nURL: https://exa-only.example/b\n"
KV_PAR = "Title: Par one\nURL: https://www.shared.example/a/\nText: parallel excerpt\n\nTitle: Par two\nURL: https://par-only.example/c\n"


class Rig:
    """A running console plus the fakes behind it."""

    def __init__(self, env=None):
        self.exa = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV_EXA)})
        self.par = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV_PAR)})
        self.fire = FakeMcpServer(tools=[search_tool("firecrawl_search")], handlers={"firecrawl_search": lambda a: text_result("No results found.")})
        self.transport = FakeTransport({EXA: self.exa, PAR: self.par, FIRE: self.fire, BraveAdapter.base_url: json_response(load_fixture("brave_web.sample.json"))})
        cfg = McpConfig({
            "exa": McpServerConfig(id="exa", url=EXA, keyless=True, search_tools=("web_search",)),
            "parallel": McpServerConfig(id="parallel", url=PAR, keyless=True, search_tools=("web_search",)),
            "firecrawl": McpServerConfig(id="firecrawl", url=FIRE, keyless=True, search_tools=("firecrawl_search",)),
        })
        self.telemetry = Telemetry(":memory:")
        self.httpd = serve("127.0.0.1", 0, env=env if env is not None else {}, mcp_config=cfg, transport=self.transport, telemetry=self.telemetry,
                           executor_config=ExecutorConfig(timeout_per_provider=5, retry=RetryPolicy(max_attempts=3, base_delay=0, max_delay=0)))
        self.httpd.app.registry._adapters["brave"] = BraveAdapter(self.transport)  # plain-HTTP fixture
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = {"Host": f"localhost:{self.port}", **(headers or {})}
        data = raw
        if body is not None:
            data = json.dumps(body)
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        out = (r.status, dict(r.getheaders()), payload)
        conn.close()
        return out

    def j(self, method, path, body=None, **kw):
        status, _, payload = self.call(method, path, body, **kw)
        return status, json.loads(payload)

    def provider(self, pid):
        return {p["id"]: p for p in self.j("GET", "/api/providers")[1]["providers"]}[pid]


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.close()


def test_pages_have_strict_csp_and_contain_no_demo_content(rig):
    for path in ("/", "/app.js", "/app.css"):
        status, headers, body = rig.call("GET", path)
        assert status == 200 and body
        assert "script-src 'self'" in headers["Content-Security-Policy"] and headers["X-Content-Type-Options"] == "nosniff"
        text = body.decode().lower()
        assert "demo" not in text.replace("demonstrat", "") and "canned" not in text and "simulate-error" not in text, path
    assert b"innerHTML" not in rig.call("GET", "/app.js")[2]  # provider text is never parsed as HTML


def test_provider_list_is_honest_before_any_call(rig):
    status, data = rig.j("GET", "/api/providers")
    by = {p["id"]: p for p in data["providers"]}
    assert "demo" not in data and len(by) == 12
    assert by["exa"]["status"] == "not_verified" and by["exa"]["executable"]
    assert by["brave"]["status"] == "not_connected" and by["brave"]["about"]  # built, but no key
    for pid in ("google", "duckduckgo", "yahoo", "bing", "xai", "openai", "tavily"):  # this rig pins none of these
        assert by[pid]["status"] == "coming_soon" and by[pid]["capabilities"] == []
        assert not by[pid]["executable"] and by[pid]["status_detail"] == "Coming soon."
    assert all(p["status"] != "available" for p in by.values())  # nothing is Available until a real call succeeds
    raw = json.dumps(data)
    assert "secret" not in raw.lower() and "credential" not in raw.lower()


def test_real_search_returns_provider_results_and_verifies_the_provider(rig):
    status, d = rig.j("POST", "/api/search", {"provider": "exa", "query": "agent frameworks", "max_results": 5})
    assert status == 200 and d["status"] == "success" and [r["url"] for r in d["results"]] == ["https://shared.example/a", "https://exa-only.example/b"]
    assert "provider_data" not in d and d["cost"]["amount_usd"] == 0.0 and d["cost"]["basis"] == "price_book"
    assert rig.exa.calls == [("web_search", {"query": "agent frameworks", "numResults": 5})]  # the selected provider's server was called
    assert rig.par.calls == []  # and no other
    assert rig.provider("exa")["status"] == "available"  # earned by a successful call
    assert rig.provider("parallel")["status"] == "not_verified"


def test_failures_are_reported_and_mark_the_provider_unavailable(rig):
    rig.exa.http_error = 503
    _, d = rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})
    assert d["status"] == "error" and d["error_kind"] == "upstream" and d["results"] == [] and d["metrics"]["attempts"] == 3
    assert rig.provider("exa")["status"] == "temporarily_unavailable"
    rig.exa.http_error = None
    rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})
    assert rig.provider("exa")["status"] == "available"  # recovers on a real success


def test_unparseable_output_is_logged_on_the_server_and_hidden_from_the_screen(rig, capsys):
    rig.exa.handlers["web_search"] = lambda a: text_result("unstructured words " * 30)
    _, d = rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})
    assert d["status"] == "error" and d["error_kind"] == "parse" and d["results"] == []
    assert "unstructured" not in json.dumps(d) and "MCP" not in d["error_message"]
    assert "unstructured words" in capsys.readouterr().err


def test_explicitly_empty_results_are_a_real_empty_success(rig):
    _, d = rig.j("POST", "/api/search", {"provider": "firecrawl", "query": "zzzz"})
    assert d["status"] == "success" and d["results"] == []


def test_unavailable_providers_return_their_reason_and_are_not_recorded(rig):
    _, d = rig.j("POST", "/api/search", {"provider": "google", "query": "q"})  # this rig pins no Google server
    assert d["status"] == "skipped" and d["results"] == [] and d["error_message"] == "This engine is not available yet."
    assert rig.j("GET", "/api/analytics")[1]["total_requests"] == 0  # a call that never happened is not a measurement


def test_keyed_rest_provider_without_a_key_is_skipped_and_with_a_key_is_called():
    r = Rig()
    try:
        _, d = r.j("POST", "/api/search", {"provider": "brave", "query": "q"})
        assert d["status"] == "skipped" and d["error_kind"] == "not_configured" and r.transport.requests == []
    finally:
        r.close()
    r = Rig(env={"OMNISEARCH_KEY_BRAVE": "brave-key-123456789"})
    try:
        assert r.provider("brave")["status"] == "api_key_required"  # saved but untested
        _, d = r.j("POST", "/api/search", {"provider": "brave", "query": "q"})
        assert d["status"] == "success" and r.transport.requests[-1].headers["X-Subscription-Token"] == "brave-key-123456789"
        assert r.provider("brave")["status"] == "available"
        assert "brave-key-123456789" not in json.dumps(r.j("GET", "/api/providers")[1]) + json.dumps(d)
    finally:
        r.close()


def test_connection_test_updates_status_and_handles_every_case(rig):
    _, ok = rig.j("POST", "/api/providers/test", {"provider": "parallel"})
    assert ok["ok"] is True and ok["message"] == "Ready to search." and rig.provider("parallel")["status"] == "available"
    rig.par.http_error = 503
    _, bad = rig.j("POST", "/api/providers/test", {"provider": "parallel"})
    assert bad["ok"] is False and rig.provider("parallel")["status"] == "temporarily_unavailable"
    _, nokey = rig.j("POST", "/api/providers/test", {"provider": "brave"})
    assert nokey["ok"] is False and nokey["message"] == "Not connected yet."
    _, restricted = rig.j("POST", "/api/providers/test", {"provider": "google"})
    assert restricted["ok"] is False and "Coming soon" in restricted["message"]


def test_analytics_are_computed_from_real_executions_only(rig):
    assert rig.j("GET", "/api/analytics")[1]["providers"] == []  # empty until something real happens
    for _ in range(3):
        rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})
    rig.exa.http_error = 503
    rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})
    rig.j("POST", "/api/search", {"provider": "parallel", "query": "q"})
    _, a = rig.j("GET", "/api/analytics")
    by = {p["provider"]: p for p in a["providers"]}
    assert a["source"] == "live" and a["total_requests"] == 5
    exa = by["exa"]
    assert exa["requests"] == 4 and exa["success"] == 3 and exa["errors"] == 1 and exa["success_rate"] == 0.75
    assert exa["latency_ms"]["n"] == 3 and exa["latency_ms"]["p50"] is not None and exa["avg_results"] == 2.0 and exa["name"] == "Exa"
    assert exa["spend_usd"] == 0.0 and by["parallel"]["requests"] == 1
    assert a["quality_scores"] is None and "human-reviewed" in a["quality_note"]  # no invented relevance numbers
    assert rig.j("GET", "/api/analytics?days=1")[1]["total_requests"] == 5
    assert rig.j("POST", "/api/analytics/clear", {})[1] == {"ok": True}
    assert rig.j("GET", "/api/analytics")[1]["total_requests"] == 0


def test_query_text_is_not_stored(rig):
    rig.j("POST", "/api/search", {"provider": "exa", "query": "my very private question 12345"})
    rows = rig.telemetry._db.execute("SELECT * FROM executions").fetchall()
    assert rows and "private" not in json.dumps(rows)


def test_compare_runs_providers_together_and_feeds_coverage(rig):
    rig.exa.http_error = None
    _, d = rig.j("POST", "/api/compare", {"providers": ["exa", "parallel", "firecrawl"], "query": "q"})
    by = {r["provider"]: r for r in d["responses"]}
    assert all(r["status"] == "success" for r in by.values())
    c = d["comparison"]
    assert c["distinct_sources"] == 3 and c["common_sources"] == 1  # the shared URL differs only by www and a trailing slash
    _, a = rig.j("GET", "/api/analytics")
    assert a["coverage"]["compare_runs"] == 1
    share = {p["provider"]: p["unique_share"] for p in a["coverage"]["providers"]}
    assert share["exa"] == 0.5 and share["parallel"] == 0.5


def test_one_failing_provider_does_not_block_a_compare(rig):
    rig.par.http_error = 503
    _, d = rig.j("POST", "/api/compare", {"providers": ["exa", "parallel"], "query": "q"})
    by = {r["provider"]: r for r in d["responses"]}
    assert by["exa"]["status"] == "success" and by["parallel"]["status"] == "error" and d["comparison"]["failed_providers"] == ["parallel"]


def test_recommend_endpoint(rig):
    _, d = rig.j("POST", "/api/recommend", {"query": "Find recent research papers about multi-agent AI frameworks"})
    assert d["intent"]["name"] == "academic_research" and d["recommended"][0]["provider"] in ("exa", "parallel") and "never run automatically" in d["note"]
    assert not {"google", "duckduckgo", "yahoo"} & {r["provider"] for r in d["recommended"]}  # nothing unpinned is recommended


@pytest.mark.parametrize("body", [
    {"provider": "exa"}, {"provider": "exa", "query": "   "}, {"provider": "exa", "query": "x" * 501}, {"provider": "nope", "query": "q"},
    {"provider": "exa", "query": "q", "max_results": 0}, {"provider": "exa", "query": "q", "max_results": "9"}, {"provider": "exa", "query": "q", "freshness": "decade"},
])
def test_input_validation(rig, body):
    status, d = rig.j("POST", "/api/search", body)
    assert status == 400 and "error" in d


def test_compare_needs_two_providers(rig):
    assert rig.j("POST", "/api/compare", {"providers": ["exa"], "query": "q"})[0] == 400
    assert rig.j("POST", "/api/compare", {"providers": ["exa", "exa"], "query": "q"})[0] == 400


def test_dns_rebinding_and_cross_origin_are_blocked(rig):
    assert rig.call("GET", "/api/providers", headers={"Host": "evil.example"})[0] == 403
    assert rig.call("POST", "/api/search", {"provider": "exa", "query": "q"}, headers={"Origin": "http://evil.example"})[0] == 403
    assert rig.call("POST", "/api/search", {"provider": "exa", "query": "q"}, headers={"Origin": f"http://localhost:{rig.port}"})[0] == 200
    assert rig.call("POST", "/api/analytics/clear", {}, headers={"Origin": "http://evil.example"})[0] == 403


def test_post_hardening(rig):
    jh = {"Content-Type": "application/json"}
    assert rig.call("POST", "/api/search", raw="provider=exa&query=x", headers={"Content-Type": "application/x-www-form-urlencoded"})[0] == 415
    assert rig.call("POST", "/api/search", raw="not json", headers=jh)[0] == 400
    assert rig.call("POST", "/api/search", raw="[1]", headers=jh)[0] == 400
    assert rig.call("POST", "/api/search", raw="x" * 70000, headers=jh)[0] == 413
    assert rig.call("GET", "/nope")[0] == 404 and rig.call("POST", "/nope", {})[0] == 404
    assert rig.call("GET", "/../../etc/passwd")[0] == 404
    assert rig.call("GET", "/logos/..%2f..%2fserver.py")[0] == 404 and rig.call("GET", "/logos/nothing.svg")[0] == 404


def test_logos_are_served_for_every_provider(rig):
    for p in rig.j("GET", "/api/providers")[1]["providers"]:
        status, headers, body = rig.call("GET", p["logo"])
        assert status == 200 and headers["Content-Type"].startswith("image/") and body, p["id"]


def test_estimate_endpoint(rig):
    _, d = rig.j("GET", "/api/estimate?provider=brave&product=brave_search")
    assert d["1000"]["amount_usd"] == 5.0 and d["10000"]["amount_usd"] == 50.0


def test_nothing_about_keys_or_connectors_reaches_the_browser():
    rig = Rig(env={"OMNISEARCH_KEY_BRAVE": "brave-key-123456789"})
    try:
        rig.exa.handlers["web_search"] = lambda a: text_result(
            "Anonymous keyless access is unavailable. Fix: create an API key and set Authorization: Bearer YOUR_API_KEY on https://mcp.exa.test/mcp",
            is_error=True)
        seen = [rig.j("GET", "/api/providers")[1], rig.j("POST", "/api/search", {"provider": "exa", "query": "q"})[1],
                rig.j("POST", "/api/compare", {"providers": ["exa", "google"], "query": "q"})[1]["responses"],
                rig.j("POST", "/api/providers/test", {"provider": "google"})[1]]
        rig.par.http_error = 401
        seen.append(rig.j("POST", "/api/providers/test", {"provider": "parallel"})[1])
        shown = json.dumps(seen).lower()
        for word in ("mcp", "api key", "api_key_env", "bearer", "authorization", "keyless", "omnisearch_key", "brave-key", "jojapi", "server lists"):
            assert word not in shown, word
    finally:
        rig.close()


def test_share_chat_persists_and_loads_across_requests(rig):
    turns = [{"id": "t1", "query": "test query", "mode": "single", "engines": ["exa"], "runs": {"exa": {"state": "done", "data": {"provider": "exa", "status": "success", "results": []}}}}]
    st, res = rig.j("POST", "/api/chats/share", {"title": "Shared test", "turns": turns})
    assert st == 200 and res["id"] and res["path"] == f"/?share={res['id']}"
    st2, loaded = rig.j("GET", f"/api/chats/share?id={res['id']}")
    assert st2 == 200 and loaded["title"] == "Shared test" and loaded["turns"][0]["query"] == "test query"
    assert rig.j("GET", "/api/chats/share?id=deadbeef1234")[0] == 404
    assert rig.j("GET", "/api/chats/share?id=bad!")[0] == 400
