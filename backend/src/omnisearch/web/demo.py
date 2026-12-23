"""Demonstration transport for ``--demo`` mode. NOT real search data.

It answers the four real adapters' URLs with canned payloads in each provider's native response
shape, so the UI can be checked without API keys. Every title starts with "[DEMO]" and every
response is flagged ``is_demo`` by the server. Put "simulate-error:exa" (or another provider id) in a
query to make that one provider fail while the others succeed.
"""

from __future__ import annotations

import json
import re

from omnisearch.providers.base import HttpRequest, HttpResponse
from omnisearch.providers.brave.adapter import BraveAdapter
from omnisearch.providers.exa.adapter import ExaAdapter
from omnisearch.providers.parallel.adapter import ParallelAdapter
from omnisearch.providers.tavily.adapter import TavilyAdapter

CORPUS = [
    ("https://example.com/guide", "Guide"),
    ("https://example.org/paper-1", "Research paper"),
    ("https://docs.example.net/reference", "Reference docs"),
    ("https://blog.example.com/post", "Blog post"),
    ("https://news.example.org/story", "News story"),
    ("https://wiki.example.net/Topic", "Encyclopedia entry"),
    ("https://example.io/tool", "Tool page"),
    ("https://example.dev/tutorial", "Tutorial"),
]
PICKS = {"brave": [0, 1, 2, 3, 4, 5], "exa": [7, 1, 6, 2, 5], "tavily": [1, 3, 5, 7, 0], "parallel": [4, 2, 6, 1]}
LATENCY_NOTE = "demo"


def _items(provider: str, query: str):
    return [(CORPUS[i][0], f"[DEMO] {CORPUS[i][1]} about {query}") for i in PICKS[provider]]


def _fails(provider: str, query: str) -> bool:
    return provider in re.findall(r"simulate-error:(\w+)", query)


def _resp(payload, status=200):
    return HttpResponse(status, {}, json.dumps(payload).encode())


class DemoTransport:
    async def send(self, request: HttpRequest, timeout: float) -> HttpResponse:
        body = request.json_body or {}
        params = request.params or {}
        if request.url == BraveAdapter.base_url:
            q, n = params.get("q", ""), int(params.get("count", 10))
            if _fails("brave", q):
                return _resp({"error": "demo outage"}, 503)
            rows = [{"title": f"{t} <strong>(demo)</strong>", "url": u, "description": f"Demo snippet with <strong>{q}</strong> markup.",
                     "meta_url": {"hostname": u.split('/')[2]}} for u, t in _items("brave", q)[:n]]
            return _resp({"query": {"more_results_available": False}, "web": {"results": rows}})
        if request.url == ExaAdapter.base_url:
            q, n = body.get("query", ""), int(body.get("numResults", 10))
            if _fails("exa", q):
                return _resp({"error": "demo outage"}, 503)
            rows = [{"id": u, "title": t, "url": u, "publishedDate": "2025-01-15T00:00:00.000Z", "score": round(0.9 - i * 0.07, 2),
                     "highlights": [f"Demo highlight for '{q}'."]} for i, (u, t) in enumerate(_items("exa", q)[:n])]
            return _resp({"requestId": "demo", "searchType": "auto", "results": rows, "costDollars": {"total": 0.007}})
        if request.url == TavilyAdapter.base_url:
            q, n = body.get("query", ""), int(body.get("max_results", 10))
            if _fails("tavily", q):
                return _resp({"error": "demo outage"}, 503)
            rows = [{"title": t, "url": u, "content": f"Demo extracted passage for '{q}'.", "score": round(0.95 - i * 0.1, 2)}
                    for i, (u, t) in enumerate(_items("tavily", q)[:n])]
            out = {"query": q, "results": rows, "usage": {"credits": 1}, "request_id": "demo"}
            if body.get("include_answer"):
                out["answer"] = f"[DEMO] This is a canned answer for '{q}'. It is not real."
            return _resp(out)
        if request.url == ParallelAdapter.base_url:
            q = (body.get("search_queries") or [""])[0]
            if _fails("parallel", q):
                return _resp({"error": "demo outage"}, 503)
            n = int((body.get("advanced_settings") or {}).get("max_results", 10))
            rows = [{"url": u, "title": t, "publish_date": "2025-02-01", "excerpts": [f"Demo excerpt one for '{q}'.", "Demo excerpt two."]}
                    for u, t in _items("parallel", q)[:n]]
            return _resp({"search_id": "demo", "results": rows})
        return _resp({"error": "unknown demo endpoint"}, 404)
