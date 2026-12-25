"""SerpApi's MCP server for Google, Bing, Yahoo, DuckDuckGo and Brave. Fakes follow SerpApi's documented shapes;
the key is made up."""

import json
import os
from pathlib import Path

import pytest

from omnisearch import cli
from omnisearch.domain.models import ErrorKind, SearchRequest
from omnisearch.mcp.config import McpConfig
from omnisearch.orchestration.executor import ExecutorConfig, SearchExecutor
from omnisearch.orchestration.retry import RetryPolicy
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ProviderRegistry
from omnisearch.security.envfile import key_from_input, load_keys, save_key
from omnisearch.telemetry import Telemetry
from omnisearch.web.server import BadRequest, ConsoleApp
from tests.conftest import FakeTransport, run
from tests.mcp_fakes import FakeMcpServer, text_result

ROOT = Path(__file__).resolve().parents[1]
URL = "https://mcp.serpapi.com/mcp"
KEY = "serp-test-key-0123456789abcdef"
ENGINES = ("google", "bing", "yahoo", "duckduckgo", "brave")
TOOL = {"name": "search", "inputSchema": {"type": "object", "properties": {"params": {"type": "object"}, "mode": {"type": "string"}}}}
PAGE = {
    "search_metadata": {"google_url": "https://www.google.com/search?q=x"},
    "ads": [{"title": "Ad", "link": "https://ad.example/buy"}],
    "organic_results": [{"position": 1, "title": "First", "link": "https://a.example/1", "snippet": "one", "date": "2 days ago"},
                        {"position": 2, "title": "Second", "link": "https://b.example/2"}],
    "related_searches": [{"query": "more", "link": "https://www.google.com/search?q=more"}],
}


def server(reply=None, **kw):
    reply = reply if reply is not None else lambda a: text_result(json.dumps(PAGE))
    return FakeMcpServer(tools=[TOOL], handlers={"search": reply}, require_header=("authorization", f"Bearer {KEY}"), **kw)


def executor(fake):
    t = FakeTransport({URL: fake})
    reg = ProviderRegistry(t, McpConfig.load(ROOT / "config" / "mcp_servers.json"))
    return SearchExecutor(reg, config=ExecutorConfig(retry=RetryPolicy(max_attempts=3, base_delay=0, max_delay=0))), t


@pytest.mark.parametrize("engine,expected", [
    ("google", {"engine": "google", "q": "agents"}), ("bing", {"engine": "bing", "q": "agents"}), ("yahoo", {"engine": "yahoo", "p": "agents"}),
    ("duckduckgo", {"engine": "duckduckgo", "q": "agents"}), ("brave", {"engine": "brave", "q": "agents"}),
])
def test_each_engine_sends_its_own_parameters_and_reads_only_listings(engine, expected):
    fake = server()
    ex, t = executor(fake)
    resp = run(ex.execute(engine, SearchRequest(query="agents", max_results=10), Credential(KEY)))
    assert resp.ok, resp.error_message
    assert fake.calls == [("search", {"params": expected, "mode": "compact"})]
    assert [r.url for r in resp.results] == ["https://a.example/1", "https://b.example/2"]  # no ads, no related searches
    assert resp.results[0].published_at == "2 days ago" and resp.results[0].snippet == "one"
    assert all(r.url == URL and KEY not in r.url for r in t.requests)


def test_date_filter_uses_each_engines_own_parameter():
    for engine, param, value in (("google", "tbs", "qdr:w"), ("duckduckgo", "df", "w"), ("bing", "filters", 'ex1:"ez2"')):
        fake = server()
        run(executor(fake)[0].execute(engine, SearchRequest(query="q", freshness="week"), Credential(KEY)))
        assert fake.calls[0][1]["params"][param] == value, engine


def test_brave_falls_back_to_the_other_engine_name_when_the_first_is_unknown():
    def reply(args):
        if args["params"]["engine"] == "brave":
            return text_result("Error: Unsupported `brave` search engine.")
        return text_result(json.dumps(PAGE))

    fake = server(reply)
    resp = run(executor(fake)[0].execute("brave", SearchRequest(query="q"), Credential(KEY)))
    assert resp.ok and [a["params"]["engine"] for _, a in fake.calls] == ["brave", "brave_search"]


@pytest.mark.parametrize("reply,kind", [
    ("Error: Invalid SerpApi API key. Check your API key.", ErrorKind.AUTH),
    ('{"error": "Your account has run out of searches."}', ErrorKind.RATE_LIMIT),
    ('{"error": "Something failed upstream"}', ErrorKind.UPSTREAM),
    ("unexpected words", ErrorKind.PARSE),
])
def test_errors_are_classified_never_shown_as_results_and_not_retried(reply, kind):
    fake = server(lambda a: text_result(reply))
    resp = run(executor(fake)[0].execute("google", SearchRequest(query="q"), Credential(KEY)))
    assert resp.error_kind == kind and resp.results == [] and len(fake.calls) == 1


