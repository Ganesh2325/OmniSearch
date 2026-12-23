"""Local web console for OmniSearch (standard library only).

A development and verification tool, not the production API. It binds to 127.0.0.1, reads provider keys from
environment variables (``OMNISEARCH_KEY_<PROVIDER>``), and never sends a key to the browser.

Protections: Host header allow-list (blocks DNS rebinding), same-origin check, JSON-only POSTs (blocks
cross-site form posts), body size cap, strict CSP, plain-text rendering of provider data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from omnisearch.analysis.compare import compare_responses
from omnisearch.cli import DEFAULT_PRICING, load_credentials
from omnisearch.domain.models import ErrorKind, ProviderError, SearchRequest
from omnisearch.orchestration.executor import SearchExecutor
from omnisearch.orchestration.quota import QuotaExceeded, QuotaManager, QuotaPolicy
from omnisearch.pricing.book import PriceBook
from omnisearch.providers.base import Credential
from omnisearch.providers.registry import ConnectionState, ProviderRegistry
from omnisearch.providers.transport import UrllibTransport
from omnisearch.routing.intent import classify
from omnisearch.routing.recommend import ProviderProfile, recommend
from omnisearch.web.demo import DemoTransport
from omnisearch.web.serialize import comparison_view, response_view

STATIC = Path(__file__).parent / "static"
MAX_BODY = 32 * 1024
MAX_QUERY = 500
FRESHNESS = {"day", "week", "month", "year"}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


class BadRequest(Exception):
    pass


class ConsoleApp:
    def __init__(self, demo: bool = False, env: dict[str, str] | None = None, pricing_file: Path | str = DEFAULT_PRICING) -> None:
        self.demo = demo
        self.registry = ProviderRegistry(DemoTransport() if demo else UrllibTransport())
        if demo:
            self.credentials = {pid: Credential("demo-not-a-real-key") for pid in self.registry.ids() if self.registry.is_executable(pid)}
        else:
            self.credentials = load_credentials(self.registry, env)
        self.executor = SearchExecutor(self.registry)
        self.book = PriceBook.from_file(pricing_file)
        self.quota = QuotaManager(QuotaPolicy(max_requests_per_minute=60, max_requests_per_day=2000))
        self.tests: dict[str, tuple[bool, ErrorKind | None]] = {}

    # ---- helpers -------------------------------------------------------
    def _request(self, body: dict) -> SearchRequest:
        query = body.get("query")
        if not isinstance(query, str) or not query.strip():
            raise BadRequest("Enter a search query")
        if len(query) > MAX_QUERY:
            raise BadRequest(f"Query is too long (max {MAX_QUERY} characters)")
        n = body.get("max_results", 10)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 20:
            raise BadRequest("max_results must be an integer from 1 to 20")
        fresh = body.get("freshness") or None
        if fresh is not None and fresh not in FRESHNESS:
            raise BadRequest("freshness must be day, week, month or year")
        return SearchRequest(query=query.strip(), max_results=n, freshness=fresh, include_answer=bool(body.get("include_answer", False)))

    def _provider_id(self, value) -> str:
        if not isinstance(value, str) or value not in self.registry.ids():
            raise BadRequest("Unknown provider")
        return value

    def _reserve(self, count: int) -> None:
        try:
            self.quota.check_compare_size(count)
            self.quota.check_and_reserve("local", count)
        except QuotaExceeded as exc:
            raise BadRequest(exc.message) from exc

    # ---- endpoints -----------------------------------------------------
    def providers(self) -> dict:
        out = []
        for a in self.registry.all():
            tested = self.tests.get(a.id)
            state = ConnectionState(a.id in self.credentials and not self.demo, tested[0] if tested else None, tested[1] if tested else None)
            view = self.registry.status(a.id, state)
            out.append({
                "id": a.id, "name": a.info.name, "category": a.info.category.value, "description": a.info.description,
                "capabilities": sorted(c.value for c in a.info.capabilities), "supported_filters": sorted(a.info.supported_filters),
                "status": view.status.value, "status_detail": view.detail, "executable": self.registry.is_executable(a.id),
                "has_key": a.id in self.credentials and not self.demo, "docs_url": a.info.docs_url,
                "max_results_limit": a.info.max_results_limit, "rate_limit_note": a.info.rate_limit_note,
                "supports_answer": "grounded_ai_answer" in {c.value for c in a.info.capabilities},
            })
        return {"demo": self.demo, "providers": out}

    def search(self, body: dict) -> dict:
        pid = self._provider_id(body.get("provider"))
        req = self._request(body)
        self._reserve(1)
        resp = asyncio.run(self.executor.execute(pid, req, self.credentials.get(pid)))
        return response_view(resp, self.book, self.demo)

    def compare(self, body: dict) -> dict:
        ids = body.get("providers")
        if not isinstance(ids, list) or len({*ids}) < 2:
            raise BadRequest("Select at least two providers to compare")
        ids = [self._provider_id(i) for i in dict.fromkeys(ids)]
        req = self._request(body)
        self._reserve(len(ids))
        responses = asyncio.run(self.executor.compare(ids, req, self.credentials))
        return {"responses": [response_view(r, self.book, self.demo) for r in responses], "comparison": comparison_view(compare_responses(responses))}

    def recommend(self, body: dict) -> dict:
        query = body.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY:
            raise BadRequest("Enter a problem statement")
        intent = asyncio.run(classify(query))
        profiles = [ProviderProfile(a.id, a.info.name, a.info.capabilities, self.registry.is_executable(a.id), a.id in self.credentials) for a in self.registry.all()]
        rec = recommend(intent, profiles)
        fmt = lambda items: [{"provider": r.provider_id, "score": r.score, "reasons": list(r.reasons)} for r in items]  # noqa: E731
        return {
            "intent": {"name": intent.intent.value, "confidence": intent.confidence, "signals": list(intent.signals), "source": intent.source},
            "recommended": fmt(rec.recommended), "suitable_but_unavailable": fmt(rec.suitable_but_unavailable), "note": rec.note,
            "demo": self.demo,
        }

    def test_connection(self, body: dict) -> dict:
        pid = self._provider_id(body.get("provider"))
        if self.demo:
            return {"ok": False, "message": "Connection tests are disabled in demo mode: demo data must not create a Connected status."}
        adapter = self.registry.get(pid)
        cred = self.credentials.get(pid)
        if cred is None:
            return {"ok": False, "message": f"No key set. Export OMNISEARCH_KEY_{pid.upper()} and restart."}
        ok, message, kind = asyncio.run(adapter.check_connection(cred))
        self.tests[pid] = (ok, kind)
        return {"ok": ok, "message": message}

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

        def log_message(self, fmt, *args):  # never log query strings or bodies
            sys.stderr.write(f"{self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}\n")

        # ---- plumbing
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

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
            if not self._host_ok():
                return
            parts = urlsplit(self.path)
            if parts.path in ("/", "/index.html"):
                return self._static("index.html")
            if parts.path in ("/app.js", "/app.css"):
                return self._static(parts.path[1:])
            if parts.path.startswith("/logos/") and parts.path.endswith(".svg"):
                name = parts.path[len("/logos/"):]
                if "/" not in name and "\\" not in name and (STATIC / "logos" / name).is_file():
                    return self._static(f"logos/{name}")
                return self._json(404, {"error": "Not found"})
            if parts.path == "/api/providers":
                return self._json(200, app.providers())
            if parts.path == "/api/estimate":
                from urllib.parse import parse_qsl
                return self._json(200, app.estimate(dict(parse_qsl(parts.query))))
            self._json(404, {"error": "Not found"})

        def do_POST(self):
            if not self._host_ok():
                return
            routes = {"/api/search": app.search, "/api/compare": app.compare, "/api/recommend": app.recommend, "/api/providers/test": app.test_connection}
            fn = routes.get(urlsplit(self.path).path)
            if fn is None:
                return self._json(404, {"error": "Not found"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json(415, {"error": "Content-Type must be application/json"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"error": "Bad Content-Length"})
            if length <= 0 or length > MAX_BODY:
                return self._json(413 if length > MAX_BODY else 400, {"error": "Request body missing or too large"})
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


def serve(host: str, port: int, demo: bool) -> ThreadingHTTPServer:
    app = ConsoleApp(demo=demo)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    bound = httpd.server_address[1]
    httpd.allowed_hosts = {f"localhost:{bound}", f"127.0.0.1:{bound}"}  # type: ignore[attr-defined]
    httpd.app = app  # type: ignore[attr-defined]
    return httpd


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omnisearch.web", description="Local OmniSearch console")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    p.add_argument("--demo", action="store_true", help="use canned DEMO data instead of real provider APIs (no keys needed)")
    args = p.parse_args(argv)
    httpd = serve("127.0.0.1", args.port, args.demo)
    mode = "DEMO MODE (canned data, not real search results)" if args.demo else f"live mode, keys found for: {', '.join(httpd.app.credentials) or 'none'}"  # type: ignore[attr-defined]
    print(f"OmniSearch console: http://localhost:{httpd.server_address[1]}  [{mode}]\nPress Ctrl+C to stop.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
