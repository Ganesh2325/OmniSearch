"""Command-line entry point for exercising the core against real providers.

Keys are read from environment variables ``OMNISEARCH_KEY_<PROVIDER>`` (e.g. OMNISEARCH_KEY_BRAVE).
They are never printed. This is a developer tool; the product UI/API sit on top of the same core.

    omnisearch providers
    omnisearch search --provider brave "multi-agent frameworks"
    omnisearch compare --providers brave,exa "multi-agent frameworks"
    omnisearch recommend "find recent research papers about multi-agent AI frameworks"
    omnisearch estimate --provider brave --product brave_search --requests 10000

    omnisearch mcp search duckduckgo              # look servers up in the official MCP registry
    omnisearch mcp tools exa                      # connect to a pinned server and list its real tools and parameters
    omnisearch mcp verify                         # check every pin against the registry
    omnisearch mcp pin duckduckgo --registry-name NAME --url URL --search-tool TOOL --yes
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path

from omnisearch.analysis.compare import compare_responses
from omnisearch.domain.models import ProviderError, ProviderResponse, SearchRequest
from omnisearch.mcp.adapter import McpSearchAdapter
from omnisearch.mcp.client import McpClient
from omnisearch.mcp.config import AuthConfig, McpConfigError, McpServerConfig
from omnisearch.mcp.registry import RegistryClient
from omnisearch.orchestration.executor import SearchExecutor
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from omnisearch.providers.transport import UrllibTransport
from omnisearch.routing.intent import classify
from omnisearch.routing.recommend import ProviderProfile, recommend
from omnisearch.security.envfile import keys_from_mapping, keys_from_text, load_keys, save_key
from omnisearch.web.logo import BRAND_SITES, LogoError, fetch_logo

DEFAULT_PRICING = Path(os.environ.get("OMNISEARCH_PRICING_FILE", Path(__file__).resolve().parents[2] / "config" / "pricing.json"))


def load_credentials(registry: ProviderRegistry, env: dict[str, str] | None = None) -> dict[str, Credential]:
    if env is None:  # .env file first, real environment variables override it
        env = {**load_keys(), **keys_from_mapping(os.environ)}
    creds: dict[str, Credential] = {}
    for pid in registry.ids():
        shared = registry.get(pid).info.key_env  # e.g. one marketplace key for several engines
        raw = env.get(f"OMNISEARCH_KEY_{pid.upper()}", "").strip() or (env.get(shared, "").strip() if shared else "")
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

    if args.cmd == "mcp":
        return await _run_mcp(args, registry, creds)

    if args.cmd == "import-keys":
        return _import_keys()

    if args.cmd == "check":
        return await _check(registry, creds)

    if args.cmd == "set-key":
        if args.provider == "serpapi":  # one key for Google, Bing, Yahoo, DuckDuckGo and Brave
            name, label = "OMNISEARCH_KEY_SERPAPI", "SerpApi"
        else:
            info = registry.get(args.provider).info
            name, label = info.key_env or f"OMNISEARCH_KEY_{info.id.upper()}", info.name
        try:
            path = save_key(name, getpass.getpass(f"Paste the {label} API key or connection URL (it will not be shown): "))
        except ValueError as exc:
            print(f"Not saved: {exc}")
            return 1
        print(f"Saved {name} to {path} (git-ignored). Restart the console.")
        return 0

    if args.cmd == "fetch-logo":
        try:
            print(f"Saved {await fetch_logo(args.provider, UrllibTransport())}. Reload the page.")
            return 0
        except (LogoError, ProviderError) as exc:
            print(f"Could not fetch the logo: {getattr(exc, 'message', exc)}")
            print(f"Save it by hand from {BRAND_SITES[args.provider]} as backend/src/omnisearch/web/static/logos/{args.provider}.svg (or .png).")
            return 1

    if args.cmd == "estimate":
        for n in (1, 1000, 10000) if args.requests is None else (args.requests,):
            c = book.estimate(args.provider, args.product, n)
            print(f"{n} requests: " + (f"${c.total:.4f}".rstrip("0").rstrip(".") + f" ({c.basis}, list price)" if c.total is not None else f"unpriced: {c.note}"))
        return 0
    return 2


def _read_pasted_lines() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.read()
    print("Paste your key lines (NAME=key). Nothing is shown as you paste. Press Enter on an empty line to finish.")
    lines: list[str] = []
    while True:
        line = getpass.getpass("")
        if not line.strip():
            return "\n".join(lines)
        lines.append(line)


def _import_keys() -> int:
    saved, path = [], None
    for name, value in keys_from_text(_read_pasted_lines()).items():
        try:
            path = save_key(name, value)
            saved.append(name)
        except ValueError as exc:
            print(f"Not saved: {name}: {exc}")
    if not saved:
        print("No keys found. Each line must look like OMNISEARCH_KEY_SERPAPI=your-key")
        return 1
    print(f"Saved {', '.join(saved)} to {path} (git ignores it).")
    return 0


async def _check(registry: ProviderRegistry, creds: dict[str, Credential]) -> int:
    """Run one real search on every engine that can be used and say what happened. Never prints a key."""
    ready = [a.id for a in registry.all() if a.executable and (a.info.credential_optional or a.id in creds)]
    print(f"Testing {len(ready)} engines with one search each...")
    responses = await SearchExecutor(registry).compare(ready, SearchRequest(query="coffee", max_results=3), creds)
    failed = 0
    for r in responses:
        if r.ok and r.results:
            print(f"  {r.provider:<11} OK      {len(r.results)} results, for example {r.results[0].url}")
            continue
        failed += 1
        print(f"  {r.provider:<11} FAILED  {r.error_message or 'the search returned no results'}")
        if r.provider_data.get("raw_output"):
            print(f"{'':<14}reply: {r.provider_data['raw_output'][:600]}")
    for a in registry.all():
        if a.executable and a.id not in ready:
            print(f"  {a.id:<11} NOT CONNECTED (no key)")
    return 1 if failed else 0


async def _run_mcp(args: argparse.Namespace, registry: ProviderRegistry, creds: dict[str, Credential]) -> int:
    transport = UrllibTransport()
    reg = RegistryClient(transport)
    cfg_store = registry.mcp_config
    try:
        if args.mcp_cmd == "search":
            entries = await reg.search(args.query, args.limit)
            if not entries:
                print("No servers found.")
            for e in entries:
                print(f"{e.name}  v{e.version}\n  {e.description}")
                if e.repository:
                    print(f"  repo: {e.repository}")
                for r in e.remotes:
                    print(f"  remote ({r.type}): {r.url}" + (f"  headers: {', '.join(r.headers)}" if r.headers else ""))
                for p in e.packages:
                    print(f"  local package (not supported, runs third-party code): {p}")
                if not e.remotes:
                    print("  not usable here: no hosted remote")
            print("\nRegistry entries are untrusted. Review the repository and terms before pinning.")
            return 0
        if args.mcp_cmd == "tools":
            adapter = registry.get(args.id)
            if not isinstance(adapter, McpSearchAdapter) or not adapter.server.url:
                print(f"{args.id} has no MCP server pinned.")
                return 1
            cred = creds.get(args.id)
            headers = {adapter.server.auth.header: f"{adapter.server.auth.scheme} {cred.reveal()}".strip()} if cred else dict(adapter.server.keyless_headers)
            url = adapter.server.url if cred else adapter.server.keyless_url or adapter.server.url
            client = McpClient(transport, url, adapter.info.name, headers)
            tools = await client.ensure_ready()
            print(f"{adapter.info.name}: {client.server_info.get('name', '?')} at {url}  ({'with key' if cred else 'keyless'})")
            for t in tools.values():
                props = t.input_schema.get("properties") or {}
                req = set(t.input_schema.get("required") or [])
                print(f"  {t.name}({', '.join(k + ('*' if k in req else '') for k in props)})  {t.description[:100]}")
            want = adapter.server.search_tools
            print("configured search_tools:", list(want), "->", "OK" if any(w in tools for w in want) else "NOT FOUND, update config/mcp_servers.json")
            return 0
        if args.mcp_cmd == "verify":
            bad = 0
            for c in cfg_store.all():
                if not c.url:
                    print(f"{c.id:11} not pinned")
                    continue
                if not c.registry_name:
                    print(f"{c.id:11} no registry_name recorded (source: {c.source or 'none'}); cannot verify against the registry")
                    continue
                ok, msg = await reg.verify(c)
                bad += 0 if ok else 1
                print(f"{c.id:11} {'OK  ' if ok else 'FAIL'} {msg}")
            return 1 if bad else 0
        if args.mcp_cmd == "set-tool":
            current = cfg_store.get(args.id)
            if not current.url:
                print(f"{args.id} has no MCP server pinned.")
                return 1
            cfg_store.pin(replace(current, search_tools=(args.tool,)), allow_loopback=os.environ.get("OMNISEARCH_ALLOW_LOOPBACK_MCP") == "1")
            print(f"{args.id} will now use the tool '{args.tool}'. Restart the console.")
            return 0
        if args.mcp_cmd == "pin":
            found = [e for e in await reg.search(args.registry_name, 20) if e.name == args.registry_name]
            if not found:
                print(f"'{args.registry_name}' is not in the registry.")
                return 1
            entry = found[0]
            if args.url.rstrip("/") not in {r.url.rstrip("/") for r in entry.remotes}:
                print("That URL is not one of the registry's remotes for this server:")
                for r in entry.remotes:
                    print("  ", r.url)
                return 1
            print(f"About to pin {args.id} -> {args.url}\n  registry: {entry.name} v{entry.version}\n  {entry.description}\n  repo: {entry.repository}")
            if not args.yes:
                print("Re-run with --yes after reviewing the server and its terms. Search queries will be sent to it.")
                return 2
            from datetime import date
            cfg_store.pin(McpServerConfig(
                id=args.id, url=args.url, keyless=args.keyless, auth=AuthConfig(args.auth_header, args.auth_scheme),
                search_tools=tuple(args.search_tool), registry_name=entry.name, source="official MCP registry", verified_on=date.today().isoformat(),
                notes=f"Pinned from registry entry v{entry.version}; confirm tool names with `mcp tools {args.id}`.",
            ))
            print(f"Pinned. Run `mcp tools {args.id}` to confirm the tool names, then restart the console.")
            return 0
    except (McpConfigError, ProviderError) as exc:
        print(f"error: {getattr(exc, 'message', exc)}")
        return 1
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
    sk = sub.add_parser("set-key", help="save an API key to the local .env file without showing it")
    sk.add_argument("provider", choices=[*ProviderRegistry(UrllibTransport()).ids(), "serpapi"])
    sub.add_parser("import-keys", help="paste several NAME=key lines at once; they are saved to .env")
    sub.add_parser("check", help="run one search on every connected engine and report what works")
    fl = sub.add_parser("fetch-logo", help="download a provider's own icon from its website")
    fl.add_argument("provider", choices=sorted(BRAND_SITES))
    m = sub.add_parser("mcp", help="work with MCP servers and the official registry")
    msub = m.add_subparsers(dest="mcp_cmd", required=True)
    ms = msub.add_parser("search")
    ms.add_argument("query")
    ms.add_argument("--limit", type=int, default=10)
    mt = msub.add_parser("tools")
    mt.add_argument("id")
    msub.add_parser("verify")
    mset = msub.add_parser("set-tool")
    mset.add_argument("id")
    mset.add_argument("tool")
    mp = msub.add_parser("pin")
    mp.add_argument("id")
    mp.add_argument("--registry-name", required=True)
    mp.add_argument("--url", required=True)
    mp.add_argument("--search-tool", action="append", required=True)
    mp.add_argument("--keyless", action="store_true")
    mp.add_argument("--auth-header", default="Authorization")
    mp.add_argument("--auth-scheme", default="Bearer")
    mp.add_argument("--yes", action="store_true")
    args = p.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
