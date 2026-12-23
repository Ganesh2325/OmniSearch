"""xAI web search: planned (Phase 8). Not implemented yet."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class XaiAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="xai",
        name="xAI Web Search",
        category=ProviderCategory.AI_ASSISTED,
        description="Grounded AI answers with citations via xAI's web search tool.",
        capabilities=frozenset(),
        docs_url="https://docs.x.ai/",
        default_status=ProviderStatus.COMING_SOON,
        status_reason="xAI web-search integration is planned and not implemented yet.",
    )
