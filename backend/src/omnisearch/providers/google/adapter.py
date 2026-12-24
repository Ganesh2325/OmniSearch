"""Google Search through an MCP server, once one is pinned.

No Google-published MCP server for web search was found. Google's Custom Search JSON API is closed to new
customers and shuts down 2027-01-01, so MCP servers that wrap it are not usable for new projects. A pinned
server must be one you have reviewed and that reaches Google results through a licensed route."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class GoogleAdapter(McpSearchAdapter):
    server_id = "google"
    base_info = ProviderInfo(
        id="google", name="Google Search", category=ProviderCategory.TRADITIONAL,
        description="Google results through a pinned MCP server.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}), docs_url="https://developers.google.com/custom-search/v1/overview",
        default_status=ProviderStatus.INTEGRATION_RESTRICTED,
        status_reason=(
            "No Google-published MCP server for web search exists. Google's Custom Search JSON API is closed to new customers "
            "and shuts down on 2027-01-01, so MCP servers wrapping it will stop working. To enable Google, review a server from "
            "the official MCP registry that reaches Google through a licensed provider, then pin it: "
            "`python -m omnisearch.cli mcp search google`."
        ),
    )
