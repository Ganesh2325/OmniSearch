"""Per-provider circuit breaker so a failing provider fails fast instead of consuming timeouts."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from omnisearch.domain.models import ErrorKind

# Errors caused by the caller's key or request say nothing about provider health.
_NOT_HEALTH_SIGNALS = {ErrorKind.AUTH, ErrorKind.BAD_REQUEST, ErrorKind.NOT_CONFIGURED, ErrorKind.UNSUPPORTED, ErrorKind.RATE_LIMIT}


@dataclass
class _State:
    failures: int = 0
    opened_at: float | None = None
    half_open_in_flight: bool = False


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    reset_after: float = 30.0
    clock: Callable[[], float] = time.monotonic
    _states: dict[str, _State] = field(default_factory=dict)

    def _state(self, key: str) -> _State:
        return self._states.setdefault(key, _State())

    def allow(self, key: str) -> bool:
        st = self._state(key)
        if st.opened_at is None:
            return True
        if self.clock() - st.opened_at >= self.reset_after and not st.half_open_in_flight:
            st.half_open_in_flight = True  # allow exactly one probe
            return True
        return False

    def record_success(self, key: str) -> None:
        self._states[key] = _State()

    def record_failure(self, key: str, kind: ErrorKind) -> None:
        st = self._state(key)
        if kind in _NOT_HEALTH_SIGNALS:
            st.half_open_in_flight = False
            return
        st.failures += 1
        if st.half_open_in_flight or st.failures >= self.failure_threshold:
            st.opened_at = self.clock()
            st.half_open_in_flight = False

    def is_open(self, key: str) -> bool:
        st = self._state(key)
        return st.opened_at is not None
