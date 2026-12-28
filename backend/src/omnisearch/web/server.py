"""Local web console for OmniSearch (standard library only).

A development and verification tool, not the production API. It binds to 127.0.0.1, reads provider keys from
environment variables (``OMNISEARCH_KEY_<PROVIDER>``), and never sends a key to the browser.

Protections: Host header allow-list (blocks DNS rebinding), same-origin check, JSON-only POSTs (blocks
cross-site form posts), body size cap, strict CSP, plain-text rendering of provider data.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import re
import sys
import threading
import time
import uuid
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from omnisearch.analysis.compare import compare_responses
from omnisearch.analysis.expand import template_queries
from omnisearch.analysis.recency import WINDOW_DAYS, detect_window
from omnisearch.analysis.recency import classify as classify_date
from omnisearch.cli import DEFAULT_PRICING, load_credentials
from omnisearch.domain.models import ErrorKind, ExecutionStatus, ProviderError, ProviderResponse, SearchRequest
from omnisearch.mcp.config import McpConfig
from omnisearch.orchestration.executor import ExecutorConfig, SearchExecutor
from omnisearch.orchestration.quota import QuotaExceeded, QuotaManager, QuotaPolicy
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Transport
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from omnisearch.providers.transport import UrllibTransport
from omnisearch.routing.intent import classify
from omnisearch.routing.recommend import ProviderProfile, recommend
from omnisearch.security.envfile import SERP, keys_from_mapping, load_keys, rescue_tracked_keys, save_key
from omnisearch.telemetry import CostInfo, Telemetry
from omnisearch.web.about import ABOUT
from omnisearch.web.logo import logo_url
from omnisearch.web.public import PublicConfig
from omnisearch.web.serialize import comparison_view, response_view

STATIC = Path(__file__).parent / "static"
MAX_BODY = 64 * 1024
MAX_SHARE_BODY = 512 * 1024
MAX_QUERY = 500
MAX_EXTRA_QUERIES = 3
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


class BadRequest(Exception):
    pass


class LoopRunner:
    """One event loop for the whole console. MCP sessions and their locks belong to a single loop, so requests
    arriving on different HTTP threads (parallel chats) must all run here."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, name="omnisearch-loop", daemon=True)
        self._thread.start()

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    def close(self) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(timeout=5)


PUBLIC_STATUS = {
    "available": "Ready to search.",
    "checking": "Checking…",
    "not_verified": "Not checked yet.",
    "coming_soon": "Coming soon.",
    "not_connected": "Not connected yet.",
}
UNAVAILABLE = "Not available right now."


def _log(text: str) -> None:
    """Technical detail for whoever runs the server. Keys are already redacted by the MCP client and adapter."""
    sys.stderr.write(text[:2000] + "\n")


