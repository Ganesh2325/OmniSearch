"""Related queries used by "Deep search" when no local model is available. Plain templates, shown to the user."""

from __future__ import annotations

from datetime import date


def template_queries(query: str, today: date | None = None) -> list[str]:
    today = today or date.today()
    base = query.strip()[:300]
    month = today.strftime("%B %Y")
    return [f"{base} {month}", f"{base} announcements and releases", f"{base} analysis and reports"]
