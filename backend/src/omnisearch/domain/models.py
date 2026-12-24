"""Normalized domain model shared by every provider adapter.

The contract mirrors section 13 of the product brief. Provider-specific fields
that have no first-class slot are preserved in ``SearchResult.metadata`` and
``ProviderResponse.provider_data``.
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit


class Capability(enum.StrEnum):
    RAW_WEB_RESULTS = "raw_web_results"
    SEMANTIC_SEARCH = "semantic_search"
    GROUNDED_AI_ANSWER = "grounded_ai_answer"
    CONTENT_EXTRACTION = "content_extraction"
    WEBSITE_CRAWLING = "website_crawling"
    NEWS_SEARCH = "news_search"
    IMAGE_SEARCH = "image_search"
    DOMAIN_FILTERING = "domain_filtering"
    FRESHNESS_FILTERING = "freshness_filtering"
    PAGINATION = "pagination"
    REGION_FILTERING = "region_filtering"
    LANGUAGE_FILTERING = "language_filtering"
    PAGE_EXCERPTS = "page_excerpts"


class ProviderCategory(enum.StrEnum):
    TRADITIONAL = "traditional_index"
    SEMANTIC = "semantic_ai"
    EXTRACTION = "search_crawl_extract"
    AI_ASSISTED = "ai_assisted_web_search"


class ProviderStatus(enum.StrEnum):
    """Honest provider status. ``AVAILABLE`` is only reported when a credential
    exists and a connection test has succeeded; see ``ProviderRegistry``."""

    AVAILABLE = "available"
    NOT_CONFIGURED = "not_configured"  # a server or key slot exists but nothing is set up
    NOT_VERIFIED = "not_verified"  # usable without a key, but no successful call or test yet
    API_KEY_REQUIRED = "api_key_required"
    INTEGRATION_RESTRICTED = "integration_restricted"
    LIMITED_CAPABILITY = "limited_capability"
    PARTNER_INTEGRATION_REQUIRED = "partner_integration_required"
    COMING_SOON = "coming_soon"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"


class ResponseType(enum.StrEnum):
    RAW_SEARCH_RESULTS = "raw_search_results"
    GROUNDED_ANSWER = "grounded_answer"
    EXTRACTED_DOCUMENT = "extracted_document"


class ExecutionStatus(enum.StrEnum):
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    RATE_LIMITED = "rate_limited"
    SKIPPED = "skipped"


class ErrorKind(enum.StrEnum):
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    BAD_REQUEST = "bad_request"
    UPSTREAM = "upstream"
    NETWORK = "network"
    UNSUPPORTED = "unsupported"
    NOT_CONFIGURED = "not_configured"
    CIRCUIT_OPEN = "circuit_open"
    PARSE = "parse"
    NO_SEARCH_TOOL = "no_search_tool"  # the MCP server is reachable but offers nothing usable for search


class ProviderError(Exception):
    """Raised by adapters. Never contains credentials."""

    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after
        self.retryable = (
            retryable
            if retryable is not None
            else kind in (ErrorKind.RATE_LIMIT, ErrorKind.TIMEOUT, ErrorKind.UPSTREAM, ErrorKind.NETWORK)
        )


@dataclass(frozen=True)
class SearchRequest:
    query: str
    max_results: int = 10
    page: int = 1  # 1-based. Only honored by providers with Capability.PAGINATION.
    include_domains: tuple[str, ...] = ()
    exclude_domains: tuple[str, ...] = ()
    freshness: str | None = None  # one of: day, week, month, year
    country: str | None = None  # ISO 3166-1 alpha-2
    language: str | None = None  # ISO 639-1
    category_hint: str | None = None  # e.g. "news"; adapters map it only if supported
    include_answer: bool = False  # only meaningful for grounded-answer providers


@dataclass
class SearchResult:
    title: str
    url: str
    rank: int
    snippet: str | None = None
    display_url: str | None = None
    published_at: str | None = None  # kept as the provider's string; never rewritten
    favicon_url: str | None = None
    source_domain: str | None = None
    highlights: list[str] = field(default_factory=list)
    score: float | None = None  # provider-reported relevance, if any (not comparable across providers)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source_domain is None:
            self.source_domain = domain_of(self.url)
        if self.display_url is None:
            self.display_url = display_url_of(self.url)


@dataclass
class Usage:
    """Billing-relevant counters. ``None`` means the provider did not report it.
    Token fields stay ``None`` for providers that bill per request/credit."""

    requests: int = 1
    credits: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    extracted_pages: int | None = None
    billing_unit_hint: str | None = None  # e.g. "tavily_search_advanced", "exa_search_auto"
    reported_cost_usd: float | None = None  # provider-reported cost (e.g. Exa costDollars.total)
    provider_reported: bool = False  # True when the numbers come from the provider response


@dataclass
class Metrics:
    latency_ms: int = 0
    result_count: int = 0
    attempts: int = 1


@dataclass
class Answer:
    text: str
    citations: list[str] = field(default_factory=list)
    generated_by: str | None = None  # model or provider label; always shown as AI-generated


@dataclass
class ProviderResponse:
    provider: str
    query: str
    response_type: ResponseType = ResponseType.RAW_SEARCH_RESULTS
    execution_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    results: list[SearchResult] = field(default_factory=list)
    answer: Answer | None = None
    usage: Usage = field(default_factory=Usage)
    metrics: Metrics = field(default_factory=Metrics)
    status: ExecutionStatus = ExecutionStatus.SUCCESS
    error_kind: ErrorKind | None = None
    error_message: str | None = None
    next_page: int | None = None
    provider_data: dict[str, Any] = field(default_factory=dict)  # request ids, search type used, etc.

    @property
    def ok(self) -> bool:
        return self.status == ExecutionStatus.SUCCESS


def domain_of(url: str) -> str | None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def display_url_of(url: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.hostname:
        return None
    host = parts.hostname.lower()
    host = host[4:] if host.startswith("www.") else host
    path = parts.path.rstrip("/")
    return f"{host}{path}" if path else host
