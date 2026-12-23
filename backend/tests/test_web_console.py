"""The local console over real loopback HTTP, in demo mode (canned data) and live mode with no keys."""
import http.client
import json
import threading

import pytest

from omnisearch.web.server import serve


@pytest.fixture(scope="module")
def demo_server():
    httpd = serve("127.0.0.1", 0, demo=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(scope="module")
def live_server(monkeypatch_module=None):
    import os
    saved = {k: v for k, v in os.environ.items() if k.startswith("OMNISEARCH_KEY_")}
    for k in saved:
        del os.environ[k]
    httpd = serve("127.0.0.1", 0, demo=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()
    os.environ.update(saved)


def call(port, method, path, body=None, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"localhost:{port}", **(headers or {})}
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


def jcall(port, method, path, body=None, **kw):
    status, headers, payload = call(port, method, path, body, **kw)
    return status, json.loads(payload)


def test_index_and_static_assets_have_strict_csp(demo_server):
    for path in ("/", "/app.js", "/app.css"):
        status, headers, body = call(demo_server, "GET", path)
        assert status == 200 and body
        assert "script-src 'self'" in headers["Content-Security-Policy"] and headers["X-Content-Type-Options"] == "nosniff"
    assert b"innerHTML" not in call(demo_server, "GET", "/app.js")[2]  # provider text is never parsed as HTML


def test_provider_list_is_honest_in_demo_mode(demo_server):
    status, data = jcall(demo_server, "GET", "/api/providers")
    by = {p["id"]: p for p in data["providers"]}
    assert data["demo"] is True and len(by) == 11
    assert not by["google"]["executable"] and by["google"]["status"] == "integration_restricted"
    assert all(by[p]["status"] != "available" for p in by)  # demo data must never produce a Connected state
    assert by["brave"]["supported_filters"] == ["country", "freshness", "language"] and by["exa"]["supports_answer"] is False
    assert by["tavily"]["supports_answer"] is True
    raw = json.dumps(data)
    assert "demo-not-a-real-key" not in raw and "secret" not in raw.lower() and "credential" not in raw.lower()


def test_single_search_returns_flagged_demo_results_with_markup_stripped(demo_server):
    status, d = jcall(demo_server, "POST", "/api/search", {"provider": "brave", "query": "agents", "max_results": 3})
    assert status == 200 and d["status"] == "success" and d["is_demo"] is True and len(d["results"]) == 3
    assert all(r["title"].startswith("[DEMO]") and "<" not in r["title"] + (r["snippet"] or "") for r in d["results"])
    assert d["cost"]["amount_usd"] == 0.005 and d["cost"]["is_estimate"] is True


def test_compare_with_one_failing_provider(demo_server):
    status, d = jcall(demo_server, "POST", "/api/compare", {"providers": ["brave", "exa", "tavily"], "query": "agents simulate-error:exa", "max_results": 5})
    by = {r["provider"]: r for r in d["responses"]}
    assert by["exa"]["status"] == "error" and by["exa"]["error_kind"] == "upstream" and by["exa"]["metrics"]["attempts"] == 3
    assert by["brave"]["status"] == by["tavily"]["status"] == "success"
    c = d["comparison"]
    assert c["failed_providers"] == ["exa"] and c["common_sources"] >= 1 and c["distinct_sources"] < c["total_results"]
    assert by["exa"]["cost"]["basis"] == "unpriced" and by["exa"]["results"] == []  # a failed call is never shown as a priced success


def test_tavily_answer_is_labelled_and_separate(demo_server):
    _, d = jcall(demo_server, "POST", "/api/search", {"provider": "tavily", "query": "q", "include_answer": True})
    assert d["response_type"] == "grounded_answer" and d["answer"]["generated_by"] == "Tavily" and len(d["results"]) > 0


def test_restricted_provider_never_returns_results(demo_server):
    _, d = jcall(demo_server, "POST", "/api/search", {"provider": "google", "query": "q"})
    assert d["status"] == "skipped" and d["results"] == [] and "closed to new customers" in d["error_message"]


def test_connection_test_refused_in_demo_mode(demo_server):
    _, d = jcall(demo_server, "POST", "/api/providers/test", {"provider": "brave"})
    assert d["ok"] is False and "demo mode" in d["message"]


def test_recommend_endpoint(demo_server):
    _, d = jcall(demo_server, "POST", "/api/recommend", {"query": "Find recent research papers about multi-agent AI frameworks"})
    assert d["intent"]["name"] == "academic_research" and d["recommended"][0]["provider"] == "exa" and "never run automatically" in d["note"]


def test_live_mode_without_keys_reports_missing_key_not_fake_results(live_server):
    _, d = jcall(live_server, "POST", "/api/search", {"provider": "brave", "query": "q"})
    assert d["status"] == "skipped" and d["error_kind"] == "not_configured" and d["results"] == [] and d["is_demo"] is False
    _, t = jcall(live_server, "POST", "/api/providers/test", {"provider": "brave"})
    assert t["ok"] is False and "OMNISEARCH_KEY_BRAVE" in t["message"]
    _, p = jcall(live_server, "GET", "/api/providers")
    assert p["demo"] is False and all(x["has_key"] is False for x in p["providers"])


@pytest.mark.parametrize("body", [
    {"provider": "brave"}, {"provider": "brave", "query": "   "}, {"provider": "brave", "query": "x" * 501},
    {"provider": "nope", "query": "q"}, {"provider": "brave", "query": "q", "max_results": 0}, {"provider": "brave", "query": "q", "max_results": "9"},
    {"provider": "brave", "query": "q", "freshness": "decade"},
])
def test_input_validation(demo_server, body):
    status, d = jcall(demo_server, "POST", "/api/search", body)
    assert status == 400 and "error" in d


def test_compare_needs_two_providers_and_caps_size(demo_server):
    assert jcall(demo_server, "POST", "/api/compare", {"providers": ["brave"], "query": "q"})[0] == 400
    assert jcall(demo_server, "POST", "/api/compare", {"providers": ["brave", "brave"], "query": "q"})[0] == 400


def test_dns_rebinding_and_cross_origin_are_blocked(demo_server):
    assert call(demo_server, "GET", "/api/providers", headers={"Host": "evil.example"})[0] == 403
    assert call(demo_server, "POST", "/api/search", {"provider": "brave", "query": "q"}, headers={"Origin": "http://evil.example"})[0] == 403
    assert call(demo_server, "POST", "/api/search", {"provider": "brave", "query": "q"}, headers={"Origin": f"http://localhost:{demo_server}"})[0] == 200


def test_post_hardening(demo_server):
    assert call(demo_server, "POST", "/api/search", raw="provider=brave&query=x", headers={"Content-Type": "application/x-www-form-urlencoded"})[0] == 415
    assert call(demo_server, "POST", "/api/search", raw="not json", headers={"Content-Type": "application/json"})[0] == 400
    assert call(demo_server, "POST", "/api/search", raw="[1]", headers={"Content-Type": "application/json"})[0] == 400
    assert call(demo_server, "POST", "/api/search", raw="x" * 40000, headers={"Content-Type": "application/json"})[0] == 413
    assert call(demo_server, "GET", "/nope")[0] == 404 and call(demo_server, "POST", "/nope", {})[0] == 404
    assert call(demo_server, "GET", "/../../etc/passwd")[0] == 404  # static files are a fixed allow-list


def test_estimate_endpoint(demo_server):
    _, d = jcall(demo_server, "GET", "/api/estimate?provider=brave&product=brave_search")
    assert d["1000"]["amount_usd"] == 5.0 and d["10000"]["amount_usd"] == 50.0