class ConsoleApp:
    def __init__(
        self,
        env: dict[str, str] | None = None,
        pricing_file: Path | str = DEFAULT_PRICING,
        mcp_config: McpConfig | None = None,
        transport: Transport | None = None,
        telemetry: Telemetry | None = None,
        executor_config: ExecutorConfig | None = None,
        public: PublicConfig | None = None,
    ) -> None:
        transport = transport or UrllibTransport()
        self.registry = ProviderRegistry(transport, mcp_config)
        self.credentials = load_credentials(self.registry, env)
        self.executor = SearchExecutor(self.registry, config=executor_config)
        self.book = PriceBook.from_file(pricing_file)
        self.telemetry = telemetry or Telemetry()
        self.public = public or PublicConfig()
        daily = self.public.daily_limit if self.public.public else 3000
        keyed = self.public.keyed_daily_limit if self.public.public else 3000
        self.quota = QuotaManager(QuotaPolicy(max_requests_per_minute=120, max_requests_per_day=daily))
        self.keyed_quota = QuotaManager(QuotaPolicy(max_requests_per_minute=120, max_requests_per_day=keyed))
        self._quota_lock = threading.Lock()
        self.runner = LoopRunner()
        # An engine that worked last time is still verified after a restart; start_checks() then re-confirms it.
        self.tests: dict[str, tuple[bool, ErrorKind | None]] = {pid: (True, None) for pid in self.telemetry.last_successes()}
        self.checking: set[str] = set()

    # ---- helpers -------------------------------------------------------
    def _usable(self, adapter) -> bool:
        return adapter.executable and (adapter.info.credential_optional or adapter.id in self.credentials)

    def start_checks(self) -> None:
        """Test every usable engine in the background (connect and list tools; no search, no query sent)."""

        async def check(adapter) -> None:
            before = self.tests.get(adapter.id)
            try:
                ok, message, kind = await adapter.check_connection(self.credentials.get(adapter.id))
                _log(f"[{adapter.id}] ready" if ok else f"[{adapter.id}] start-up check failed: {message}")
                if self.tests.get(adapter.id) is before and not (ok and adapter.info.verify_by_search):
                    self.tests[adapter.id] = (ok, kind)  # a real search that finished meanwhile wins
            finally:
                self.checking.discard(adapter.id)

        for adapter in self.registry.all():
            if self._usable(adapter):
                self.checking.add(adapter.id)
                asyncio.run_coroutine_threadsafe(check(adapter), self.runner.loop)

    def _query(self, value, what: str = "Enter a search query") -> str:
        if not isinstance(value, str) or not value.strip():
            raise BadRequest(what)
        if len(value) > MAX_QUERY:
            raise BadRequest(f"Query is too long (max {MAX_QUERY} characters)")
        return value.strip()

    def _request(self, body: dict) -> tuple[SearchRequest, str | None, bool]:
        """Returns (request, time window or None, whether the window was detected from the wording)."""
        query = self._query(body.get("query"))
        n = body.get("max_results", 10)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 20:
            raise BadRequest("max_results must be an integer from 1 to 20")
        choice = body.get("freshness") or "auto"
        if choice not in ("auto", "any", *WINDOW_DAYS):
            raise BadRequest("freshness must be auto, any, day, week, month or year")
        window = detect_window(query) if choice == "auto" else None if choice == "any" else choice
        return SearchRequest(query=query, max_results=n, freshness=window), window, choice == "auto" and window is not None

    def _provider_id(self, value) -> str:
        if not isinstance(value, str) or value not in self.registry.ids():
            raise BadRequest("Unknown provider")
        return value

    def _reserve(self, provider_ids: list[str]) -> None:
        keyed = sum(1 for pid in provider_ids if pid in self.credentials)  # these spend the owner's quota
        try:
            with self._quota_lock:
                if keyed:
                    self.keyed_quota.check_and_reserve("all", keyed)
                self.quota.check_and_reserve("all", len(provider_ids))
        except QuotaExceeded as exc:
            raise BadRequest(exc.message) from exc

    def _observe(self, resp: ProviderResponse, mode: str, compare_id: str | None = None) -> None:
        """Record the execution and update the provider's verified state from what really happened."""
        c = response_view(resp, self.book)["cost"]
        self.telemetry.record(resp, CostInfo(c["amount_usd"], c["basis"]), mode, compare_id)
        if not resp.ok and resp.status != ExecutionStatus.SKIPPED:
            raw = resp.provider_data.get("raw_output")
            _log(f"[{resp.provider}] {resp.error_message}" + (f"\n  server output: {raw}" if raw else ""))
        if resp.status == ExecutionStatus.SUCCESS:
            self.tests[resp.provider] = (True, None)
        elif resp.error_kind in (ErrorKind.AUTH, ErrorKind.UPSTREAM, ErrorKind.NETWORK, ErrorKind.TIMEOUT, ErrorKind.NO_SEARCH_TOOL):
            self.tests[resp.provider] = (False, resp.error_kind)

    # ---- endpoints -----------------------------------------------------
    def providers(self) -> dict:
        out = []
        for a in self.registry.all():
            usable = self._usable(a)
            tested = self.tests.get(a.id)
            if usable:
                state = ConnectionState(a.id in self.credentials, tested[0] if tested else None, tested[1] if tested else None)
                status = self.registry.status(a.id, state).status.value
                if a.id in self.checking and status != "available":
                    status = "checking"
            else:
                status = "not_connected" if a.executable else "coming_soon"
            out.append({
                "id": a.id, "name": a.info.name, "category": a.info.category.value, "description": a.info.description,
                "capabilities": sorted(c.value for c in a.info.capabilities) if usable else [],
                "status": status, "status_detail": PUBLIC_STATUS.get(status, UNAVAILABLE), "executable": usable, "logo": logo_url(a.id), "about": ABOUT.get(a.id, ""),
            })
        return {"providers": out, "shared": self.public.public}

    def search(self, body: dict) -> dict:
        pid = self._provider_id(body.get("provider"))
        req, window, detected = self._request(body)
        extra = body.get("queries") or []
        if not isinstance(extra, list) or len(extra) > MAX_EXTRA_QUERIES:
            raise BadRequest(f"queries must be a list of at most {MAX_EXTRA_QUERIES} related queries")
        extra = [self._query(q, "Related queries must be non-empty text") for q in extra]
        compare_id = body.get("compare_id")
        if compare_id is not None and not (isinstance(compare_id, str) and re.fullmatch(r"[0-9a-f]{8,32}", compare_id)):
            raise BadRequest("Invalid compare_id")
        requests = [req, *(replace(req, query=q) for q in extra)]
        self._reserve([pid] * len(requests))

        async def run_all():
            return await asyncio.gather(*(self.executor.execute(pid, r, self.credentials.get(pid)) for r in requests))

        started = time.perf_counter()
        responses = self.runner.run(run_all())
        elapsed = int((time.perf_counter() - started) * 1000)
        for i, r in enumerate(responses):
            # Only the user's own query counts toward a comparison; related queries are extra measurements.
            self._observe(r, "compare" if compare_id else "single", compare_id if i == 0 else None)
        return self._merge(responses, requests, window, detected, elapsed)

    def _merge(self, responses, requests, window, detected, elapsed) -> dict:
        views = [response_view(r, self.book) for r in responses]
        ok = [i for i, r in enumerate(responses) if r.ok]
        out = dict(views[ok[0] if ok else 0])
        out["query"] = requests[0].query
        merged: list[dict] = []
        seen: set[str] = set()
        for i in ok:
            for item in views[i]["results"]:
                if item["canonical_url"] in seen:
                    continue
                seen.add(item["canonical_url"])
                merged.append({**item, "provider_rank": item["rank"], "rank": len(merged) + 1, "from_query": requests[i].query,
                               "recency": classify_date(item["published_at"], window) if window else None})
        out["results"] = merged
        costs = [v["cost"] for v in views]
        unknown = any(c["amount_usd"] is None for c in costs)
        out["cost"] = {**out["cost"], "amount_usd": None if unknown else sum(c["amount_usd"] for c in costs)}
        out["metrics"] = {**out["metrics"], "result_count": len(merged), "total_ms": elapsed, "calls": len(responses)}
        out["failed_queries"] = [{"query": requests[i].query, "message": r.error_message} for i, r in enumerate(responses) if not r.ok] if ok else []
        out["window"] = window
        out["window_detected"] = detected
        return out

    def compare(self, body: dict) -> dict:
        ids = body.get("providers")
        if not isinstance(ids, list) or len({*ids}) < 2:
            raise BadRequest("Select at least two providers to compare")
        ids = [self._provider_id(i) for i in dict.fromkeys(ids)]
        req, _, _ = self._request(body)
        self._reserve(ids)
        responses = self.runner.run(self.executor.compare(ids, req, self.credentials))
        cid = uuid.uuid4().hex
        for r in responses:
            self._observe(r, "compare", cid)
        return {"responses": [response_view(r, self.book) for r in responses], "comparison": comparison_view(compare_responses(responses))}

    def expand(self, body: dict) -> dict:
        return {"queries": template_queries(self._query(body.get("query")))}

    def recommend(self, body: dict) -> dict:
        query = self._query(body.get("query"), "Enter a problem statement")
        intent = self.runner.run(classify(query))
        profiles = [ProviderProfile(a.id, a.info.name, a.info.capabilities, self._usable(a), self._usable(a)) for a in self.registry.all()]
        rec = recommend(intent, profiles)

        def fmt(items):
            return [{"provider": r.provider_id, "score": r.score, "reasons": list(r.reasons)} for r in items]

        return {
            "intent": {"name": intent.intent.value, "confidence": intent.confidence, "signals": list(intent.signals), "source": intent.source},
            "recommended": fmt(rec.recommended), "suitable_but_unavailable": fmt(rec.suitable_but_unavailable), "note": rec.note,
        }

    def test_connection(self, body: dict) -> dict:
        pid = self._provider_id(body.get("provider"))
        adapter = self.registry.get(pid)
        if not self._usable(adapter):
            return {"ok": False, "message": PUBLIC_STATUS["not_connected" if adapter.executable else "coming_soon"]}
        ok, message, kind = self.runner.run(adapter.check_connection(self.credentials.get(pid)))  # type: ignore[arg-type]
        if not ok:
            _log(f"[{pid}] {message}")
        elif adapter.info.verify_by_search:
            return {"ok": ok, "message": "Reachable. Run a search to confirm."}  # reachability alone must not mark it ready
        self.tests[pid] = (ok, kind)
        return {"ok": ok, "message": PUBLIC_STATUS["available"] if ok else UNAVAILABLE}

    def analytics(self, query: dict[str, str]) -> dict:
        days = query.get("days", "")
        since = time.time() - int(days) * 86400 if days.isdigit() and int(days) > 0 else None
        data = self.telemetry.summary(since)
        names = {a.id: a.info.name for a in self.registry.all()}
        for p in data["providers"]:
            p["name"] = names.get(p["provider"], p["provider"])
        for p in data["coverage"]["providers"]:
            p["name"] = names.get(p["provider"], p["provider"])
        data["quality_scores"] = None
        data["quality_note"] = (
            "Relevance, accuracy and ranking scores need human-reviewed benchmark judgments. None have been run, so none are shown. "
            "In Compare mode you can rate results yourself."
        )
        return data

    def clear_analytics(self, body: dict) -> dict:
        if self.public.public:
            raise BadRequest("Clearing data is turned off on a shared server")
        self.telemetry.clear()
        return {"ok": True}

    def share_chat(self, body: dict) -> dict:
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            raise BadRequest("Chat title is required")
        turns = body.get("turns")
        if not isinstance(turns, list) or not turns:
            raise BadRequest("Chat has no searches to share")
        if not all(isinstance(t, dict) and isinstance(t.get("query"), str) and isinstance(t.get("runs"), dict) for t in turns):
            raise BadRequest("Invalid chat payload")
        raw_id = body.get("id")
        if raw_id is not None and (not isinstance(raw_id, str) or not re.fullmatch(r"[0-9a-f]{8,32}", raw_id)):
            raise BadRequest("Invalid share id")
        share_id = raw_id or uuid.uuid4().hex[:16]
        self.telemetry.save_share(share_id, title.strip()[:200], turns[:50])
        return {"id": share_id, "path": f"/?share={share_id}"}

    def get_shared_chat(self, query: dict[str, str]) -> dict | None:
        share_id = (query.get("id") or "").strip()
        if not re.fullmatch(r"[0-9a-f]{8,32}", share_id):
            raise BadRequest("Invalid share id")
        return self.telemetry.get_share(share_id)

    def estimate(self, query: dict[str, str]) -> dict:
        provider, product = query.get("provider", ""), query.get("product", "")
        out = {}
        for n in (1, 1000, 10000):
            c = self.book.estimate(provider, product, n)
            out[str(n)] = {"amount_usd": float(c.total) if c.total is not None else None, "basis": c.basis, "note": c.note}
        return out


