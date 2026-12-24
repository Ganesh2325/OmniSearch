"""DuckDuckGo through an MCP server, once one is pinned.

DuckDuckGo publishes no results API or MCP server. Registry servers exist (community projects, and a hosted
commercial one) but most read DuckDuckGo's HTML pages, which is scraping that DuckDuckGo does not license. Nothing is
pinned by default; the choice and its terms-of-service risk belong to whoever pins a server."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class DuckDuckGoAdapter(McpSearchAdapter):
    server_id = "duckduckgo"
    base_info = ProviderInfo(
        id="duckduckgo", name="DuckDuckGo", category=ProviderCategory.TRADITIONAL,
        description="DuckDuckGo results through a pinned MCP server.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}), docs_url="https://duckduckgo.com/duckduckgo-help-pages/results/",
        default_status=ProviderStatus.LIMITED_CAPABILITY,
        status_reason=(
            "DuckDuckGo has no official results API or MCP server. Community MCP servers exist, but most scrape DuckDuckGo's HTML. "
            "Review one from the official MCP registry, then pin it: `python -m omnisearch.cli mcp search duckduckgo`."
        ),
    )
