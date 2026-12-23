"""Ranking-quality and latency metrics. Pure functions, no I/O.

Conventions (stated so scores are interpretable):
* ``judgments`` maps canonical URL -> graded relevance 0..3 from a human-reviewed or declared source.
* Binary metrics (P@k, R@k, MRR) treat grade >= ``threshold`` as relevant (default 2).
* Results with no judgment count as NOT relevant. ``unjudged_rate`` reports how common that is,
  because a high rate means the score understates the provider.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from statistics import mean, stdev

DEFAULT_THRESHOLD = 2


def _rel(url: str, judgments: Mapping[str, int]) -> int:
    return judgments.get(url, 0)


def precision_at_k(ranked: Sequence[str], judgments: Mapping[str, int], k: int = 10, threshold: int = DEFAULT_THRESHOLD) -> float:
    """Relevant results in the top k divided by k (not by the number returned).
    A provider that returns fewer than k results is penalised, which matches the usual definition."""
    if k <= 0:
        raise ValueError("k must be positive")
    return sum(1 for u in ranked[:k] if _rel(u, judgments) >= threshold) / k


def recall_at_k(ranked: Sequence[str], judgments: Mapping[str, int], k: int = 10, threshold: int = DEFAULT_THRESHOLD) -> float | None:
    """None when the reference set has no relevant item (recall is undefined)."""
    total = sum(1 for g in judgments.values() if g >= threshold)
    if total == 0:
        return None
    return sum(1 for u in ranked[:k] if _rel(u, judgments) >= threshold) / total


def reciprocal_rank(ranked: Sequence[str], judgments: Mapping[str, int], threshold: int = DEFAULT_THRESHOLD) -> float:
    for i, u in enumerate(ranked, start=1):
        if _rel(u, judgments) >= threshold:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Sequence[str], judgments: Mapping[str, int], k: int = 10) -> float | None:
    """Graded NDCG with exponential gain (2^g - 1). None when no judged-relevant item exists."""
    def dcg(grades: Sequence[int]) -> float:
        return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades))

    ideal = sorted((g for g in judgments.values() if g > 0), reverse=True)[:k]
    if not ideal:
        return None
    actual = [_rel(u, judgments) for u in ranked[:k]]
    return dcg(actual) / dcg(ideal)


def unjudged_rate(ranked: Sequence[str], judgments: Mapping[str, int], k: int = 10) -> float:
    top = ranked[:k]
    return sum(1 for u in top if u not in judgments) / len(top) if top else 0.0


def percentile(values: Sequence[float], p: float) -> float | None:
    """Linear-interpolation percentile (same as numpy's default). p in [0, 100]."""
    if not values:
        return None
    if not 0 <= p <= 100:
        raise ValueError("p must be within [0, 100]")
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * p / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return float(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def latency_summary(latencies_ms: Sequence[float]) -> dict[str, float | int | None]:
    return {
        "n": len(latencies_ms),
        "mean": mean(latencies_ms) if latencies_ms else None,
        "p50": percentile(latencies_ms, 50),
        "p95": percentile(latencies_ms, 95),
        "max": max(latencies_ms) if latencies_ms else None,
    }


# Two-sided 95% t critical values by degrees of freedom (1..29); 1.96 beyond that.
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045]


def mean_ci95(values: Sequence[float]) -> tuple[float, float, float] | None:
    """(mean, low, high). None with fewer than 2 samples: one sample has no spread to estimate."""
    n = len(values)
    if n < 2:
        return None
    m = mean(values)
    t = _T95[n - 2] if n - 1 <= len(_T95) else 1.96
    half = t * stdev(values) / math.sqrt(n)
    return m, m - half, m + half


def confidence_label(n: int) -> str:
    """Coarse guide to how much weight a per-category score deserves."""
    if n < 5:
        return "very_low"
    if n < 20:
        return "low"
    if n < 50:
        return "moderate"
    return "good"


def freshness_stats(published: Sequence[str | None], now: datetime, max_age_days: int) -> dict[str, float | int | None]:
    """Share of dated results published within ``max_age_days``, plus how many carried a date at all."""
    dated = [d for d in (_parse_date(p) for p in published) if d is not None]
    fresh = sum(1 for d in dated if now - d <= timedelta(days=max_age_days))
    return {
        "dated": len(dated),
        "total": len(published),
        "date_coverage": len(dated) / len(published) if published else None,
        "fresh_rate_among_dated": fresh / len(dated) if dated else None,
    }


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        try:
            dt = datetime.fromisoformat(v[:10])
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
