"""Public (hosted) mode: password, host names, spend limits, and nothing secret in the deploy files."""

import base64
import json
import threading
from pathlib import Path

import pytest

from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.telemetry import Telemetry
from omnisearch.web import server
from omnisearch.web.public import PublicConfig
from tests.conftest import FakeTransport
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result
from tests.test_web_console import Rig

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"
HOST = "search.example.com"


def basic(password):
    return "Basic " + base64.b64encode(f"anyone:{password}".encode()).decode()


class PublicRig(Rig):
    def __init__(self, **public):
        fake = FakeMcpServer(tools=[search_tool("web_search_exa")], handlers={"web_search_exa": lambda a: text_result("Title: T\\nURL: https://t.example/1\\n")})
        cfg = McpConfig({"exa": McpServerConfig(id="exa", url="https://a.example/mcp", keyless=True, search_tools=("web_search_exa",))})
        self.httpd = server.serve("127.0.0.1", 0, public=PublicConfig(hosts=(HOST,), password=PASSWORD, **public), env={"OMNISEARCH_KEY_EXA": "exa-key-123456"},
                                  mcp_config=cfg, transport=FakeTransport({"https://a.example/mcp": fake}), telemetry=Telemetry(":memory:"))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def ask(self, method, path, body=None, password=PASSWORD, host=HOST, origin=None):
        headers = {"Host": host}
        if password is not None:
            headers["Authorization"] = basic(password)
        if origin:
            headers["Origin"] = origin
        return self.call(method, path, body, headers=headers)


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    r = PublicRig(keyed_daily_limit=2)
    yield r
    r.close()


def test_everything_needs_the_password_except_the_health_check(rig):
    for path in ("/", "/app.js", "/api/providers", "/api/analytics", "/logos/exa.svg"):
        status, headers, _ = rig.ask("GET", path, password=None)
        assert status == 401 and headers["WWW-Authenticate"].startswith("Basic")
        assert rig.ask("GET", path, password="wrong-password-here")[0] == 401
        assert rig.ask("GET", path)[0] == 200
    assert rig.ask("POST", "/api/search", {"provider": "exa", "query": "q"}, password=None)[0] == 401
    status, _, body = rig.ask("GET", "/healthz", password=None, host="10.0.0.1")
    assert status == 200 and body == b"ok"


def test_only_the_configured_host_and_origin_are_served(rig):
    assert rig.ask("GET", "/", host="evil.example")[0] == 403
    assert rig.ask("POST", "/api/search", {"provider": "exa", "query": "q"}, origin=f"https://{HOST}")[0] == 200
    assert rig.ask("POST", "/api/search", {"provider": "exa", "query": "q"}, origin="https://evil.example")[0] == 403


def test_keyed_searches_are_capped_and_data_cannot_be_cleared(rig):
    codes = [rig.ask("POST", "/api/search", {"provider": "exa", "query": "q"})[0] for _ in range(3)]
    assert codes == [200, 200, 400]
    assert b"limit" in rig.ask("POST", "/api/search", {"provider": "exa", "query": "q"})[2].lower()
    assert rig.ask("POST", "/api/analytics/clear", {})[0] == 400
    assert json.loads(rig.ask("GET", "/api/providers")[2])["shared"] is True
    assert b"exa-key-123456" not in rig.ask("GET", "/api/providers")[2]


def test_an_open_or_weakly_protected_server_refuses_to_start(monkeypatch, capsys):
    assert PublicConfig.from_env({}).public is False and PublicConfig.from_env({}).problem() is None
    assert "open to anyone" in PublicConfig.from_env({"OMNISEARCH_PUBLIC_HOST": HOST}).problem()
    assert PublicConfig.from_env({"RENDER_EXTERNAL_HOSTNAME": "x.onrender.com"}).hosts == ("x.onrender.com",)
    assert "at least" in PublicConfig(hosts=(HOST,), password="short").problem()
    assert PublicConfig(hosts=(HOST,), allow_anonymous=True).problem() is None
    monkeypatch.setenv("OMNISEARCH_PUBLIC_HOST", HOST)
    monkeypatch.delenv("OMNISEARCH_ACCESS_PASSWORD", raising=False)
    monkeypatch.setattr(server, "rescue_tracked_keys", lambda: [])
    assert server.main(["--port", "0"]) == 2 and PASSWORD not in capsys.readouterr().err


@pytest.mark.parametrize("header", [None, "", "Bearer x", "Basic !!!", "Basic " + base64.b64encode(b"nocolon").decode()])
def test_malformed_sign_in_is_refused(header):
    assert PublicConfig(hosts=(HOST,), password=PASSWORD).authorized(header) is False


def test_deploy_files_hold_no_keys():
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert ignore.index("**/.env*") > ignore.index("!backend/src")  # excluded after the allow-list
    assert "COPY . " not in (ROOT / "Dockerfile").read_text()
    blueprint = (ROOT / "render.yaml").read_text()
    assert [line.strip() for line in blueprint.splitlines()].count("sync: false") == 4 and "value:" not in blueprint
