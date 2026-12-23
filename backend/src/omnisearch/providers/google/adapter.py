"""Google Search: no permitted full-web integration is available to new customers.

Verified from Google's Custom Search JSON API overview (developers.google.com/custom-search/v1/overview):
the API is closed to new customers and existing customers must migrate by 2027-01-01. Vertex AI Search
covers up to 50 domains only; full-web search requires contacting Google. Scraping google.com is not done.
"""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class GoogleAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="google",
        name="Google Search",
        category=ProviderCategory.TRADITIONAL,
        description="Google web index.",
        capabilities=frozenset(),  # nothing is executable, so nothing is advertised
        docs_url="https://developers.google.com/custom-search/v1/overview",
        default_status=ProviderStatus.INTEGRATION_RESTRICTED,
        status_reason=(
            "Google's Custom Search JSON API is closed to new customers and shuts down on 2027-01-01. "
            "Full-web search requires a direct agreement with Google. OmniSearch does not scrape Google results."
        ),
        requires_credential=False,
    )
