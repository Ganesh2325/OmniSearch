"""Test fixture: a plain-HTTP (non-MCP) adapter, kept to exercise the base class. Not used by the product.

Modelled on the Brave Search API web endpoint.

Endpoint: GET https://api.search.brave.com/res/v1/web/search
Auth:     X-Subscription-Token header (a Bearer header returns 401).
Billing:  per request (Search plan). No token billing.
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
from omnisearch.providers.registry import ProviderRegistry
from omnisearch.providers.util import as_str, strip_html

BRAVE_FRESHNESS = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
MAX_COUNT = 20  # per-page maximum for the web endpoint
MAX_OFFSET_PAGES = 10  # offset is a zero-based page index capped at 9


class BraveAdapter(ProviderAdapter):
    info = ProviderInfo(
        id="brave",
        name="Brave Search",
        category=ProviderCategory.TRADITIONAL,
        description="Independent web index with ranked links, snippets and optional extra snippets.",
        capabilities=frozenset(
            {
                Capability.RAW_WEB_RESULTS,
                Capability.FRESHNESS_FILTERING,
                Capability.PAGINATION,
                Capability.REGION_FILTERING,
                Capability.LANGUAGE_FILTERING,
            }
        ),
        docs_url="https://api-dashboard.search.brave.com/app/documentation/web-search/get-started",
        default_status=ProviderStatus.API_KEY_REQUIRED,
        supported_filters=frozenset({"freshness", "country", "language"}),
        max_results_limit=MAX_COUNT,
        rate_limit_note="Search plan: 50 requests/second (verify on your plan). Limits are returned in X-RateLimit-* headers.",
    )
    base_url = "https://api.search.brave.com/res/v1/web/search"

    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:
        if request.page > MAX_OFFSET_PAGES:
            raise ProviderError(ErrorKind.BAD_REQUEST, f"Brave supports at most {MAX_OFFSET_PAGES} pages", retryable=False)
        params: dict[str, Any] = {
            "q": request.query.strip(),
            "count": request.max_results,
            "offset": request.page - 1,
            "result_filter": "web",
        }
        if request.freshness:
            params["freshness"] = BRAVE_FRESHNESS[request.freshness]
        if request.country:
            params["country"] = request.country.upper()
        if request.language:
            params["search_lang"] = request.language.lower()
        return HttpRequest(
            "GET",
            self.base_url,
            headers={"X-Subscription-Token": credential.reveal(), "Accept": "application/json"},
            params=params,
        )

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:
        if not isinstance(payload, dict):
            raise ProviderError(ErrorKind.PARSE, "Unexpected Brave response shape")
        web = (payload.get("web") or {}).get("results") or []
        base_rank = (request.page - 1) * request.max_results
        results: list[SearchResult] = []
        for i, item in enumerate(web):
            url = as_str(item.get("url"))
            if not url:
                continue
            meta_url = item.get("meta_url") or {}
            raw_desc = item.get("description")
            results.append(
                SearchResult(
                    title=strip_html(item.get("title")) or url,
                    url=url,
                    rank=base_rank + i + 1,
                    snippet=strip_html(raw_desc),
                    published_at=as_str(item.get("page_age")) or as_str(item.get("age")),
                    favicon_url=as_str(meta_url.get("favicon")),
                    source_domain=as_str(meta_url.get("hostname")),
                    highlights=[t for t in (strip_html(s) for s in (item.get("extra_snippets") or []) if isinstance(s, str)) if t],
                    metadata={
                        k: item[k]
                        for k in ("age", "language", "family_friendly", "type", "subtype", "profile", "thumbnail", "is_source_local", "is_source_both")
                        if k in item
                    },
                )
            )
        query_info = payload.get("query") or {}
        more = bool(query_info.get("more_results_available"))
        has_next = more and request.page < MAX_OFFSET_PAGES
        provider_data: dict[str, Any] = {}
        for k in ("original", "altered", "spellcheck_off", "country", "more_results_available"):
            if k in query_info:
                provider_data[f"query_{k}"] = query_info[k]
        return ProviderResponse(
            provider="brave",
            query=request.query,
            response_type=ResponseType.RAW_SEARCH_RESULTS,
            results=results,
            usage=Usage(requests=1, billing_unit_hint="brave_search"),
            next_page=request.page + 1 if has_next else None,
            provider_data=provider_data,
        )


class RestRegistry(ProviderRegistry):
    """The product registry with "brave" swapped for the plain-HTTP fixture."""

    def __init__(self, transport, mcp_config=None):
        super().__init__(transport, mcp_config)
        self._adapters["brave"] = BraveAdapter(transport)