def make_handler(app: ConsoleApp):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OmniSearchConsole"
        protocol_version = "HTTP/1.1"
        timeout = 60  # drop connections that stall

        def log_message(self, fmt, *args):  # never log query strings or bodies
            cmd = getattr(self, "command", "-")
            path = urlsplit(getattr(self, "path", "") or "").path
            sys.stderr.write(f"{cmd} {path} -> {args[1] if len(args) > 1 else ''}\n")

        # ---- plumbing
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if status >= 400 and self.command == "POST":
                # An error may be sent before the body is read; close so leftover bytes are not parsed as a new request.
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

        def _signed_in(self) -> bool:
            header = self.headers.get("Authorization")
            if app.public.authorized(header):
                return True
            if header:
                time.sleep(1)  # slow down password guessing
            body = b'{"error": "Sign in required"}'
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Basic realm="OmniSearch", charset="UTF-8"')
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            self.wfile.write(body)
            return False

        def _host_ok(self) -> bool:
            allowed_hosts = self.server.allowed_hosts  # type: ignore[attr-defined]
            if (self.headers.get("Host") or "").lower() not in allowed_hosts:
                self._json(HTTPStatus.FORBIDDEN, {"error": "Host not allowed"})
                return False
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc.lower() not in allowed_hosts:
                self._json(HTTPStatus.FORBIDDEN, {"error": "Cross-origin request blocked"})
                return False
            return True

        # ---- routes
        def do_GET(self):
            parts = urlsplit(self.path)
            if parts.path == "/healthz":  # hosting health check: no data, no sign-in
                return self._send(200, b"ok", "text/plain")
            if not self._host_ok() or not self._signed_in():
                return
            if parts.path in ("/", "/index.html"):
                return self._static("index.html")
            if parts.path in ("/app.js", "/chat.js", "/app.css"):
                return self._static(parts.path[1:])
            if parts.path.startswith("/logos/") and parts.path.endswith((".svg", ".png", ".ico")):
                name = parts.path[len("/logos/"):]
                if "/" not in name and "\\" not in name and (STATIC / "logos" / name).is_file():
                    return self._static(f"logos/{name}")
                return self._json(404, {"error": "Not found"})
            if parts.path == "/api/providers":
                return self._json(200, app.providers())
            if parts.path == "/api/analytics":
                from urllib.parse import parse_qsl
                return self._json(200, app.analytics(dict(parse_qsl(parts.query))))
            if parts.path == "/api/estimate":
                from urllib.parse import parse_qsl
                return self._json(200, app.estimate(dict(parse_qsl(parts.query))))
            if parts.path == "/api/chats/share":
                from urllib.parse import parse_qsl
                try:
                    shared = app.get_shared_chat(dict(parse_qsl(parts.query)))
                except BadRequest as exc:
                    return self._json(400, {"error": str(exc)})
                if shared is None:
                    return self._json(404, {"error": "Shared chat not found"})
                return self._json(200, shared)
            self._json(404, {"error": "Not found"})

        def do_POST(self):
            if not self._host_ok() or not self._signed_in():
                return
            path = urlsplit(self.path).path
            routes = {"/api/search": app.search, "/api/compare": app.compare, "/api/recommend": app.recommend, "/api/providers/test": app.test_connection, "/api/analytics/clear": app.clear_analytics,
                      "/api/expand": app.expand, "/api/chats/share": app.share_chat}
            fn = routes.get(path)
            if fn is None:
                return self._json(404, {"error": "Not found"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json(415, {"error": "Content-Type must be application/json"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"error": "Bad Content-Length"})
            cap = MAX_SHARE_BODY if path == "/api/chats/share" else MAX_BODY
            if length <= 0 or length > cap:
                return self._json(413 if length > cap else 400, {"error": "Request body missing or too large"})
            try:
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "Body must be a JSON object"})
            try:
                self._json(200, fn(body))
            except BadRequest as exc:
                self._json(400, {"error": str(exc)})
            except ProviderError as exc:
                self._json(502, {"error": exc.message})
            except Exception:  # never leak internals
                sys.stderr.write("internal error handling request\n")
                self._json(500, {"error": "Internal error"})

        def _static(self, name: str) -> None:
            path = STATIC / name
            self._send(200, path.read_bytes(), CONTENT_TYPES[path.suffix])

    return Handler