def test_no_listings_is_an_empty_success_and_wrapped_json_is_read():
    empty = server(lambda a: text_result('{"error": "Google hasn\'t returned any results for this query."}'))
    assert run(executor(empty)[0].execute("google", SearchRequest(query="q"), Credential(KEY))).results == []
    wrapped = server(lambda a: {"content": [], "structuredContent": {"result": json.dumps(PAGE)}})
    assert len(run(executor(wrapped)[0].execute("google", SearchRequest(query="q"), Credential(KEY))).results) == 2


def test_one_key_serves_all_five_and_without_it_nothing_is_sent():
    ex, t = executor(server())
    creds = cli.load_credentials(ProviderRegistry(FakeTransport()), {"OMNISEARCH_KEY_SERPAPI": KEY})
    assert {e for e in creds} == set(ENGINES)
    resp = run(ex.execute("google", SearchRequest(query="q"), None))
    assert resp.error_kind == ErrorKind.NOT_CONFIGURED and t.requests == []


def test_searches_are_priced_from_the_price_book():
    cost = PriceBook.from_file(ROOT / "config" / "pricing.json").estimate("yahoo", "yahoo_mcp_keyed", 1000)
    assert float(cost.total) == 25.0 and cost.is_estimate


@pytest.mark.parametrize("pasted", [KEY, f"https://mcp.serpapi.com/{KEY}/mcp", f"  https://mcp.serpapi.com/{KEY}/mcp/  "])
def test_a_pasted_connection_url_is_reduced_to_the_key(pasted):
    assert key_from_input(pasted) == KEY


def test_set_key_serpapi_saves_the_key_without_printing_it(tmp_path, monkeypatch, capsys):
    p = tmp_path / ".env"
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    monkeypatch.setattr("getpass.getpass", lambda prompt: f"https://mcp.serpapi.com/{KEY}/mcp")
    assert cli.main(["set-key", "serpapi"]) == 0
    assert load_keys([p]) == {"OMNISEARCH_KEY_SERPAPI": KEY} and KEY not in capsys.readouterr().out
    monkeypatch.setattr("getpass.getpass", lambda prompt: "https://mcp.serpapi.com/mcp")
    assert cli.main(["set-key", "serpapi"]) == 1


def test_a_dated_search_records_who_applied_the_date_filter():
    google = run(executor(server())[0].execute("google", SearchRequest(query="q", freshness="week"), Credential(KEY)))
    yahoo = run(executor(server())[0].execute("yahoo", SearchRequest(query="q", freshness="week"), Credential(KEY)))
    assert google.ok and google.provider_data["date_filter"] == "server"
    assert yahoo.ok and yahoo.provider_data["date_filter"] == "local"


# ---------------- connecting from the page ----------------
def console(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(tmp_path / ".env"))
    app = ConsoleApp(env={}, mcp_config=McpConfig.load(ROOT / "config" / "mcp_servers.json"), transport=FakeTransport({URL: fake}),
                     telemetry=Telemetry(":memory:"))
    return app


def statuses(app):
    return {p["id"]: (p["status"], p["connect"]) for p in app.providers()["providers"] if p["id"] in ENGINES}


def test_pasting_the_link_connects_all_five_at_once_and_saves_it(tmp_path, monkeypatch, capsys):
    app = console(tmp_path, monkeypatch, server())
    try:
        assert set(statuses(app).values()) == {("not_connected", True)}
        out = app.connect({"key": f"https://mcp.serpapi.com/{KEY}/mcp"})
        assert out == {"ok": True, "saved": True, "message": "Connected."}
        assert set(statuses(app).values()) == {("available", False)}
        assert load_keys([tmp_path / ".env"]) == {"OMNISEARCH_KEY_SERPAPI": KEY}
        assert app.search({"provider": "bing", "query": "agents"})["status"] == "success"
        seen = json.dumps([out, app.providers()]) + "".join(capsys.readouterr())
        assert KEY not in seen
    finally:
        app.runner.close()


def test_a_rejected_link_is_not_saved(tmp_path, monkeypatch, capsys):
    app = console(tmp_path, monkeypatch, server())
    try:
        out = app.connect({"key": "https://mcp.serpapi.com/wrong-key-000000000000/mcp"})
        assert out["ok"] is False and "not accepted" in out["message"]
        assert not (tmp_path / ".env").exists() and set(statuses(app).values()) == {("not_connected", True)}
        assert "wrong-key" not in "".join(capsys.readouterr())
        for bad in ("", "two words", "https://mcp.serpapi.com/mcp", 5, "x" * 600):
            with pytest.raises(BadRequest):
                app.connect({"key": bad})
    finally:
        app.runner.close()


def test_a_failed_test_search_keeps_the_key_and_logs_the_reason(tmp_path, monkeypatch, capsys):
    app = console(tmp_path, monkeypatch, server(lambda a: text_result("something unexpected")))
    try:
        out = app.connect({"key": KEY})
        assert out["ok"] is False and out["saved"] is True and (tmp_path / ".env").exists()
        assert set(statuses(app).values()) == {("temporarily_unavailable", False)}
        assert "something unexpected" in capsys.readouterr().err
    finally:
        app.runner.close()


def test_saving_to_a_device_file_never_changes_its_permissions():
    before = os.stat(os.devnull).st_mode
    save_key("OMNISEARCH_KEY_SERPAPI", KEY, Path(os.devnull))
    assert os.stat(os.devnull).st_mode == before
