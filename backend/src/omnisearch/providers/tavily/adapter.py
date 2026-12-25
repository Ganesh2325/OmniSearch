"""Tavily through its hosted MCP server (https://docs.tavily.com/documentation/mcp).

Without a key it uses Tavily's keyless mode (header X-Tavily-Access-Mode: keyless, rate limited)."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class TavilyAdapter(McpSearchAdapter):
    server_id = "tavily"
    base_info = ProviderInfo(
        id="tavily", name="Tavily", category=ProviderCategory.SEMANTIC,
        description="Agent-oriented web and news search over Tavily's MCP server. Works without a key at a fair-use limit.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS, Capability.NEWS_SEARCH, Capability.FRESHNESS_FILTERING, Capability.PAGE_EXCERPTS}),
        docs_url="https://docs.tavily.com/documentation/keyless", default_status=ProviderStatus.NOT_VERIFIED,
        max_results_limit=20,
    )
