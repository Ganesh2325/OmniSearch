"""Recency: detect that a query asks for recent material, and check each result's published date.

Dates are whatever the provider reported. A result without a readable date is "undated": it is never
claimed to be recent.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

WINDOW_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}
_DAY = re.compile(r"\b(today|last 24 hours|past day|breaking)\b", re.I)
_WEEK = re.compile(r"\b(this week|past week|last week|last 7 days)\b", re.I)
_MONTH = re.compile(r"\b(latest|recent|recently|newest|news|headlines|this month|past month|up[- ]to[- ]date)\b", re.I)
_AGO = re.compile(r"\b(\d{1,3}|an?|one)\s+(minute|hour|day|week|month|year)s?\s+ago\b", re.I)
_UNIT_DAYS = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1.0, "week": 7.0, "month": 30.0, "year": 365.0}


def detect_window(query: str) -> str | None:
    if _DAY.search(query):
        return "day"
    if _WEEK.search(query):
        return "week"
    if _MONTH.search(query):
        return "month"
    return None


def parse_published(value: str | None, now: datetime | None = None) -> datetime | None:
    if not value:
        return None
    now = now or datetime.now(UTC)
    v = value.strip()
    if v.lower() == "yesterday":
        return now - timedelta(days=1)
    ago = _AGO.search(v)
    if ago:
        count = 1 if not ago.group(1).isdigit() else int(ago.group(1))
        return now - timedelta(days=count * _UNIT_DAYS[ago.group(2).lower()])
    iso = v.replace("Z", "+00:00").replace("/", "-")
    for candidate in (iso, iso[:10]):
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    words = re.sub(r"[,.]", " ", v).split()
    if words and words[0][:3].lower() in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"):
        words = words[1:]  # drop the weekday of an RFC 822 date
    cleaned = " ".join(w for w in words if w.upper() not in ("GMT", "UTC"))
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%d %b %Y %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            pass
    return None


def classify(published_at: str | None, window: str, now: datetime | None = None) -> str:
    """'recent', 'older' or 'undated' relative to the window."""
    now = now or datetime.now(UTC)
    when = parse_published(published_at, now)
    if when is None:
        return "undated"
    return "recent" if now - when <= timedelta(days=WINDOW_DAYS[window]) else "older"
