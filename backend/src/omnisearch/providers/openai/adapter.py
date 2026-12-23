"""OpenAI web search via the Responses API: planned (Phase 8). Not implemented yet."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class OpenAIAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="openai",
        name="OpenAI Web Search",
        category=ProviderCategory.AI_ASSISTED,
        description="Sourced AI answers via the Responses API web search tool.",
        capabilities=frozenset(),
        docs_url="https://platform.openai.com/docs/guides/tools-web-search",
        default_status=ProviderStatus.COMING_SOON,
        status_reason="OpenAI web-search integration is planned and not implemented yet.",
    )
