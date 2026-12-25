import asyncio
import random

import pytest

from omnisearch.domain.models import ErrorKind, ExecutionStatus, ProviderError, SearchRequest
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.orchestration.circuit_breaker import CircuitBreaker
from omnisearch.orchestration.executor import ExecutorConfig, SearchExecutor
from omnisearch.orchestration.quota import QuotaExceeded, QuotaManager, QuotaPolicy
from omnisearch.orchestration.retry import RetryPolicy, with_retries
from omnisearch.providers.base import Credential
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.registry import ProviderRegistry
from tests.conftest import FakeTransport, json_response, load_fixture, run
from tests.mcp_fakes import FakeMcpServer, text_result

CREDS = {"brave": Credential("brave-key-12345678"), "tavily": Credential("tavily-key-12345678")}
REQ = SearchRequest(query="multi agent frameworks")
NO_SLEEP_CFG = ExecutorConfig(timeout_per_provider=2.0, retry=RetryPolicy(max_attempts=3, base_delay=0.0, max_delay=0.0))


async def _nosleep(_):
    return None


def make(routes, mcp=None, **kw):
    t = FakeTransport(routes)
    return SearchExecutor(ProviderRegistry(t, McpConfig({**SECOND_CFG, **(mcp or {})})), config=kw.pop("config", NO_SLEEP_CFG), sleep=_nosleep, **kw), t


BRAVE_OK = json_response(load_fixture("brave_web.sample.json"))
SECOND = "https://mcp.second.test/mcp"  # Tavily, reached over MCP
TAVILY_OK = FakeMcpServer(handlers={"web_search": lambda a: text_result("Title: A\nURL: https://a.example/1\n\nTitle: B\nURL: https://b.example/2\n")})
SECOND_CFG = {"tavily": McpServerConfig(id="tavily", url=SECOND, keyless=True, search_tools=("web_search",))}


def test_single_search_returns_real_adapter_response():
    ex, t = make({BraveAdapter.base_url: BRAVE_OK})
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.ok and resp.provider == "brave" and len(resp.results) == 2
    assert resp.metrics.attempts == 1 and "total_elapsed_ms" in resp.provider_data
    # selecting a provider changes the backend integration actually called
    assert [r.url for r in t.requests] == [BraveAdapter.base_url]


def test_retries_transient_failure_then_succeeds():
    ex, t = make({BraveAdapter.base_url: [json_response({"error": "x"}, 503), json_response({"error": "x"}, 500), BRAVE_OK]})
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.ok and resp.metrics.attempts == 3 and len(t.requests) == 3


def test_auth_error_is_not_retried():
    ex, t = make({BraveAdapter.base_url: json_response({"error": "bad key"}, 401)})
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.status == ExecutionStatus.ERROR and resp.error_kind == ErrorKind.AUTH
    assert len(t.requests) == 1 and resp.metrics.attempts == 1
    assert "brave-key" not in (resp.error_message or "")


def test_retries_are_bounded():
    ex, t = make({BraveAdapter.base_url: json_response({"error": "x"}, 503)})
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.status == ExecutionStatus.ERROR and len(t.requests) == 3 and resp.metrics.attempts == 3


def test_missing_key_is_skipped_not_called():
    ex, t = make({})
    resp = run(ex.execute("brave", REQ, None))
    assert resp.status == ExecutionStatus.SKIPPED and resp.error_kind == ErrorKind.NOT_CONFIGURED and t.requests == []


def test_restricted_provider_is_skipped_with_reason():
    ex, t = make({})
    resp = run(ex.execute("bing", REQ, Credential("anything-12345")))
    assert resp.status == ExecutionStatus.SKIPPED and "retired" in resp.error_message and t.requests == []


def test_unknown_provider():
    ex, _ = make({})
    resp = run(ex.execute("nope", REQ, None))
    assert resp.status == ExecutionStatus.ERROR and resp.error_kind == ErrorKind.BAD_REQUEST


def test_timeout_is_reported_and_marked_timeout():
    async def hang(_):
        await asyncio.sleep(5)

    cfg = ExecutorConfig(timeout_per_provider=0.05, retry=RetryPolicy(max_attempts=1))
    ex, _ = make({BraveAdapter.base_url: hang}, config=cfg)
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.status == ExecutionStatus.TIMEOUT and resp.error_kind == ErrorKind.TIMEOUT


