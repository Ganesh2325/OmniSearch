"""Provider adapter contract.

An adapter owns authentication, request construction, response parsing, error
mapping, usage metadata and capability declarations for exactly one provider.
Network I/O goes through the ``Transport`` protocol so adapters are testable
without a network and the HTTP library can be swapped without touching them.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Protocol

from omnisearch.domain.models import (
    Capability,
    ErrorKind,
    ExecutionStatus,
    Metrics,
    ProviderCategory,
    ProviderError,
    ProviderResponse,
    ProviderStatus,
    ResponseType,
    SearchRequest,
)


class Credential:
    """Opaque API key holder. Its repr never reveals the secret."""

    __slots__ = ("_secret",)

    def __init__(self, secret: str) -> None:
        if not secret or not secret.strip():
            raise ValueError("credential must not be empty")
        self._secret = secret.strip()

    def reveal(self) -> str:
        return self._secret

    def masked(self) -> str:
        s = self._secret
        return "****" if len(s) <= 8 else f"{s[:2]}…{s[-4:]}"

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"Credential({self.masked()})"

    __str__ = __repr__


@dataclass
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] | None = None
    json_body: Any | None = None


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(ErrorKind.PARSE, "Provider returned a non-JSON response") from exc


class Transport(Protocol):
    async def send(self, request: HttpRequest, timeout: float) -> HttpResponse: ...


@dataclass(frozen=True)
class ProviderInfo:
    """Static, user-visible definition of a provider."""

    id: str
    name: str
    category: ProviderCategory
    description: str
    capabilities: frozenset[Capability]
    docs_url: str
    default_status: ProviderStatus
    status_reason: str | None = None  # shown to users when status is not AVAILABLE
    # What filters the UI may show. A filter absent here must not be rendered.
    supported_filters: frozenset[str] = frozenset()
    max_results_limit: int = 20
    rate_limit_note: str | None = None
    requires_credential: bool = True
    credential_optional: bool = False  # works without a key (e.g. a keyless hosted MCP tier)
    key_env: str | None = None  # environment variable holding the key, when not OMNISEARCH_KEY_<ID>
    setup_note: str | None = None  # shown until the provider has been verified
    verify_by_search: bool = False  # the server answers tools/list without a valid key, so only a search proves access
    third_party: bool = False  # results come from a service not run by the named engine
    metered: bool = False  # each call may be billed, so failed calls are not retried automatically
    timeout_seconds: float | None = None


class ProviderAdapter(ABC):
    """Base class. Subclasses implement ``build_request`` and ``parse_response``."""

    info: ProviderInfo
    default_timeout: float = 15.0

    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    # ---- to implement -------------------------------------------------
    @abstractmethod
    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest: ...

    @abstractmethod
    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse: ...

    def build_test_request(self, credential: Credential) -> HttpRequest:
        """Cheapest valid request used for 'Test connection'. Defaults to a 1-result search."""
        return self.build_request(SearchRequest(query="test", max_results=1), credential)

    # ---- provided -----------------------------------------------------
    @property
    def id(self) -> str:
        return self.info.id

    @property
    def executable(self) -> bool:
        """True when this adapter can run a search (a real integration exists and is configured)."""
        return True

    def supports(self, capability: Capability) -> bool:
        return capability in self.info.capabilities

    def validate(self, request: SearchRequest) -> None:
        q = request.query.strip()
        if not q:
            raise ProviderError(ErrorKind.BAD_REQUEST, "Query must not be empty", retryable=False)
        if request.max_results < 1 or request.max_results > self.info.max_results_limit:
            raise ProviderError(
                ErrorKind.BAD_REQUEST,
                f"max_results must be between 1 and {self.info.max_results_limit} for {self.info.name}",
                retryable=False,
            )
        if request.page > 1 and not self.supports(Capability.PAGINATION):
            raise ProviderError(
                ErrorKind.UNSUPPORTED, f"{self.info.name} does not support pagination", retryable=False
            )

    async def search(
        self, request: SearchRequest, credential: Credential | None, timeout: float | None = None
    ) -> ProviderResponse:
        """Execute one attempt. Raises ``ProviderError``; latency is measured here."""
        if credential is None:
            raise ProviderError(
                ErrorKind.NOT_CONFIGURED, f"{self.info.name} has no API key configured", retryable=False
            )
        self.validate(request)
        http_request = self.build_request(request, credential)
        started = time.perf_counter()
        http_response = await self._send(http_request, timeout or self.default_timeout)
        latency_ms = int((time.perf_counter() - started) * 1000)
        self._raise_for_status(http_response)
        parsed = self.parse_response(request, http_response.json())
        parsed.provider = self.info.id
        parsed.metrics = Metrics(latency_ms=latency_ms, result_count=len(parsed.results))
        parsed.status = ExecutionStatus.SUCCESS
        rate_headers = {
            k.lower(): v for k, v in http_response.headers.items() if k.lower().startswith(("x-ratelimit", "ratelimit"))
        }
        if rate_headers:
            parsed.provider_data["rate_limit_headers"] = rate_headers
        return parsed

    async def check_connection(self, credential: Credential, timeout: float = 10.0) -> tuple[bool, str, ErrorKind | None]:
        """Returns (ok, human message, error kind). The message never contains the key."""
        try:
            resp = await self._send(self.build_test_request(credential), timeout)
            self._raise_for_status(resp)
            return True, "Connection successful", None
        except ProviderError as exc:
            return False, exc.message, exc.kind

    async def test_connection(self, credential: Credential, timeout: float = 10.0) -> tuple[bool, str]:
        ok, message, _ = await self.check_connection(credential, timeout)
        return ok, message

    async def _send(self, req: HttpRequest, timeout: float):
        try:
            return await self._transport.send(req, timeout)
        except ProviderError:
            raise
        except TimeoutError as exc:
            raise ProviderError(ErrorKind.TIMEOUT, f"{self.info.name} timed out after {timeout:.0f}s") from exc
        except OSError as exc:
            raise ProviderError(ErrorKind.NETWORK, f"Network error contacting {self.info.name}") from exc

    def _raise_for_status(self, resp: HttpResponse) -> None:
        raise_for_http_status(self.info.name, resp)


def raise_for_http_status(name: str, resp: HttpResponse) -> None:
    """Map a non-2xx HTTP response to a ``ProviderError`` without leaking credentials."""
    s = resp.status
    if 200 <= s < 300:
        return
    detail = _error_detail(resp)
    if s in (401, 403):
        raise ProviderError(ErrorKind.AUTH, f"{name} rejected the credentials ({s}). {detail}".strip(), status_code=s, retryable=False)
    if s == 429:
        raise ProviderError(
            ErrorKind.RATE_LIMIT, f"{name} rate limit reached. {detail}".strip(),
            status_code=s, retry_after=_retry_after(resp),
        )
    if 300 <= s < 400:
        raise ProviderError(ErrorKind.UPSTREAM, f"{name} returned an unexpected redirect ({s})", status_code=s, retryable=False)
    if s == 402:
        raise ProviderError(ErrorKind.AUTH, f"{name} reports insufficient credits or billing issue. {detail}".strip(), status_code=s, retryable=False)
    if 400 <= s < 500:
        raise ProviderError(ErrorKind.BAD_REQUEST, f"{name} rejected the request ({s}). {detail}".strip(), status_code=s, retryable=False)
    raise ProviderError(ErrorKind.UPSTREAM, f"{name} server error ({s}). {detail}".strip(), status_code=s)


def _retry_after(resp: HttpResponse) -> float | None:
    for k, v in resp.headers.items():
        if k.lower() == "retry-after":
            try:
                return max(0.0, float(v))
            except ValueError:
                return None
    return None


def _error_detail(resp: HttpResponse) -> str:
    try:
        data = json.loads(resp.body.decode("utf-8"))
    except Exception:
        return ""
    msg = None
    if isinstance(data, dict):
        err = data.get("error") or data.get("message") or data.get("detail")
        if isinstance(err, dict):
            err = err.get("message") or err.get("detail")
        if isinstance(err, str):
            msg = err
    return msg[:200] if msg else ""


class RestrictedAdapter(ProviderAdapter):
    """Adapter for a provider with no legitimate public search integration.

    It declares the real status and reason, and refuses to execute searches.
    It never scrapes a provider's results page."""

    @property
    def executable(self) -> bool:
        return False

    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:
        raise ProviderError(ErrorKind.UNSUPPORTED, self._reason(), retryable=False)

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:
        raise ProviderError(ErrorKind.UNSUPPORTED, self._reason(), retryable=False)

    async def search(self, request, credential, timeout=None) -> ProviderResponse:
        raise ProviderError(ErrorKind.UNSUPPORTED, self._reason(), retryable=False)

    async def check_connection(self, credential, timeout: float = 10.0) -> tuple[bool, str, ErrorKind | None]:
        return False, self._reason(), ErrorKind.UNSUPPORTED

    async def test_connection(self, credential, timeout: float = 10.0) -> tuple[bool, str]:
        return False, self._reason()

    def _reason(self) -> str:
        return self.info.status_reason or f"{self.info.name} is not available"


__all__ = [
    "Credential",
    "HttpRequest",
    "HttpResponse",
    "Transport",
    "ProviderInfo",
    "ProviderAdapter",
    "RestrictedAdapter",
    "raise_for_http_status",
    "ResponseType",
]
