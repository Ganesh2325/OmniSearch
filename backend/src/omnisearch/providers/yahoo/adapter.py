"""Yahoo Search through an MCP server, once one is pinned. The Yahoo MCP servers found are Yahoo Finance data servers
(quotes, financials), not web search, so none is pinned."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class YahooAdapter(McpSearchAdapter):
    server_id = "yahoo"
    base_info = ProviderInfo(
        id="yahoo", name="Yahoo Search", category=ProviderCategory.TRADITIONAL,
        description="Yahoo web results through a pinned MCP server.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}), docs_url="https://developer.yahoo.com/",
        default_status=ProviderStatus.PARTNER_INTEGRATION_REQUIRED,
        status_reason=(
            "No Yahoo web-search MCP server was found. The Yahoo MCP servers that exist return Yahoo Finance data, not web search "
            "results, and there is no first-party Yahoo search API. To enable Yahoo, review a registry server that returns Yahoo "
            "web results through a licensed provider, then pin it: `python -m omnisearch.cli mcp search yahoo`."
        ),
    )
