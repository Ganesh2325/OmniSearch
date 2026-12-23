"""Tavily Search API adapter.

Endpoint: POST https://api.tavily.com/search
Auth:     Authorization: Bearer <key>
Billing:  credits (basic search = 1, advanced = 2). ``include_usage`` returns the credits used.
No pagination. The ``content`` field is a Tavily-extracted snippet, not a page description.
"""

from __future__ import annotations

from typing import Any

from omnisearch.domain.models import (
    Answer,
    Capability,
    ErrorKind,
    ProviderCategory,
    ProviderError,
    ProviderResponse,
    ProviderStatus,
    ResponseType,
    SearchRequest,
    SearchResult,
    Usage,
)
from omnisearch.providers.base import Credential, HttpRequest, ProviderAdapter, ProviderInfo
from omnisearch.providers.util import as_str

TAVILY_TIME_RANGE = {"day": "day", "week": "week", "month": "month", "year": "year"}


class TavilyAdapter(ProviderAdapter):
    info = ProviderInfo(
        id="tavily",
        name="Tavily",
        category=ProviderCategory.SEMANTIC,
        description="Search API built for LLM agents, with optional generated answer and page extraction.",
        capabilities=frozenset(
            {
                Capability.RAW_WEB_RESULTS,
                Capability.GROUNDED_AI_ANSWER,
                Capability.CONTENT_EXTRACTION,
                Capability.DOMAIN_FILTERING,
                Capability.FRESHNESS_FILTERING,
                Capability.NEWS_SEARCH,
                Capability.REGION_FILTERING,
                Capability.PAGE_EXCERPTS,
            }
        ),
        docs_url="https://docs.tavily.com/documentation/api-reference/endpoint/search",
        default_status=ProviderStatus.API_KEY_REQUIRED,
        supported_filters=frozenset({"domains", "freshness", "country"}),
        max_results_limit=20,
    )
    base_url = "https://api.tavily.com/search"
    search_depth = "basic"

    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:
        topic = "news" if request.category_hint == "news" else "general"
        body: dict[str, Any] = {
            "query": request.query.strip(),
            "search_depth": self.search_depth,
            "max_results": request.max_results,
            "topic": topic,
            "include_answer": bool(request.include_answer),
            "include_favicon": True,
            "include_usage": True,
        }
        if request.include_domains:
            body["include_domains"] = list(request.include_domains)
        if request.exclude_domains:
            body["exclude_domains"] = list(request.exclude_domains)
        if request.freshness:
            body["time_range"] = TAVILY_TIME_RANGE[request.freshness]
        if request.country and topic == "general":
            body["country"] = _tavily_country(request.country)
        return HttpRequest(
            "POST",
            self.base_url,
            headers={"Authorization": f"Bearer {credential.reveal()}", "Content-Type": "application/json"},
            json_body=body,
        )

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:
        if not isinstance(payload, dict):
            raise ProviderError(ErrorKind.PARSE, "Unexpected Tavily response shape")
        results: list[SearchResult] = []
        for i, item in enumerate(payload.get("results") or []):
            url = as_str(item.get("url"))
            if not url:
                continue
            results.append(
                SearchResult(
                    title=as_str(item.get("title")) or url,
                    url=url,
                    rank=i + 1,
                    snippet=as_str(item.get("content")),
                    published_at=as_str(item.get("published_date")),
                    favicon_url=as_str(item.get("favicon")),
                    score=item.get("score") if isinstance(item.get("score"), (int, float)) else None,
                    metadata={"snippet_kind": "provider_extracted_content"},
                )
            )
        answer = None
        answer_text = as_str(payload.get("answer"))
        if answer_text:
            answer = Answer(text=answer_text, citations=[r.url for r in results], generated_by="Tavily")
        raw_usage = payload.get("usage")
        usage_info: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        credits = usage_info.get("credits")
        provider_data: dict[str, Any] = {"search_depth": self.search_depth}
        if payload.get("request_id"):
            provider_data["request_id"] = payload["request_id"]
        if isinstance(payload.get("response_time"), (int, float)):
            provider_data["provider_response_time_s"] = payload["response_time"]
        return ProviderResponse(
            provider="tavily",
            query=request.query,
            response_type=ResponseType.GROUNDED_ANSWER if answer else ResponseType.RAW_SEARCH_RESULTS,
            results=results,
            answer=answer,
            usage=Usage(
                requests=1,
                credits=float(credits) if isinstance(credits, (int, float)) else None,
                billing_unit_hint=f"tavily_search_{self.search_depth}",
                provider_reported=isinstance(credits, (int, float)),
            ),
            provider_data=provider_data,
        )


def _tavily_country(code: str) -> str:
    """Tavily expects lowercase English country names; accept only a few codes we can map safely."""
    names = {"US": "united states", "GB": "united kingdom", "IN": "india", "DE": "germany", "FR": "france", "CA": "canada", "AU": "australia", "JP": "japan"}
    try:
        return names[code.upper()]
    except KeyError:
        raise ProviderError(ErrorKind.BAD_REQUEST, f"Tavily country filter does not support '{code}' in this app", retryable=False) from None
