"""Small helpers shared by adapters."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime, timedelta

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(value: str | None) -> str | None:
    """Convert provider markup (e.g. Brave's <strong>) to plain text.

    Search data is untrusted: the UI renders plain text only, never provider HTML.
    """
    if value is None:
        return None
    text = html.unescape(_TAG_RE.sub("", value))
    return _WS_RE.sub(" ", text).strip()


_FRESHNESS_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


def freshness_start(freshness: str | None, now: datetime | None = None) -> datetime | None:
    if freshness is None:
        return None
    days = _FRESHNESS_DAYS.get(freshness)
    if days is None:
        raise ValueError(f"unsupported freshness: {freshness}")
    return (now or datetime.now(UTC)) - timedelta(days=days)


def as_str(value) -> str | None:
    return value if isinstance(value, str) and value else None
