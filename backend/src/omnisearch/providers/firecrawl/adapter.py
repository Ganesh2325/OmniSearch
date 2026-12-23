"""Firecrawl: Search, Scrape and Crawl integration is planned (Phase 7). Not implemented yet."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class FirecrawlAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="firecrawl",
        name="Firecrawl",
        category=ProviderCategory.EXTRACTION,
        description="Search plus scrape and crawl with markdown output.",
        capabilities=frozenset(),
        docs_url="https://docs.firecrawl.dev/",
        default_status=ProviderStatus.COMING_SOON,
        status_reason="Firecrawl search, scrape and crawl are planned for the extraction phase and are not implemented yet.",
    )
