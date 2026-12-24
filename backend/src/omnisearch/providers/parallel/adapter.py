"""Parallel through its hosted MCP server (https://docs.parallel.ai/integrations/mcp/quickstart). No REST API client."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class ParallelAdapter(McpSearchAdapter):
    server_id = "parallel"
    base_info = ProviderInfo(
        id="parallel", name="Parallel", category=ProviderCategory.SEMANTIC,
        description="Ranked URLs with page excerpts over Parallel's MCP server. Works without a key at lower rate limits.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS, Capability.SEMANTIC_SEARCH, Capability.PAGE_EXCERPTS}),
        docs_url="https://docs.parallel.ai/integrations/mcp/quickstart", default_status=ProviderStatus.NOT_VERIFIED,
        max_results_limit=25,
    )
