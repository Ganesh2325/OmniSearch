"""Parallel Search API adapter (v1 GA).

Endpoint: POST https://api.parallel.ai/v1/search
Auth:     x-api-key header.
Request:  ``search_queries`` is required; ``objective`` optional; ``mode`` is one of
          turbo|fast|basic|advanced; ``max_results`` and ``source_policy`` live inside
          ``advanced_settings`` (sending them at top level returns 422).
Response: results[{url, title, publish_date, excerpts[]}].

VERIFICATION NOTE: the docs host was unreachable from the build sandbox, so these
shapes come from search snippets of docs.parallel.ai. Confirm with a live key before
marking this integration verified (see docs/provider-research.md).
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
from omnisearch.providers.util import as_str

SNIPPET_MAX = 400


class ParallelAdapter(ProviderAdapter):
    info = ProviderInfo(
        id="parallel",
        name="Parallel",
        category=ProviderCategory.SEMANTIC,
        description="Ranked URLs with LLM-oriented page excerpts from a single search call.",
        capabilities=frozenset(
            {
                Capability.RAW_WEB_RESULTS,
                Capability.SEMANTIC_SEARCH,
                Capability.CONTENT_EXTRACTION,
                Capability.DOMAIN_FILTERING,
                Capability.PAGE_EXCERPTS,
            }
        ),
        docs_url="https://docs.parallel.ai/api-reference/search/web",
        default_status=ProviderStatus.API_KEY_REQUIRED,
        supported_filters=frozenset({"domains"}),
        max_results_limit=40,
    )
    base_url = "https://api.parallel.ai/v1/search"
    mode = "fast"

    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:
        query = request.query.strip()
        advanced: dict[str, Any] = {"max_results": request.max_results}
        policy: dict[str, Any] = {}
        if request.include_domains:
            policy["include_domains"] = list(request.include_domains)
        if request.exclude_domains:
            policy["exclude_domains"] = list(request.exclude_domains)
        if policy:
            advanced["source_policy"] = policy
        body: dict[str, Any] = {
            "search_queries": [query],
            "objective": query,
            "mode": self.mode,
            "advanced_settings": advanced,
        }
        return HttpRequest(
            "POST",
            self.base_url,
            headers={"x-api-key": credential.reveal(), "Content-Type": "application/json"},
            json_body=body,
        )

    def validate(self, request: SearchRequest) -> None:
        super().validate(request)
        if request.freshness:
            raise ProviderError(ErrorKind.UNSUPPORTED, "Parallel does not support a freshness filter in this app", retryable=False)

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:
        if not isinstance(payload, dict):
            raise ProviderError(ErrorKind.PARSE, "Unexpected Parallel response shape")
        results: list[SearchResult] = []
        for i, item in enumerate(payload.get("results") or []):
            url = as_str(item.get("url"))
            if not url:
                continue
            excerpts = [e for e in (item.get("excerpts") or []) if isinstance(e, str)]
            snippet = excerpts[0][:SNIPPET_MAX] if excerpts else None
            results.append(
                SearchResult(
                    title=as_str(item.get("title")) or url,
                    url=url,
                    rank=i + 1,
                    snippet=snippet,
                    published_at=as_str(item.get("publish_date")),
                    highlights=excerpts,
                    metadata={"snippet_kind": "first_excerpt"} if snippet else {},
                )
            )
        provider_data: dict[str, Any] = {"mode": self.mode}
        for key in ("search_id", "warnings"):
            if payload.get(key):
                provider_data[key] = payload[key]
        return ProviderResponse(
            provider="parallel",
            query=request.query,
            response_type=ResponseType.RAW_SEARCH_RESULTS,
            results=results,
            usage=Usage(requests=1, billing_unit_hint=f"parallel_search_{self.mode}"),
            provider_data=provider_data,
        )
