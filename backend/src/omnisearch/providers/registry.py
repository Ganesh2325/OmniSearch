"""Provider registry and honest status derivation."""

from __future__ import annotations

from dataclasses import dataclass

from omnisearch.domain.models import ErrorKind, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.mcp.config import McpConfig
from omnisearch.providers.base import ProviderAdapter, Transport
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
from omnisearch.providers.you.adapter import YouAdapter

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
    YouAdapter,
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
    def __init__(self, transport: Transport, mcp_config: McpConfig | None = None) -> None:
        self.mcp_config = mcp_config if mcp_config is not None else McpConfig.load()
        self._adapters: dict[str, ProviderAdapter] = {}
        for cls in ADAPTER_CLASSES:
            adapter = cls(transport, self.mcp_config) if issubclass(cls, McpSearchAdapter) else cls(transport)
            self._adapters[adapter.info.id] = adapter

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
        return self.get(provider_id).executable

    def status(self, provider_id: str, state: ConnectionState) -> StatusView:
        """AVAILABLE is reported only after a successful connection test."""
        adapter = self.get(provider_id)
        info = adapter.info
        if not adapter.executable:
            return StatusView(info.default_status, info.status_reason or "")
        keyless_ok = info.credential_optional
        variable = info.key_env or f"OMNISEARCH_KEY_{info.id.upper()}"
        if not state.has_credential and not keyless_ok:
            return StatusView(ProviderStatus.API_KEY_REQUIRED, f"Set {variable} in your environment and restart the console.")
        if state.last_test_ok is None:
            if info.setup_note:
                return StatusView(ProviderStatus.NOT_VERIFIED, info.setup_note)
            if keyless_ok and state.has_credential:
                return StatusView(ProviderStatus.NOT_VERIFIED, "Your key is loaded. Not verified yet: run Test connection or a search.")
            if keyless_ok:
                return StatusView(ProviderStatus.NOT_VERIFIED, "Works without a key at lower limits. Not verified yet: run Test connection or a search.")
            if info.verify_by_search:
                return StatusView(ProviderStatus.NOT_VERIFIED, "Key saved. It is checked on your first search.")
            return StatusView(ProviderStatus.API_KEY_REQUIRED, "Key saved but not tested yet. Run Test connection.")
        if state.last_test_ok:
            return StatusView(ProviderStatus.AVAILABLE, "Verified by a successful connection or search.")
        if state.last_test_error == ErrorKind.NO_SEARCH_TOOL:
            return StatusView(ProviderStatus.LIMITED_CAPABILITY, "The pinned server does not offer a web-search tool OmniSearch can use.")
        if state.last_test_error in (ErrorKind.AUTH, ErrorKind.NOT_CONFIGURED):
            return StatusView(ProviderStatus.API_KEY_REQUIRED, "The provider rejected the credentials or requires a key for this use.")
        return StatusView(ProviderStatus.TEMPORARILY_UNAVAILABLE, "The last call failed. The provider may be down or rate limiting.")
