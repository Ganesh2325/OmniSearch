"""SerpApi's MCP server (https://mcp.serpapi.com/mcp): one ``search`` tool, many engines.

The tool takes ``params`` (SerpApi query parameters) and ``mode``. The key travels only in the Authorization
header. Only the organic listings are read: ads, related searches and other blocks are never shown as results.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from omnisearch.domain.models import ErrorKind, ProviderError, SearchResult

RESULT_KEYS = ("organic_results", "news_results")  # the first non-empty one is used
_RATE = ("run out of searches", "rate limit", "too many requests", "throughput", "plan searches")
_AUTH = ("api key", "api_key", "unauthorized", "forbidden", "401", "403")


def build_arguments(tool_properties: dict[str, Any], options: dict[str, Any], engine: str, query: str, freshness: str | None) -> dict[str, Any]:
    if "params" not in tool_properties:
        declared = ", ".join(tool_properties) or "none"
        raise ProviderError(ErrorKind.NO_SEARCH_TOOL, f"SerpApi search tool has no 'params' argument (declares: {declared})", retryable=False)
    params: dict[str, Any] = {"engine": engine, options.get("query_param", "q"): query}
    value = (options.get("date_values") or {}).get(freshness or "")
    if value and options.get("date_param"):
        params[options["date_param"]] = value
    args: dict[str, Any] = {"params": params}
    if "mode" in tool_properties:
        args["mode"] = options.get("mode", "compact")
    return args


def _decode(value: Any) -> Any:
    """A JSON document from a string, or from the {"result": "<json>"} wrapper some MCP servers add."""
    if isinstance(value, dict) and set(value) == {"result"}:
        value = value["result"]
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _failure(message: str) -> ProviderError:
    low = message.lower()
    kind = ErrorKind.RATE_LIMIT if any(w in low for w in _RATE) else ErrorKind.AUTH if any(w in low for w in _AUTH) else ErrorKind.UPSTREAM
    return ProviderError(kind, f"SerpApi: {message[:300]}", retryable=False)


def is_unknown_engine(error: ProviderError) -> bool:
    low = error.message.lower()
    return "engine" in low and ("unsupported" in low or "unknown" in low or "invalid" in low)


def _explain_empty(doc: dict[str, Any]) -> None:
    """Tell whoever runs the server why a reply gave no results: field names and SerpApi's own message only."""
    items = next((doc[k] for k in RESULT_KEYS if isinstance(doc.get(k), list) and doc[k]), [])
    fields = sorted(items[0]) if items and isinstance(items[0], dict) else []
    sys.stderr.write(
        f"SerpApi reply had no usable results. sections={sorted(doc)} error={str(doc.get('error'))[:300]!r} "
        f"listed={len(items)} item_fields={fields}\n"
    )


def parse_result(result: dict[str, Any], max_results: int, link_base: str = "") -> list[SearchResult]:
    texts = [c["text"] for c in result.get("content") or [] if isinstance(c, dict) and isinstance(c.get("text"), str)]
    documents = [_decode(v) for v in [result.get("structuredContent"), *texts] if v is not None]
    if result.get("isError"):
        raise _failure(" ".join(texts) or "tool reported an error")
    for doc in documents:
        if not isinstance(doc, dict):
            continue
        for key in RESULT_KEYS:
            found = _results(doc.get(key), max_results, link_base)
            if found:
                return found
    for doc in documents:
        if isinstance(doc, str) and doc.lstrip().lower().startswith("error"):
            raise _failure(doc.strip())
        if isinstance(doc, dict):
            message = doc.get("error")
            if isinstance(message, str):
                if "returned any results" in message.lower():
                    _explain_empty(doc)
                    return []
                raise _failure(message)
            if "organic_results" in doc or "search_information" in doc:
                _explain_empty(doc)
                return []
    error = ProviderError(ErrorKind.PARSE, "SerpApi returned an unexpected reply", retryable=False)
    error.raw = "\n".join(texts)[:4000]  # type: ignore[attr-defined]
    raise error


def _results(items: Any, max_results: int, link_base: str) -> list[SearchResult]:
    out: list[SearchResult] = []
    seen: set[str] = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("link")
        if link_base and isinstance(url, str) and url.startswith("/") and not url.startswith("//"):
            url = link_base + url  # Brave lists redirect paths on its own site instead of the page address
        if not (isinstance(url, str) and url.startswith(("http://", "https://"))) or url in seen:
            continue
        seen.add(url)
        snippet = item.get("snippet")
        date = item.get("date")
        out.append(SearchResult(
            title=str(item.get("title") or url), url=url, rank=len(out) + 1,
            snippet=snippet if isinstance(snippet, str) else None,
            published_at=date if isinstance(date, str) else None,
            metadata={"position": item["position"]} if isinstance(item.get("position"), int) else {},
        ))
        if len(out) >= max_results:
            break
    return out
