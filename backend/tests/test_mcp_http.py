"""The real stdlib transport talking MCP to a real HTTP server (loopback only)."""
import threading

import pytest

from omnisearch.domain.models import ErrorKind, ProviderError, SearchRequest
from omnisearch.mcp.client import McpClient
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.providers.base import Credential
from omnisearch.providers.exa.adapter import ExaAdapter
from omnisearch.providers.parallel.adapter import ParallelAdapter
from omnisearch.providers.transport import UrllibTransport
from tests.conftest import run
from tests.e2e.fake_mcp_http import make_http_server, make_servers


@pytest.fixture(scope="module")
def srv():
    servers = make_servers()
    httpd = make_http_server(servers)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", servers
    httpd.shutdown()


def cfg(base, sid, path, tools, **kw):
    return McpConfig({sid: McpServerConfig(id=sid, url=base + path, keyless=True, search_tools=tools, **kw)})


def test_json_replies_and_empty_202_over_real_http(srv):
    base, servers = srv
    a = ExaAdapter(UrllibTransport(), cfg(base, "exa", "/exa", ("web_search_exa",)))
    resp = run(a.search(SearchRequest(query="agent frameworks", max_results=3), None))
    assert resp.ok and [r.url for r in resp.results][0] == "https://arxiv.org/abs/2501.00001" and len(resp.results) == 3
    assert servers["/exa"].initializations >= 1
    assert resp.results[1].title == "Building reliable agents" and "<" not in (resp.results[1].snippet or "")  # markup flattened


def test_sse_replies_over_real_http(srv):
    base, _ = srv
    a = ParallelAdapter(UrllibTransport(), cfg(base, "parallel", "/parallel", ("web_search",)))
    resp = run(a.search(SearchRequest(query="agent frameworks"), None))
    assert resp.ok and [r.url for r in resp.results] == ["https://docs.example.org/agents", "https://patterns.example.net/orchestration"]


def test_unknown_path_and_connection_refused_are_errors(srv):
    base, _ = srv
    with pytest.raises(ProviderError) as e:
        run(McpClient(UrllibTransport(), base + "/missing", "X").ensure_ready())
    assert e.value.kind == ErrorKind.BAD_REQUEST
    with pytest.raises(ProviderError) as e:
        run(McpClient(UrllibTransport(), "http://127.0.0.1:1/mcp", "X", timeout=2).ensure_ready())
    assert e.value.kind == ErrorKind.NETWORK


def test_key_is_sent_as_a_header_over_real_http(srv):
    base, servers = srv
    servers["/exa"].require_header = ("x-api-key", "k-123456789")
    try:
        c = McpConfig({"exa": McpServerConfig(id="exa", url=base + "/exa", keyless=True, search_tools=("web_search_exa",))})
        from omnisearch.mcp.config import AuthConfig
        c.pin(McpServerConfig(id="exa", url=base + "/exa", keyless=True, search_tools=("web_search_exa",), auth=AuthConfig("x-api-key", "")), allow_loopback=True)
        a = ExaAdapter(UrllibTransport(), c)
        with pytest.raises(ProviderError) as e:
            run(a.search(SearchRequest(query="q"), None))
        assert e.value.kind == ErrorKind.AUTH
        assert run(a.search(SearchRequest(query="q"), Credential("k-123456789"))).ok
    finally:
        servers["/exa"].require_header = None
