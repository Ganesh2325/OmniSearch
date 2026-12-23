"""Bounded exponential backoff with full jitter."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from omnisearch.domain.models import ProviderError

T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.4
    max_delay: float = 4.0  # cap on any single sleep
    max_total_delay: float = 8.0  # cap on cumulative sleeping, so retries cannot stall a comparison

    def delay_for(self, attempt: int, error: ProviderError, rng: random.Random) -> float:
        backoff = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
        delay = rng.uniform(0, backoff)
        if error.retry_after is not None:
            delay = max(delay, min(error.retry_after, self.max_delay))
        return delay


async def with_retries(
    op: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
) -> tuple[T, int]:
    """Run ``op``; retry only retryable ``ProviderError``. Returns (value, attempts used).

    The final ``ProviderError`` gets an ``attempts`` attribute so callers can report it.
    """
    rng = rng or random.Random()
    slept = 0.0
    attempt = 0
    while True:
        attempt += 1
        try:
            return await op(), attempt
        except ProviderError as err:
            err.attempts = attempt  # type: ignore[attr-defined]
            if not err.retryable or attempt >= policy.max_attempts:
                raise
            delay = policy.delay_for(attempt, err, rng)
            if slept + delay > policy.max_total_delay:
                raise
            slept += delay
            await sleep(delay)
