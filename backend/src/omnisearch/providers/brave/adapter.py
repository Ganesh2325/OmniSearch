"""Brave Search through SerpApi's MCP server, as set in config/mcp_servers.json (chosen by the project owner).

SerpApi is a third party that collects these results from the engine's public pages."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class BraveAdapter(McpSearchAdapter):
    server_id = "brave"
    base_info = ProviderInfo(
        id="brave", name="Brave Search", category=ProviderCategory.TRADITIONAL,
        description="Brave web search results.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}), docs_url="https://serpapi.com/",
        default_status=ProviderStatus.NOT_VERIFIED, max_results_limit=20,
    )