def test_adapter_bug_is_contained():
    ex, _ = make({BraveAdapter.base_url: json_response({"web": {"results": ["not-a-dict"]}})})
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.status == ExecutionStatus.ERROR and resp.error_kind == ErrorKind.PARSE


# ---------------- comparison ----------------
def test_partial_failure_does_not_block_successful_provider():
    ex, _ = make({BraveAdapter.base_url: json_response({"error": "down"}, 401), SECOND: TAVILY_OK})
    out = run(ex.compare(["brave", "tavily"], REQ, CREDS))
    by = {r.provider: r for r in out}
    assert not by["brave"].ok and by["tavily"].ok and len(by["tavily"].results) == 2
    assert [r.provider for r in out] == ["brave", "tavily"]  # requested order preserved


def test_providers_run_concurrently_and_slow_one_does_not_block_fast_one():
    async def slow(_):
        await asyncio.sleep(0.3)
        return BRAVE_OK

    ex, _ = make({BraveAdapter.base_url: slow, SECOND: TAVILY_OK},
                 config=ExecutorConfig(timeout_per_provider=2.0, retry=RetryPolicy(max_attempts=1)))

    async def go():
        order, t0 = [], asyncio.get_running_loop().time()
        async for resp in ex.stream_compare(["brave", "tavily"], REQ, CREDS):
            order.append((resp.provider, asyncio.get_running_loop().time() - t0))
        return order

    order = run(go())
    assert [p for p, _ in order] == ["tavily", "brave"]  # fast provider is delivered first
    assert order[0][1] < 0.15  # not held up by the slow one
    assert order[1][1] < 0.6  # concurrent, not 0.3 + 0.3


def test_duplicate_provider_ids_execute_once():
    ex, t = make({BraveAdapter.base_url: BRAVE_OK})
    out = run(ex.compare(["brave", "brave"], REQ, CREDS))
    assert len(out) == 1 and len(t.requests) == 1


def test_cancellation_cancels_in_flight_provider_calls():
    started, cancelled = asyncio.Event(), []

    async def forever(_):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    ex, _ = make({BraveAdapter.base_url: forever}, config=ExecutorConfig(timeout_per_provider=60, retry=RetryPolicy(max_attempts=1)))

    async def go():
        task = asyncio.ensure_future(ex.compare(["brave"], REQ, CREDS))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert cancelled == [True]


# ---------------- circuit breaker ----------------
def test_circuit_opens_after_repeated_upstream_failures_then_recovers():
    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=2, reset_after=30, clock=lambda: now[0])
    routes = {BraveAdapter.base_url: [json_response({"error": "x"}, 500)]}
    ex, t = make(routes, breaker=breaker, config=ExecutorConfig(timeout_per_provider=2, retry=RetryPolicy(max_attempts=1)))
    run(ex.execute("brave", REQ, CREDS["brave"]))
    run(ex.execute("brave", REQ, CREDS["brave"]))
    calls = len(t.requests)
    resp = run(ex.execute("brave", REQ, CREDS["brave"]))
    assert resp.status == ExecutionStatus.SKIPPED and resp.error_kind == ErrorKind.CIRCUIT_OPEN
    assert len(t.requests) == calls  # failed fast, no network call

    now[0] = 31  # half-open: one probe allowed
    routes[BraveAdapter.base_url][:] = [BRAVE_OK]
    assert run(ex.execute("brave", REQ, CREDS["brave"])).ok
    assert run(ex.execute("brave", REQ, CREDS["brave"])).ok  # closed again


def test_auth_failures_do_not_trip_the_breaker():
    breaker = CircuitBreaker(failure_threshold=2)
    ex, t = make({BraveAdapter.base_url: json_response({"error": "k"}, 401)}, breaker=breaker)
    for _ in range(5):
        run(ex.execute("brave", REQ, CREDS["brave"]))
    assert len(t.requests) == 5 and not breaker.is_open("brave")


