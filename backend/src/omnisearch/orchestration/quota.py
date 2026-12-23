"""Per-user request limits and spend guard to prevent abuse and runaway billing."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass


class QuotaExceeded(Exception):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class QuotaPolicy:
    max_requests_per_minute: int = 30  # provider executions, not UI searches
    max_requests_per_day: int = 1000
    max_providers_per_compare: int = 6
    max_estimated_spend_per_day_usd: float | None = None  # None = unlimited


class QuotaManager:
    def __init__(self, policy: QuotaPolicy | None = None, clock: Callable[[], float] = time.time) -> None:
        self.policy = policy or QuotaPolicy()
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._spend: dict[tuple[str, int], float] = defaultdict(float)

    def check_and_reserve(self, user_id: str, executions: int = 1, projected_cost_usd: float = 0.0) -> None:
        """Reserve ``executions`` calls atomically (all or nothing)."""
        now = self._clock()
        q = self._events[user_id]
        while q and now - q[0] > 86400:
            q.popleft()
        if len(q) + executions > self.policy.max_requests_per_day:
            raise QuotaExceeded("Daily search limit reached", retry_after=86400 - (now - q[0]) if q else None)
        minute = [t for t in q if now - t <= 60]
        if len(minute) + executions > self.policy.max_requests_per_minute:
            raise QuotaExceeded("Too many searches in the last minute", retry_after=max(1.0, 60 - (now - minute[0])) if minute else 1.0)
        cap = self.policy.max_estimated_spend_per_day_usd
        day = int(now // 86400)
        if cap is not None and self._spend[(user_id, day)] + projected_cost_usd > cap:
            raise QuotaExceeded("Daily estimated spend limit reached")
        for _ in range(executions):
            q.append(now)
        self._spend[(user_id, day)] += projected_cost_usd

    def check_compare_size(self, provider_count: int) -> None:
        if provider_count > self.policy.max_providers_per_compare:
            raise QuotaExceeded(f"At most {self.policy.max_providers_per_compare} providers can be compared at once")
