"""Search execution: single-provider and concurrent multi-provider.

Guarantees:
* one provider's failure never raises into the caller or affects the others;
* each provider has its own timeout, retries and circuit breaker;
* ``stream_compare`` yields each provider's response as soon as it finishes
  (backing Server-Sent Events); a slow provider never blocks fast ones;
* cancelling the awaiting task cancels all in-flight provider calls.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field, replace

from omnisearch.domain.models import (
    ErrorKind,
    ExecutionStatus,
    Metrics,
    ProviderError,
    ProviderResponse,
    SearchRequest,
    Usage,
)
from omnisearch.orchestration.circuit_breaker import CircuitBreaker
from omnisearch.orchestration.retry import RetryPolicy, with_retries
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ProviderRegistry

_STATUS_FOR_KIND = {
    ErrorKind.TIMEOUT: ExecutionStatus.TIMEOUT,
    ErrorKind.RATE_LIMIT: ExecutionStatus.RATE_LIMITED,
    ErrorKind.CIRCUIT_OPEN: ExecutionStatus.SKIPPED,
    ErrorKind.NOT_CONFIGURED: ExecutionStatus.SKIPPED,
    ErrorKind.UNSUPPORTED: ExecutionStatus.SKIPPED,
    ErrorKind.NO_SEARCH_TOOL: ExecutionStatus.SKIPPED,
}


@dataclass
class ExecutorConfig:
    timeout_per_provider: float = 15.0
    retry: RetryPolicy = field(default_factory=RetryPolicy)


class SearchExecutor:
    def __init__(
        self,
        registry: ProviderRegistry,
        breaker: CircuitBreaker | None = None,
        config: ExecutorConfig | None = None,
        sleep=asyncio.sleep,
    ) -> None:
        self._registry = registry
        self._breaker = breaker or CircuitBreaker()
        self._config = config or ExecutorConfig()
        self._sleep = sleep

    async def execute(
        self, provider_id: str, request: SearchRequest, credential: Credential | None
    ) -> ProviderResponse:
        """Never raises ``ProviderError``; failures are returned as a ``ProviderResponse``.
        ``asyncio.CancelledError`` propagates so callers can cancel."""
        started = time.perf_counter()
        try:
            adapter = self._registry.get(provider_id)
        except KeyError:
            return _failure(provider_id, request, ProviderError(ErrorKind.BAD_REQUEST, f"Unknown provider: {provider_id}", retryable=False), 0, 0)

        if not self._breaker.allow(provider_id):
            return _failure(
                provider_id, request,
                ProviderError(ErrorKind.CIRCUIT_OPEN, f"{adapter.info.name} is temporarily paused after repeated failures", retryable=False),
                0, 0,
            )

        timeout = adapter.info.timeout_seconds or self._config.timeout_per_provider
        policy = self._config.retry
        if adapter.info.metered:  # a retry after a timeout or server error could bill the same search twice
            policy = replace(policy, max_attempts=1)

        async def attempt() -> ProviderResponse:
            try:
                return await asyncio.wait_for(adapter.search(request, credential, timeout), timeout=timeout + 0.25)  # transport enforces `timeout`; this is the hard stop
            except TimeoutError as exc:
                raise ProviderError(ErrorKind.TIMEOUT, f"{adapter.info.name} timed out") from exc

        try:
            response, attempts = await with_retries(attempt, policy, sleep=self._sleep)
        except ProviderError as err:
            self._breaker.record_failure(provider_id, err.kind)
            elapsed = int((time.perf_counter() - started) * 1000)
            return _failure(provider_id, request, err, elapsed, getattr(err, "attempts", 1))
        except Exception as exc:  # adapter bug: contain it, never leak internals
            self._breaker.record_failure(provider_id, ErrorKind.UPSTREAM)
            elapsed = int((time.perf_counter() - started) * 1000)
            return _failure(provider_id, request, ProviderError(ErrorKind.PARSE, f"Unexpected error handling {adapter.info.name} response ({type(exc).__name__})", retryable=False), elapsed, 1)

        self._breaker.record_success(provider_id)
        response.metrics.attempts = attempts
        response.provider_data["total_elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return response

    async def stream_compare(
        self, provider_ids: list[str], request: SearchRequest, credentials: Mapping[str, Credential]
    ) -> AsyncIterator[ProviderResponse]:
        """Yield responses in completion order."""
        ids = list(dict.fromkeys(provider_ids))  # de-duplicate, keep order
        tasks = [asyncio.ensure_future(self.execute(pid, request, credentials.get(pid))) for pid in ids]
        try:
            for fut in asyncio.as_completed(tasks):
                yield await fut
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def compare(
        self, provider_ids: list[str], request: SearchRequest, credentials: Mapping[str, Credential]
    ) -> list[ProviderResponse]:
        """Run all providers concurrently; results are returned in the requested order."""
        ids = list(dict.fromkeys(provider_ids))
        collected: dict[str, ProviderResponse] = {}
        async for resp in self.stream_compare(ids, request, credentials):
            collected[resp.provider] = resp
        return [collected[pid] for pid in ids if pid in collected]


def _failure(provider_id: str, request: SearchRequest, err: ProviderError, elapsed_ms: int, attempts: int) -> ProviderResponse:
    raw = getattr(err, "raw", None)
    return ProviderResponse(
        provider=provider_id,
        query=request.query,
        status=_STATUS_FOR_KIND.get(err.kind, ExecutionStatus.ERROR),
        error_kind=err.kind,
        error_message=err.message,
        metrics=Metrics(latency_ms=elapsed_ms, result_count=0, attempts=attempts),
        usage=_no_usage(err),
        provider_data={"raw_output": raw} if raw else {},
    )


def _no_usage(err: ProviderError):
    """A request that never reached the provider (or was rejected before billing) is not billed."""
    reached_provider = getattr(err, "reached_provider", False) or (
        err.kind in (ErrorKind.UPSTREAM, ErrorKind.TIMEOUT, ErrorKind.PARSE) and err.status_code is not None
    )
    return Usage(requests=1 if reached_provider else 0)