def test_failed_provider_does_not_open_breaker_for_others():
    breaker = CircuitBreaker(failure_threshold=1)
    ex, _ = make({BraveAdapter.base_url: json_response({}, 500), SECOND: TAVILY_OK}, breaker=breaker,
                 config=ExecutorConfig(timeout_per_provider=2, retry=RetryPolicy(max_attempts=1)))
    run(ex.compare(["brave", "tavily"], REQ, CREDS))
    assert breaker.is_open("brave") and not breaker.is_open("tavily")


# ---------------- retry policy ----------------
def test_retry_honours_retry_after_and_total_delay_cap():
    sleeps = []

    async def sleep(d):
        sleeps.append(d)

    calls = [0]

    async def op():
        calls[0] += 1
        raise ProviderError(ErrorKind.RATE_LIMIT, "slow down", retry_after=3.0)

    policy = RetryPolicy(max_attempts=10, base_delay=0.1, max_delay=4.0, max_total_delay=7.0)
    with pytest.raises(ProviderError):
        run(with_retries(op, policy, sleep=sleep, rng=random.Random(1)))
    assert all(s >= 3.0 for s in sleeps) and sum(sleeps) <= 7.0 and calls[0] < 10


# ---------------- quota ----------------
def test_quota_blocks_over_limit_atomically():
    now = [1000.0]
    q = QuotaManager(QuotaPolicy(max_requests_per_minute=3, max_requests_per_day=100), clock=lambda: now[0])
    q.check_and_reserve("u1", 2)
    with pytest.raises(QuotaExceeded):
        q.check_and_reserve("u1", 2)  # would exceed; nothing reserved
    q.check_and_reserve("u1", 1)  # still room for exactly one
    q.check_and_reserve("u2", 3)  # per-user isolation
    now[0] += 61
    q.check_and_reserve("u1", 3)


def test_spend_cap_and_compare_size():
    q = QuotaManager(QuotaPolicy(max_estimated_spend_per_day_usd=0.01, max_providers_per_compare=2))
    q.check_and_reserve("u", 1, projected_cost_usd=0.008)
    with pytest.raises(QuotaExceeded):
        q.check_and_reserve("u", 1, projected_cost_usd=0.008)
    with pytest.raises(QuotaExceeded):
        q.check_compare_size(3)


# ---------------- MCP providers go through the same executor guarantees ----------------
MCP_URL = "https://mcp.example.test/mcp"
KV = "Title: A\nURL: https://a.example/1\n\nTitle: B\nURL: https://b.example/2\n"


def test_mcp_provider_runs_through_the_executor_beside_a_rest_provider():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result(KV)})
    mcp = {"exa": McpServerConfig(id="exa", url=MCP_URL, keyless=True, search_tools=("web_search",))}
    ex, t = make({BraveAdapter.base_url: BRAVE_OK, MCP_URL: server}, mcp)
    out = run(ex.compare(["brave", "exa"], REQ, {"brave": CREDS["brave"]}))  # no credential at all for the keyless MCP provider
    by = {r.provider: r for r in out}
    assert by["brave"].ok and by["exa"].ok and len(by["exa"].results) == 2 and by["exa"].metrics.attempts == 1


def test_failing_mcp_server_is_retried_then_contained():
    server = FakeMcpServer()
    server.http_error = 503
    mcp = {"exa": McpServerConfig(id="exa", url=MCP_URL, keyless=True, search_tools=("web_search",))}
    ex, t = make({BraveAdapter.base_url: BRAVE_OK, MCP_URL: server}, mcp)
    out = run(ex.compare(["brave", "exa"], REQ, {"brave": CREDS["brave"]}))
    by = {r.provider: r for r in out}
    assert by["brave"].ok and by["exa"].status == ExecutionStatus.ERROR and by["exa"].error_kind == ErrorKind.UPSTREAM and by["exa"].metrics.attempts == 3


def test_unreadable_mcp_output_reaches_the_response_as_raw_text():
    server = FakeMcpServer(handlers={"web_search": lambda a: text_result("no structure here " * 30)})
    mcp = {"exa": McpServerConfig(id="exa", url=MCP_URL, keyless=True, search_tools=("web_search",))}
    ex, _ = make({MCP_URL: server}, mcp)
    resp = run(ex.execute("exa", REQ, None))
    assert resp.error_kind == ErrorKind.PARSE and resp.provider_data["raw_output"].startswith("no structure here")
