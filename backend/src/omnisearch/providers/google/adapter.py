"""Google Search through the MCP server pinned in config/mcp_servers.json (chosen by the project owner)."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class GoogleAdapter(McpSearchAdapter):
    server_id = "google"
    base_info = ProviderInfo(
        id="google", name="Google Search", category=ProviderCategory.TRADITIONAL,
        description="Google results through the JoJ API MCP server (third party). Needs a JoJ API key; calls are billed by JoJ.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}),
        docs_url="https://jojapi.com/hub/api/googlesearch-api",
        default_status=ProviderStatus.INTEGRATION_RESTRICTED,
        status_reason="No MCP server is pinned for Google Search, or it is disabled in config/mcp_servers.json.",
    )
