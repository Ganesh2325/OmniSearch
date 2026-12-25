"""Exa through its hosted MCP server (https://exa.ai/docs/get-started/exa-mcp). No REST API client."""

from omnisearch.domain.models import Capability, ProviderCategory, ProviderStatus
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.providers.base import ProviderInfo


class ExaAdapter(McpSearchAdapter):
    server_id = "exa"
    base_info = ProviderInfo(
        id="exa", name="Exa", category=ProviderCategory.SEMANTIC,
        description="Meaning-based search with page highlights.",
        capabilities=frozenset({Capability.RAW_WEB_RESULTS, Capability.SEMANTIC_SEARCH, Capability.PAGE_EXCERPTS}),
        docs_url="https://exa.ai/docs/get-started/exa-mcp", default_status=ProviderStatus.NOT_VERIFIED,
        max_results_limit=25,
    )
