"""Local key storage, leak protection, You.com over MCP and the logo download. All keys here are made up."""

import io
import json
import re
import subprocess
import time
from pathlib import Path

import pytest

from omnisearch import cli
from omnisearch.domain.models import SearchRequest
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.mcp.parse import parse_tool_result
from omnisearch.providers.base import Credential, HttpResponse
from omnisearch.providers.registry import ProviderRegistry
from omnisearch.security.envfile import load_keys, rescue_tracked_keys, save_key
from omnisearch.security.url_guard import UrlGuard
from omnisearch.telemetry import Telemetry
from omnisearch.web import server
from omnisearch.web.about import ABOUT
from omnisearch.web.logo import LogoError, fetch_logo, icon_extension, logo_url
from omnisearch.web.server import ConsoleApp
from tests.conftest import FakeTransport, run
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ROOT / "backend" / "config" / "mcp_servers.json"


# ---------------- keys ----------------
def test_env_file_round_trip_and_only_omnisearch_keys_are_read(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# c\nAWS_SECRET_ACCESS_KEY=nope\nexport OMNISEARCH_KEY_YOU='old-value'\nOMNISEARCH_KEY_EXA=\n")
    save_key("OMNISEARCH_KEY_FIRECRAWL", "fc-test-value", p)
    save_key("OMNISEARCH_KEY_YOU", "new-value", p)
    assert load_keys([p]) == {"OMNISEARCH_KEY_FIRECRAWL": "fc-test-value", "OMNISEARCH_KEY_YOU": "new-value"}
    assert "old-value" not in p.read_text() and "AWS_SECRET_ACCESS_KEY=nope" in p.read_text()
    with pytest.raises(ValueError):
        save_key("PATH", "x", p)
    with pytest.raises(ValueError):
        save_key("OMNISEARCH_KEY_YOU", "two words", p)
    with pytest.raises(ValueError):
        save_key("OMNISEARCH_KEY_YOU", "\x16", p)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig"])
def test_windows_file_encodings_are_read(tmp_path, encoding):
    p = tmp_path / ".env"
    p.write_bytes("OMNISEARCH_KEY_YOU=abc123\r\n".encode(encoding))
    assert load_keys([p]) == {"OMNISEARCH_KEY_YOU": "abc123"}


def test_environment_overrides_the_file(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    p.write_text("OMNISEARCH_KEY_YOU=from-file\nOMNISEARCH_KEY_FIRECRAWL=from-file-too\n")
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    monkeypatch.setenv("OMNISEARCH_KEY_YOU", "from-environment")
    creds = cli.load_credentials(ProviderRegistry(FakeTransport()))
    assert creds["you"].reveal() == "from-environment" and creds["firecrawl"].reveal() == "from-file-too"


def test_set_key_command_never_prints_the_key(tmp_path, monkeypatch, capsys):
    p = tmp_path / ".env"
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    monkeypatch.setattr("getpass.getpass", lambda prompt: "fc-secret-value-123")
    assert cli.main(["set-key", "firecrawl"]) == 0
    assert "fc-secret-value-123" not in capsys.readouterr().out and load_keys([p])["OMNISEARCH_KEY_FIRECRAWL"] == "fc-secret-value-123"


def test_env_files_are_ignored_by_git():
    for name in (".env", "backend/.env"):
        assert subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT).returncode == 0, name


def test_no_provider_key_is_committed():
    """The repository is public. Fail loudly if anything shaped like a real key is tracked or about to be."""
    shapes = re.compile(r"fc-[0-9a-f]{32}|ydc-sk-[0-9A-Za-z<>-]{20,}|tvly-[0-9A-Za-z]{24,}|jk_[0-9A-Za-z]{24,}|serpapi\.com/[0-9a-f]{40,}|SERPAPI[A-Z_]*=[0-9a-f]{40,}|\b[0-9a-f]{62,64}\b")
    files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    leaked = [f for f in files if (ROOT / f).is_file() and shapes.search((ROOT / f).read_text(errors="ignore"))]
    assert leaked == []


def test_an_echoed_key_is_redacted_from_connection_tests():
    key = "fc-echoed-key-123456"
    t = FakeTransport({"https://mcp.firecrawl.dev/v2/mcp": HttpResponse(401, {}, json.dumps({"error": f"bad key {key}"}).encode())})
    reg = ProviderRegistry(t, McpConfig.load(SHIPPED))
    ok, message, _ = run(reg.get("firecrawl").check_connection(Credential(key)))
    assert not ok and key not in message and "[redacted]" in message


# ---------------- You.com ----------------
TOOL = [search_tool("you-search", query_prop="query", limit_prop="count")]
REPLY = json.dumps({"results": {
    "web": [{"url": "https://w.example/1", "title": "Web one", "snippets": ["web text"]}],
    "news": [{"url": "https://n.example/1", "title": "News one", "description": "news text", "page_age": "2026-12-24T10:00:00"}],
}})


def test_you_uses_the_free_endpoint_without_a_key_and_the_keyed_one_with_it():
    free, keyed = FakeMcpServer(tools=TOOL, handlers={"you-search": lambda a: text_result(REPLY)}), None
    keyed = FakeMcpServer(tools=TOOL, handlers={"you-search": lambda a: text_result(REPLY)}, require_header=("authorization", "Bearer ydc-test-123456"))
    t = FakeTransport({"https://api.you.com/mcp/free": free, "https://api.you.com/mcp": keyed})
    a = ProviderRegistry(t, McpConfig.load(SHIPPED)).get("you")
    resp = run(a.search(SearchRequest(query="q"), None))
    assert resp.ok and {r.url for r in t.requests} == {"https://api.you.com/mcp/free"} and resp.usage.billing_unit_hint == "you_mcp_free"
    assert all("Authorization" not in r.headers for r in t.requests)
    t.requests.clear()
    resp = run(a.search(SearchRequest(query="q"), Credential("ydc-test-123456")))
    assert resp.ok and {r.url for r in t.requests} == {"https://api.you.com/mcp"} and resp.usage.billing_unit_hint == "you_mcp_keyed"


def test_web_and_news_sections_are_both_kept():
    r = parse_tool_result(text_result(REPLY), 10)
    assert [(x.url, x.metadata["section"], x.rank) for x in r] == [("https://w.example/1", "web", 1), ("https://n.example/1", "news", 2)]
    assert r[0].snippet == "web text" and r[1].published_at == "2026-12-24T10:00:00"


def test_snippets_come_from_the_text_when_structured_data_has_only_links():
    reply = {"content": [{"type": "text", "text": "Title: A\nURL: https://a.example/1\nSnippets:\n- first passage\n- second passage\n"}],
             "structuredContent": {"results": [{"url": "https://a.example/1", "title": "A"}]}}
    r = parse_tool_result(reply, 5)
    assert r[0].snippet == "first passage second passage"


# ---------------- logo ----------------
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z"/></svg>'


def guard():
    async def resolve(host, port):
        return ["10.0.0.1"] if host == "internal.example" else ["93.184.216.34"]

    return UrlGuard(resolve)


def test_logo_is_taken_from_the_brand_site_and_preferred_over_the_placeholder(tmp_path):
    (tmp_path / "you.placeholder.svg").write_bytes(SVG)
    assert logo_url("you", tmp_path) == "/logos/you.placeholder.svg"
    t = FakeTransport({"https://you.com/": HttpResponse(200, {}, b'<link rel="icon" type="image/svg+xml" href="/brand.svg">'),
                       })
    t.routes = {"https://you.com/brand.svg": HttpResponse(200, {}, SVG), **t.routes}
    assert run(fetch_logo("you", t, guard(), tmp_path)).name == "you.svg" and logo_url("you", tmp_path) == "/logos/you.svg"


@pytest.mark.parametrize("href", ["http://you.com/x.svg", "https://internal.example/x.svg", "/evil.svg"])
def test_unsafe_logo_sources_are_refused(tmp_path, href):
    routes = {"https://you.com/evil.svg": HttpResponse(200, {}, b'<svg onload="alert(1)"></svg>'),
              "https://you.com/favicon.ico": HttpResponse(404, {}, b""),
              "https://you.com/": HttpResponse(200, {}, f'<link rel="icon" href="{href}">'.encode())}
    with pytest.raises(LogoError):
        run(fetch_logo("you", FakeTransport(routes), guard(), tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_only_real_images_are_accepted():
    assert icon_extension(b"\x89PNG\r\n\x1a\nrest") == "png" and icon_extension(SVG) == "svg"
    for bad in (b"<html></html>", b"<svg><script>1</script></svg>", b'<svg><a href="javascript:x"/></svg>'):
        assert icon_extension(bad) is None


# ---------------- status survives restarts and is checked on start ----------------
def _wait(app):
    for _ in range(300):
        if not app.checking:
            return
        time.sleep(0.01)
    raise AssertionError("checks did not finish")


def _statuses(app):
    return {p["id"]: p["status"] for p in app.providers()["providers"]}


def test_engines_are_checked_on_start_without_sending_a_query():
    exa = FakeMcpServer(tools=[search_tool("web_search_exa")])
    down = FakeMcpServer()
    down.http_error = 503
    cfg = McpConfig({"exa": McpServerConfig(id="exa", url="https://a.example/mcp", keyless=True, search_tools=("web_search_exa",)),
                     "parallel": McpServerConfig(id="parallel", url="https://b.example/mcp", keyless=True, search_tools=("web_search",))})
    app = ConsoleApp(env={}, mcp_config=cfg, transport=FakeTransport({"https://a.example/mcp": exa, "https://b.example/mcp": down}), telemetry=Telemetry(":memory:"))
    try:
        assert _statuses(app)["exa"] == "not_verified"
        app.start_checks()
        _wait(app)
        assert _statuses(app)["exa"] == "available" and _statuses(app)["parallel"] == "temporarily_unavailable"
        assert exa.calls == [] and down.calls == []
    finally:
        app.runner.close()


def test_a_successful_search_is_remembered_after_restart(tmp_path):
    server = FakeMcpServer(tools=[search_tool("web_search_exa")], handlers={"web_search_exa": lambda a: text_result("Title: T\nURL: https://t.example/1\n")})
    cfg = McpConfig({"exa": McpServerConfig(id="exa", url="https://a.example/mcp", keyless=True, search_tools=("web_search_exa",))})

    def start():
        return ConsoleApp(env={}, mcp_config=cfg, transport=FakeTransport({"https://a.example/mcp": server}), telemetry=Telemetry(tmp_path / "t.db"))

    first = start()
    first.search({"provider": "exa", "query": "q"})
    first.runner.close()
    again = start()
    try:
        assert _statuses(again)["exa"] == "available"
        server.http_error = 503  # but a failing start-up check overrides the memory
        again.start_checks()
        _wait(again)
        assert _statuses(again)["exa"] == "temporarily_unavailable"
    finally:
        again.runner.close()


# ---------------- keys written the ways people write them ----------------
SK = "0123456789abcdef0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize("line", [
    f"OMNISEARCH_KEY_SERPAPI={SK}", f"SERPAPI_API_KEY={SK}", f"SERPAPI_KEY = '{SK}'", f"serpapi={SK}",
    f"OMNISEARCH_KEY_SERPAPI=https://mcp.serpapi.com/{SK}/mcp", f"https://mcp.serpapi.com/{SK}/mcp",
])
def test_the_serpapi_key_is_found_however_it_was_written(tmp_path, line):
    p = tmp_path / ".env.txt"
    p.write_text(line + "\n")
    assert load_keys([p]) == {"OMNISEARCH_KEY_SERPAPI": SK}


def test_a_commented_or_unrelated_line_is_not_a_key(tmp_path):
    p = tmp_path / ".env"
    p.write_text(f"# SERPAPI_API_KEY={SK}\nDATABASE_URL=x\nOPENAI_API_KEY=y\n")
    assert load_keys([p]) == {}


def test_a_key_typed_into_a_tracked_file_is_moved_to_env(tmp_path):
    config, example, env = tmp_path / "mcp_servers.json", tmp_path / ".env.example", tmp_path / ".env"
    config.write_text(json.dumps({"servers": {"google": {"url": f"https://mcp.serpapi.com/{SK}/mcp"}}}))
    example.write_text("# help\nOMNISEARCH_KEY_FIRECRAWL=fc-test-123456\nOMNISEARCH_KEY_YOU=\n")
    notes = rescue_tracked_keys(config, example, env)
    assert len(notes) == 2 and SK not in "".join(notes) + config.read_text()
    assert json.loads(config.read_text())["servers"]["google"]["url"] == "https://mcp.serpapi.com/mcp"
    assert example.read_text() == "# help\nOMNISEARCH_KEY_FIRECRAWL=\nOMNISEARCH_KEY_YOU=\n"
    assert load_keys([env]) == {"OMNISEARCH_KEY_SERPAPI": SK, "OMNISEARCH_KEY_FIRECRAWL": "fc-test-123456"}
    assert rescue_tracked_keys(config, example, env) == []


def test_start_up_asks_once_for_a_missing_key_and_never_prints_it(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    monkeypatch.setattr(server, "rescue_tracked_keys", lambda: [])
    said, asked = [], []
    answers = iter(["two words", f"https://mcp.serpapi.com/{SK}/mcp"])

    def ask(prompt):
        asked.append(prompt)
        return next(answers)

    server.prepare_keys(True, ask, said.append)
    assert load_keys([p]) == {"OMNISEARCH_KEY_SERPAPI": SK} and len(asked) == 2 and SK not in " ".join(said)
    server.prepare_keys(True, ask, said.append)
    assert len(asked) == 2  # already saved, so not asked again


def test_start_up_without_a_terminal_only_reports_the_missing_key(monkeypatch):
    monkeypatch.setattr(server, "rescue_tracked_keys", lambda: [])
    said = []
    server.prepare_keys(False, lambda prompt: pytest.fail("must not prompt"), said.append)
    assert "Not connected" in said[0]


def test_every_engine_has_a_description_without_connector_wording():
    ids = ProviderRegistry(FakeTransport()).ids()
    assert set(ABOUT) == set(ids)
    assert not any(re.search(r"\bMCP\b|API|\bkey\b", text) for text in ABOUT.values())


# ---------------- paste several keys at once, then check every engine ----------------
def test_import_keys_saves_each_line_keeps_other_keys_and_prints_no_value(tmp_path, monkeypatch, capsys):
    p = tmp_path / ".env"
    p.write_text("OMNISEARCH_KEY_YOU=keep-this-one\nOMNISEARCH_KEY_FIRECRAWL=old-value-000\n")
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    pasted = f"\ufeffOMNISEARCH_KEY_SERPAPI={SK}\r\nOMNISEARCH_KEY_FIRECRAWL= fc-test-654321\r\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(pasted))
    assert cli.main(["import-keys"]) == 0
    assert load_keys([p]) == {"OMNISEARCH_KEY_YOU": "keep-this-one", "OMNISEARCH_KEY_SERPAPI": SK, "OMNISEARCH_KEY_FIRECRAWL": "fc-test-654321"}
    out = capsys.readouterr().out
    assert SK not in out and "fc-test-654321" not in out and "OMNISEARCH_KEY_SERPAPI" in out


def test_import_keys_reads_hidden_lines_from_a_terminal(tmp_path, monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    lines = iter([f"OMNISEARCH_KEY_SERPAPI={SK}", "OMNISEARCH_KEY_FIRECRAWL=fc-test-654321", ""])
    p = tmp_path / ".env"
    monkeypatch.setenv("OMNISEARCH_ENV_FILE", str(p))
    monkeypatch.setattr("sys.stdin", Terminal())
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(lines))
    assert cli.main(["import-keys"]) == 0 and len(load_keys([p])) == 2
    monkeypatch.setattr("sys.stdin", io.StringIO("hello\n"))
    assert cli.main(["import-keys"]) == 1


def test_check_reports_each_engine_without_printing_keys(tmp_path, monkeypatch, capsys):
    good = FakeMcpServer(tools=[search_tool("web_search_exa")], handlers={"web_search_exa": lambda a: text_result("Title: T\nURL: https://t.example/1\n")})
    bad = FakeMcpServer(tools=[search_tool("firecrawl_search")], handlers={"firecrawl_search": lambda a: text_result("bad key fc-test-654321", is_error=True)})
    cfg = McpConfig({"exa": McpServerConfig(id="exa", url="https://a.example/mcp", keyless=True, search_tools=("web_search_exa",)),
                     "firecrawl": McpServerConfig(id="firecrawl", url="https://b.example/mcp", keyless=True, search_tools=("firecrawl_search",)),
                     "google": McpServerConfig(id="google", url="https://c.example/mcp", search_tools=("search",), key_env="OMNISEARCH_KEY_SERPAPI")})
    monkeypatch.setattr("omnisearch.mcp.config.McpConfig.load", classmethod(lambda cls, *a, **k: cfg))
    monkeypatch.setattr(cli, "UrllibTransport", lambda: FakeTransport({"https://a.example/mcp": good, "https://b.example/mcp": bad}))
    monkeypatch.setenv("OMNISEARCH_KEY_FIRECRAWL", "fc-test-654321")
    monkeypatch.delenv("OMNISEARCH_KEY_SERPAPI", raising=False)
    assert cli.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "exa         OK" in out and "firecrawl   FAILED" in out and "google      NOT CONNECTED" in out and "fc-test-654321" not in out
