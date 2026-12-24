"""Yahoo Search through the MCP server pinned in config/mcp_servers.json (chosen by the project owner)."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class YahooAdapter(McpSearchAdapter):
    server_id = "yahoo"
    base_info = ProviderInfo(
        id="yahoo", name="Yahoo Search", category=ProviderCategory.TRADITIONAL,
        description="Pinned to the Yahoo! Slurp API MCP server (seoapi.com).",
        capabilities=frozenset(),
        docs_url="https://seoapi.com/yahooslurp/",
        default_status=ProviderStatus.PARTNER_INTEGRATION_REQUIRED,
        status_reason="No MCP server is pinned for Yahoo Search, or it is disabled in config/mcp_servers.json.",
        setup_note=(
            "seoapi.com describes this API as a checker for the IP addresses of Yahoo's web crawler, not web search. A query is sent only if the server lists a search tool; run Test connection to see."
        ),
    )
