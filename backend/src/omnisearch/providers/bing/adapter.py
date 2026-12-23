"""Bing: the Bing Search APIs were retired on 2025-08-11 (Microsoft Lifecycle announcement).

The successor, Grounding with Bing Search in Azure AI Agents, returns a model-written answer inside Azure
rather than raw result listings, so it cannot back a raw-results provider here.
"""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class BingAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="bing",
        name="Microsoft Bing",
        category=ProviderCategory.TRADITIONAL,
        description="Bing web index.",
        capabilities=frozenset(),  # nothing is executable, so nothing is advertised
        docs_url="https://learn.microsoft.com/en-us/lifecycle/announcements/bing-search-api-retirement",
        default_status=ProviderStatus.INTEGRATION_RESTRICTED,
        status_reason=(
            "The Bing Search APIs were retired on 2025-08-11. The Microsoft successor, Grounding with Bing Search, "
            "runs inside Azure AI Agents and returns generated answers, not raw result listings."
        ),
        requires_credential=False,
    )
