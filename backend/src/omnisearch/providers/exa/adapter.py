"""Exa Search API adapter.

Endpoint: POST https://api.exa.ai/search
Auth:     x-api-key header.
Billing:  per request by search type; responses carry ``costDollars``.
Search does not support pagination; request more results with numResults (<=100).
"""

from __future__ import annotations

from typing import Any

from omnisearch.domain.models import (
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
from omnisearch.providers.util import as_str, freshness_start

EXA_CATEGORIES = {"news": "news", "academic": "research paper"}


class ExaAdapter(ProviderAdapter):
    info = ProviderInfo(
        id="exa",
        name="Exa",
        category=ProviderCategory.SEMANTIC,
        description="Embeddings-based semantic search with optional highlights and page contents.",
        capabilities=frozenset(
            {
                Capability.RAW_WEB_RESULTS,
                Capability.SEMANTIC_SEARCH,
                Capability.CONTENT_EXTRACTION,
                Capability.DOMAIN_FILTERING,
                Capability.FRESHNESS_FILTERING,
                Capability.NEWS_SEARCH,
                Capability.PAGE_EXCERPTS,
            }
        ),
        docs_url="https://exa.ai/docs/reference/search",
        default_status=ProviderStatus.API_KEY_REQUIRED,
        supported_filters=frozenset({"domains", "freshness"}),
        max_results_limit=100,
    )
    base_url = "https://api.exa.ai/search"
    search_type = "auto"

    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:
        body: dict[str, Any] = {
            "query": request.query.strip(),
            "type": self.search_type,
            "numResults": request.max_results,
            "contents": {"highlights": True},
        }
        if request.include_domains:
            body["includeDomains"] = list(request.include_domains)
        if request.exclude_domains:
            body["excludeDomains"] = list(request.exclude_domains)
        start = freshness_start(request.freshness)
        if start is not None:
            body["startPublishedDate"] = start.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        category = EXA_CATEGORIES.get(request.category_hint or "")
        if category:
            body["category"] = category
        return HttpRequest(
            "POST",
            self.base_url,
            headers={"x-api-key": credential.reveal(), "Content-Type": "application/json"},
            json_body=body,
        )

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:
        if not isinstance(payload, dict):
            raise ProviderError(ErrorKind.PARSE, "Unexpected Exa response shape")
        results: list[SearchResult] = []
        for i, item in enumerate(payload.get("results") or []):
            url = as_str(item.get("url"))
            if not url:
                continue
            highlights = [h for h in (item.get("highlights") or []) if isinstance(h, str)]
            results.append(
                SearchResult(
                    title=as_str(item.get("title")) or url,
                    url=url,
                    rank=i + 1,
                    # Exa has no description field; the first highlight is the nearest provider-supplied text.
                    snippet=highlights[0] if highlights else None,
                    published_at=as_str(item.get("publishedDate")),
                    favicon_url=as_str(item.get("favicon")),
                    highlights=highlights,
                    score=item.get("score") if isinstance(item.get("score"), (int, float)) else None,
                    metadata={
                        k: item[k]
                        for k in ("id", "author", "image", "highlightScores", "summary")
                        if item.get(k) is not None
                    },
                )
            )
        cost = payload.get("costDollars")
        reported = cost.get("total") if isinstance(cost, dict) else cost if isinstance(cost, (int, float)) else None
        used_type = as_str(payload.get("searchType")) or self.search_type
        provider_data: dict[str, Any] = {"search_type": used_type}
        if payload.get("requestId"):
            provider_data["request_id"] = payload["requestId"]
        if isinstance(cost, dict):
            provider_data["cost_dollars"] = cost
        return ProviderResponse(
            provider="exa",
            query=request.query,
            response_type=ResponseType.RAW_SEARCH_RESULTS,
            results=results,
            usage=Usage(
                requests=1,
                billing_unit_hint=f"exa_search_{used_type}",
                reported_cost_usd=float(reported) if isinstance(reported, (int, float)) else None,
                provider_reported=reported is not None,
            ),
            provider_data=provider_data,
        )
