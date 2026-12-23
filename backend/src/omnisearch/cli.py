"""Command-line entry point for exercising the core against real providers.

Keys are read from environment variables ``OMNISEARCH_KEY_<PROVIDER>`` (e.g. OMNISEARCH_KEY_BRAVE).
They are never printed. This is a developer tool; the product UI/API sit on top of the same core.

    omnisearch providers
    omnisearch search --provider brave "multi-agent frameworks"
    omnisearch compare --providers brave,exa "multi-agent frameworks"
    omnisearch recommend "find recent research papers about multi-agent AI frameworks"
    omnisearch estimate --provider brave --product brave_search --requests 10000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from omnisearch.analysis.compare import compare_responses
from omnisearch.domain.models import ProviderResponse, SearchRequest
from omnisearch.orchestration.executor import SearchExecutor
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from omnisearch.providers.transport import UrllibTransport
from omnisearch.routing.intent import classify
from omnisearch.routing.recommend import ProviderProfile, recommend

DEFAULT_PRICING = Path(os.environ.get("OMNISEARCH_PRICING_FILE", Path(__file__).resolve().parents[2] / "config" / "pricing.json"))


def load_credentials(registry: ProviderRegistry, env: dict[str, str] | None = None) -> dict[str, Credential]:
    env = env if env is not None else dict(os.environ)
    creds: dict[str, Credential] = {}
    for pid in registry.ids():
        raw = env.get(f"OMNISEARCH_KEY_{pid.upper()}", "").strip()
        if raw:
            creds[pid] = Credential(raw)
    return creds


def _jsonable(resp: ProviderResponse) -> dict:
    d = asdict(resp)
    for k in ("response_type", "status", "error_kind"):
        v = d.get(k)
        d[k] = getattr(v, "value", v)
    return d


def _print_response(resp: ProviderResponse, cost: str) -> None:
    head = f"[{resp.provider}] {resp.status.value} {resp.metrics.latency_ms} ms, {len(resp.results)} results, cost: {cost}"
    print(head)
    if not resp.ok:
        print(f"  error ({resp.error_kind.value if resp.error_kind else 'unknown'}): {resp.error_message}")
        return
    if resp.answer:
        print(f"  AI-generated answer by {resp.answer.generated_by}: {resp.answer.text}")
    for r in resp.results:
        print(f"  {r.rank:>2}. {r.title}\n      {r.url}")
        if r.snippet:
            print(f"      {r.snippet[:200]}")


def _cost_str(book: PriceBook, resp: ProviderResponse) -> str:
    if resp.usage.requests == 0:
        return "not billed (request never reached the provider)"
    c = book.cost_of(resp.provider, resp.usage)
    if c.total is None:
        return f"unpriced ({c.note})"
    kind = "provider-reported" if c.basis == "provider_reported" else "list-price estimate"
    return f"${c.total:.5f} ({kind})"


async def _run(args: argparse.Namespace) -> int:
    registry = ProviderRegistry(UrllibTransport())
    creds = load_credentials(registry)
    book = PriceBook.from_file(DEFAULT_PRICING)

    if args.cmd == "providers":
        for a in registry.all():
            view = registry.status(a.id, ConnectionState(has_credential=a.id in creds))
            caps = ",".join(sorted(c.value for c in a.info.capabilities)) or "-"
            print(f"{a.id:<11} {a.info.category.value:<24} {view.status.value:<28} caps: {caps}")
            if view.status.value not in ("available", "api_key_required"):
                print(f"{'':<11} {view.detail}")
        return 0

    if args.cmd in ("search", "compare"):
        ids = [args.provider] if args.cmd == "search" else [p.strip() for p in args.providers.split(",") if p.strip()]
        req = SearchRequest(query=args.query, max_results=args.max_results, freshness=args.freshness, include_answer=args.answer)
        executor = SearchExecutor(registry)
        responses = await executor.compare(ids, req, creds)
        if args.json:
            print(json.dumps([_jsonable(r) for r in responses], indent=2, default=str))
        else:
            for r in responses:
                _print_response(r, _cost_str(book, r))
            if len(responses) > 1:
                cmp = compare_responses(responses)
                print(f"\ndistinct sources: {cmp.distinct_sources}, shared by 2+ providers: {cmp.common_sources}, duplicate share: {cmp.duplicate_percentage}%")
                for p in cmp.providers:
                    print(f"  {p.provider}: {p.result_count} results, {p.unique_sources} unique, domain diversity {p.domain_diversity}")
        return 0 if any(r.ok for r in responses) else 1

    if args.cmd == "recommend":
        intent = await classify(args.query)
        profiles = []
        for a in registry.all():
            profiles.append(
                ProviderProfile(
                    id=a.id, name=a.info.name, capabilities=a.info.capabilities,
                    executable=registry.is_executable(a.id), connected=a.id in creds,
                )
            )
        rec = recommend(intent, profiles)
        print(f"intent: {intent.intent.value} (confidence {intent.confidence}, source {intent.source}; signals: {', '.join(intent.signals) or 'none'})")
        for item in rec.recommended:
            print(f"  recommended {item.provider_id} score {item.score}: " + "; ".join(item.reasons))
        for item in rec.suitable_but_unavailable:
            print(f"  suitable    {item.provider_id} score {item.score}: " + "; ".join(item.reasons))
        print(rec.note)
        return 0

    if args.cmd == "estimate":
        for n in (1, 1000, 10000) if args.requests is None else (args.requests,):
            c = book.estimate(args.provider, args.product, n)
            print(f"{n} requests: " + (f"${c.total:.4f}".rstrip("0").rstrip(".") + f" ({c.basis}, list price)" if c.total is not None else f"unpriced: {c.note}"))
        return 0
    return 2


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omnisearch")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("providers")
    s = sub.add_parser("search")
    s.add_argument("--provider", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--providers", required=True, help="comma-separated provider ids")
    for sp in (s, c):
        sp.add_argument("query")
        sp.add_argument("--max-results", type=int, default=10)
        sp.add_argument("--freshness", choices=["day", "week", "month", "year"])
        sp.add_argument("--answer", action="store_true", help="request a provider-generated answer where supported")
        sp.add_argument("--json", action="store_true")
    r = sub.add_parser("recommend")
    r.add_argument("query")
    e = sub.add_parser("estimate")
    e.add_argument("--provider", required=True)
    e.add_argument("--product", required=True)
    e.add_argument("--requests", type=int)
    args = p.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
