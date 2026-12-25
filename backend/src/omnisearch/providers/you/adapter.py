"""You.com through its hosted MCP server (https://you.com/docs/agents/mcp-server).

With a key it uses https://api.you.com/mcp; without one, the free profile https://api.you.com/mcp/free."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class YouAdapter(McpSearchAdapter):
    server_id = "you"
    base_info = ProviderInfo(
        id="you", name="You.com", category=ProviderCategory.SEMANTIC,
        description="Web and news search over You.com's MCP server.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS, Capability.NEWS_SEARCH, Capability.FRESHNESS_FILTERING, Capability.PAGE_EXCERPTS}),
        docs_url="https://you.com/docs/agents/mcp-server", default_status=ProviderStatus.NOT_VERIFIED,
        max_results_limit=20,
    )
