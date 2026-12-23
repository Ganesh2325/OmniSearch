"""The real stdlib transport against a local HTTP server (no external network)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from omnisearch.domain.models import ErrorKind, ProviderError, SearchRequest
from omnisearch.providers.base import Credential, HttpRequest
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.transport import UrllibTransport
from tests.conftest import run

SEEN = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, status, body, headers=None):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        SEEN.append((self.path, dict(self.headers)))
        if self.path.startswith("/slow"):
            time.sleep(1.5)
            return self._reply(200, {})
        if self.path.startswith("/redirect"):
            return self._reply(302, {}, {"Location": "/final"})
        if self.path.startswith("/limited"):
            return self._reply(429, {"message": "slow down"}, {"Retry-After": "2"})
        if self.path.startswith("/web"):
            return self._reply(200, {"web": {"results": [{"title": "T", "url": "https://e.com/1", "description": "d"}]}},
                               {"X-RateLimit-Remaining": "9"})
        self._reply(200, {"path": self.path})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        SEEN.append((self.path, json.loads(self.rfile.read(n))))
        self._reply(200, {"ok": True})


@pytest.fixture(scope="module")
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_get_with_query_params_and_headers(server):
    SEEN.clear()
    r = run(UrllibTransport().send(HttpRequest("GET", f"{server}/echo", {"X-Subscription-Token": "k"}, {"q": "a b&c", "skip": None, "n": 2}), 5))
    assert r.status == 200 and r.json() == {"path": "/echo?q=a+b%26c&n=2"}
    assert SEEN[0][1]["X-Subscription-Token"] == "k"


def test_post_json_body(server):
    SEEN.clear()
    r = run(UrllibTransport().send(HttpRequest("POST", f"{server}/p", json_body={"query": "x"}), 5))
    assert r.json() == {"ok": True} and SEEN[0] == ("/p", {"query": "x"})


def test_error_statuses_are_returned_not_raised(server):
    r = run(UrllibTransport().send(HttpRequest("GET", f"{server}/limited"), 5))
    assert r.status == 429 and r.headers["Retry-After"] == "2"


def test_redirects_are_never_followed(server):
    SEEN.clear()
    r = run(UrllibTransport().send(HttpRequest("GET", f"{server}/redirect", {"X-Subscription-Token": "k"}), 5))
    assert r.status == 302
    assert [p for p, _ in SEEN] == ["/redirect"]  # API key header was not forwarded anywhere


def test_timeout_maps_to_provider_error(server):
    with pytest.raises(Exception) as e:
        run(UrllibTransport().send(HttpRequest("GET", f"{server}/slow"), 0.3))
    assert isinstance(e.value, (ProviderError, TimeoutError))
    if isinstance(e.value, ProviderError):
        assert e.value.kind == ErrorKind.TIMEOUT


def test_connection_refused_is_a_network_error():
    with pytest.raises(ProviderError) as e:
        run(UrllibTransport().send(HttpRequest("GET", "http://127.0.0.1:1/"), 2))
    assert e.value.kind == ErrorKind.NETWORK


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x"])
def test_non_http_schemes_rejected(url):
    with pytest.raises(ProviderError) as e:
        run(UrllibTransport().send(HttpRequest("GET", url), 2))
    assert e.value.kind == ErrorKind.BAD_REQUEST


def test_brave_adapter_end_to_end_over_real_http(server):
    class Local(BraveAdapter):
        base_url = f"{server}/web"

    SEEN.clear()
    resp = run(Local(UrllibTransport()).search(SearchRequest(query="hello world", max_results=3), Credential("brave-key-12345678")))
    assert resp.results[0].title == "T" and resp.provider == "brave"
    path, headers = SEEN[0]
    assert "q=hello+world" in path and "count=3" in path
    assert headers["X-Subscription-Token"] == "brave-key-12345678"
    assert resp.provider_data["rate_limit_headers"] == {"x-ratelimit-remaining": "9"}
