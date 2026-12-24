"""DuckDuckGo through the MCP server pinned in config/mcp_servers.json (chosen by the project owner)."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class DuckDuckGoAdapter(McpSearchAdapter):
    server_id = "duckduckgo"
    base_info = ProviderInfo(
        id="duckduckgo", name="DuckDuckGo", category=ProviderCategory.TRADITIONAL,
        description="DuckDuckGo results through the JoJ API MCP server (third party). Needs a JoJ API key; calls are billed by JoJ.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}),
        docs_url="https://jojapi.com/hub/api/duckduckgo",
        default_status=ProviderStatus.LIMITED_CAPABILITY,
        status_reason="No MCP server is pinned for DuckDuckGo, or it is disabled in config/mcp_servers.json.",
    )
