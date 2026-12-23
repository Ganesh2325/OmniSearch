"""Yahoo: no first-party public web-search API was found. Only third-party SERP-scraping services exist,
which would amount to relaying scraped Yahoo pages. Status stays 'partner integration required'."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class YahooAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="yahoo",
        name="Yahoo Search",
        category=ProviderCategory.TRADITIONAL,
        description="Yahoo web search.",
        capabilities=frozenset(),  # nothing is executable, so nothing is advertised
        docs_url="https://developer.yahoo.com/",
        default_status=ProviderStatus.PARTNER_INTEGRATION_REQUIRED,
        status_reason=(
            "No general-purpose Yahoo web-search API was found for third-party apps. A licensed partner "
            "agreement with Yahoo is required before this provider can be enabled."
        ),
        requires_credential=False,
    )
