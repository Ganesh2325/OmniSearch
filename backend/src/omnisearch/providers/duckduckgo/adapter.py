"""DuckDuckGo: only the Instant Answer API is public. It returns topic summaries and related topics,
not organic result listings, so it must never be presented as a full search engine."""

from omnisearch.domain.models import ProviderCategory, ProviderStatus
from omnisearch.providers.base import ProviderInfo, RestrictedAdapter


class DuckDuckGoAdapter(RestrictedAdapter):
    info = ProviderInfo(
        id="duckduckgo",
        name="DuckDuckGo",
        category=ProviderCategory.TRADITIONAL,
        description="Privacy-focused search. Public API is limited to Instant Answers.",
        capabilities=frozenset(),
        docs_url="https://duckduckgo.com/duckduckgo-help-pages/results/",
        default_status=ProviderStatus.LIMITED_CAPABILITY,
        status_reason=(
            "DuckDuckGo exposes only an Instant Answer API (topic summaries), not organic result listings. "
            "An Instant Answer adapter is not implemented yet, so searches are disabled."
        ),
        requires_credential=False,
    )
