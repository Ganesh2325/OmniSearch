"""Provider registry and honest status derivation."""

from __future__ import annotations

from dataclasses import dataclass

from omnisearch.domain.models import ErrorKind, ProviderStatus
from omnisearch.providers.base import ProviderAdapter, RestrictedAdapter, Transport
from omnisearch.providers.bing.adapter import BingAdapter
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.duckduckgo.adapter import DuckDuckGoAdapter
from omnisearch.providers.exa.adapter import ExaAdapter
from omnisearch.providers.firecrawl.adapter import FirecrawlAdapter
from omnisearch.providers.google.adapter import GoogleAdapter
from omnisearch.providers.openai.adapter import OpenAIAdapter
from omnisearch.providers.parallel.adapter import ParallelAdapter
from omnisearch.providers.tavily.adapter import TavilyAdapter
from omnisearch.providers.xai.adapter import XaiAdapter
from omnisearch.providers.yahoo.adapter import YahooAdapter

# Display order matches the product brief.
ADAPTER_CLASSES: tuple[type[ProviderAdapter], ...] = (
    GoogleAdapter,
    BingAdapter,
    YahooAdapter,
    DuckDuckGoAdapter,
    BraveAdapter,
    ExaAdapter,
    TavilyAdapter,
    ParallelAdapter,
    FirecrawlAdapter,
    XaiAdapter,
    OpenAIAdapter,
)


@dataclass(frozen=True)
class ConnectionState:
    """What we actually know about a user's connection to a provider."""

    has_credential: bool = False
    last_test_ok: bool | None = None  # None = never tested
    last_test_error: ErrorKind | None = None


@dataclass(frozen=True)
class StatusView:
    status: ProviderStatus
    detail: str


class ProviderRegistry:
    def __init__(self, transport: Transport) -> None:
        self._adapters: dict[str, ProviderAdapter] = {cls.info.id: cls(transport) for cls in ADAPTER_CLASSES}

    def all(self) -> list[ProviderAdapter]:
        return list(self._adapters.values())

    def ids(self) -> list[str]:
        return list(self._adapters)

    def get(self, provider_id: str) -> ProviderAdapter:
        try:
            return self._adapters[provider_id]
        except KeyError:
            raise KeyError(f"Unknown provider: {provider_id}") from None

    def is_executable(self, provider_id: str) -> bool:
        return not isinstance(self.get(provider_id), RestrictedAdapter)

    def status(self, provider_id: str, state: ConnectionState) -> StatusView:
        """AVAILABLE is reported only after a successful connection test."""
        adapter = self.get(provider_id)
        info = adapter.info
        if isinstance(adapter, RestrictedAdapter):
            return StatusView(info.default_status, info.status_reason or "")
        if not state.has_credential:
            return StatusView(ProviderStatus.API_KEY_REQUIRED, "Add your API key in Provider Settings.")
        if state.last_test_ok is None:
            return StatusView(ProviderStatus.API_KEY_REQUIRED, "Key saved but not tested yet. Run Test connection.")
        if state.last_test_ok:
            return StatusView(ProviderStatus.AVAILABLE, "Last connection test succeeded.")
        if state.last_test_error in (ErrorKind.AUTH, ErrorKind.NOT_CONFIGURED):
            return StatusView(ProviderStatus.API_KEY_REQUIRED, "The provider rejected the saved key.")
        return StatusView(ProviderStatus.TEMPORARILY_UNAVAILABLE, "Last connection test failed. The provider may be down or rate limiting.")
