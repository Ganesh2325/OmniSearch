"""JSON-safe views of core objects for the local web console."""

from __future__ import annotations

from typing import Any

from omnisearch.analysis.compare import Comparison, canonical_url
from omnisearch.domain.models import ProviderResponse
from omnisearch.pricing.book import PriceBook

# The screen never shows connection, key or protocol details. Full messages go to the server's terminal.
PUBLIC_ERRORS = {
    "rate_limit": "This engine is busy right now. Please try again in a moment.",
    "timeout": "This engine took too long to answer. Please try again.",
    "bad_request": "This engine could not run that search. Try rewording it.",
    "not_configured": "This engine is not available yet.",
    "unsupported": "This engine is not available yet.",
    "no_search_tool": "This engine is not available yet.",
}
PUBLIC_ERROR_DEFAULT = "This engine could not complete the search. Please try again later."


def public_error(kind: str | None) -> str | None:
    return PUBLIC_ERRORS.get(kind, PUBLIC_ERROR_DEFAULT) if kind else None


def cost_view(book: PriceBook, resp: ProviderResponse) -> dict[str, Any]:
    if resp.usage.requests == 0:
        return {"amount_usd": 0.0, "basis": "not_billed", "is_estimate": False, "note": "Request never reached the provider", "components": []}
    c = book.cost_of(resp.provider, resp.usage)
    return {
        "amount_usd": float(c.total) if c.total is not None else None,
        "basis": c.basis,
        "is_estimate": c.is_estimate,
        "note": c.note,
        "components": [{"component": x.component, "quantity": float(x.quantity), "unit_price": float(x.unit_price), "amount": float(x.amount),
                        "pricing_type": x.pricing_type} for x in c.components],
    }


def response_view(resp: ProviderResponse, book: PriceBook) -> dict[str, Any]:
    return {
        "provider": resp.provider,
        "query": resp.query,
        "execution_id": resp.execution_id,
        "response_type": resp.response_type.value,
        "status": resp.status.value,
        "error_kind": resp.error_kind.value if resp.error_kind else None,
        "error_message": public_error(resp.error_kind.value) if resp.error_kind else None,
        "results": [
            {"canonical_url": canonical_url(r.url), "rank": r.rank, "title": r.title, "url": r.url, "display_url": r.display_url, "snippet": r.snippet, "published_at": r.published_at,
             "favicon_url": r.favicon_url, "source_domain": r.source_domain, "highlights": r.highlights, "score": r.score, "metadata": r.metadata}
            for r in resp.results
        ],
        "answer": {"text": resp.answer.text, "generated_by": resp.answer.generated_by, "citations": resp.answer.citations} if resp.answer else None,
        "usage": {"requests": resp.usage.requests, "credits": resp.usage.credits, "input_tokens": resp.usage.input_tokens,
                  "output_tokens": resp.usage.output_tokens, "reported_cost_usd": resp.usage.reported_cost_usd},
        "metrics": {"latency_ms": resp.metrics.latency_ms, "result_count": resp.metrics.result_count, "attempts": resp.metrics.attempts},
        "cost": cost_view(book, resp),
        "next_page": resp.next_page,
    }


def comparison_view(c: Comparison) -> dict[str, Any]:
    return {
        "total_results": c.total_results,
        "distinct_sources": c.distinct_sources,
        "common_sources": c.common_sources,
        "duplicate_percentage": c.duplicate_percentage,
        "failed_providers": c.failed_providers,
        "overlap": [{"a": a, "b": b, "jaccard": v} for (a, b), v in c.overlap.items()],
        "providers": [vars(p) for p in c.providers],
        "merged": [{"url": m.result.url, "title": m.result.title, "snippet": m.result.snippet, "providers": m.providers, "ranks": m.ranks,
                    "consolidated_score": round(m.consolidated_score, 5)} for m in c.merged],
        "merged_note": "Consolidated order is computed by OmniSearch (reciprocal rank fusion). It is not any provider's ranking.",
    }
