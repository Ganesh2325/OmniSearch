"""Firecrawl search through its hosted MCP server (https://docs.firecrawl.dev/mcp-server).

Scrape and crawl tools exist on the same server but are not used yet; extraction is a separate feature."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class FirecrawlAdapter(McpSearchAdapter):
    server_id = "firecrawl"
    base_info = ProviderInfo(
        id="firecrawl", name="Firecrawl", category=ProviderCategory.EXTRACTION,
        description="Web search with clean page text.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS}),
        docs_url="https://docs.firecrawl.dev/mcp-server", default_status=ProviderStatus.NOT_VERIFIED,
        max_results_limit=25,
    )