def serve(host: str, port: int, public: PublicConfig | None = None, **app_kwargs) -> ThreadingHTTPServer:
    app = ConsoleApp(public=public, **app_kwargs)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    bound = httpd.server_address[1]
    names = app.public.hosts
    httpd.allowed_hosts = {f"localhost:{bound}", f"127.0.0.1:{bound}", *names, *(f"{n}:443" for n in names)}  # type: ignore[attr-defined]
    httpd.app = app  # type: ignore[attr-defined]
    return httpd


SERP_ENGINES = "Google, Bing, Yahoo, DuckDuckGo and Brave"


def prepare_keys(interactive: bool, ask=getpass.getpass, say=print) -> None:
    """Before start: rescue keys typed into tracked files, and ask for the SerpApi key if none is found."""
    for note in rescue_tracked_keys():
        say(note)
    if SERP in {**load_keys(), **keys_from_mapping(os.environ)}:
        return
    if interactive:
        for _ in range(3):
            value = ask(f"Paste your SerpApi key or link to turn on {SERP_ENGINES} (hidden; press Enter to skip): ")
            if not value.strip():
                break
            try:
                say(f"Saved to {save_key(SERP, value)} (git ignores it). You will not be asked again.")
                return
            except ValueError as exc:
                say(f"Not saved: {exc}")
    say(f"No SerpApi key found: {SERP_ENGINES} will show 'Not connected'.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omnisearch.web", description="Local OmniSearch console (real providers only)")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    args = p.parse_args(argv)
    prepare_keys(sys.stdin.isatty() and sys.stdout.isatty())
    public = PublicConfig.from_env(os.environ)
    if public.problem():
        print(public.problem(), file=sys.stderr)
        return 2
    httpd = serve("0.0.0.0" if public.public else "127.0.0.1", args.port, public=public)
    app: ConsoleApp = httpd.app  # type: ignore[attr-defined]
    app.start_checks()
    keys = list(app.credentials)
    where = ", ".join(f"https://{h}" for h in public.hosts) or f"http://localhost:{httpd.server_address[1]}"
    print(f"OmniSearch console: {where}\n"
          f"  keys found for: {', '.join(keys) or 'none (free engines only)'}\n"
          f"  telemetry file: {app.telemetry.path}\nPress Ctrl+C to stop.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
