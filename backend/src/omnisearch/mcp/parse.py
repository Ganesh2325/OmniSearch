"""Turn an MCP ``tools/call`` result into normalized search results.

MCP servers return free-form content, so there is no single schema. Strategy, in order:
1. ``structuredContent`` or JSON in a text block: find the list of objects that carry URLs;
2. ``Key: value`` blocks (``Title:``, ``URL:``, ...);
3. markdown links (``[title](url)``) with trailing text as the snippet.
If none of these yields a URL the caller gets a PARSE error that carries the raw output, never an empty
"success". Original text is kept as provided; only markup in titles is flattened to plain text.
"""

from __future__ import annotations

import json
import re
from typing import Any

from omnisearch.domain.models import ErrorKind, ProviderError, SearchResult
from omnisearch.providers.util import strip_html

SNIPPET_MAX = 600
CONTENT_KEEP = 20_000
RAW_KEEP = 20_000

URL_KEYS = ("url", "link", "href", "uri", "source_url", "sourceUrl")
TITLE_KEYS = ("title", "name", "heading", "headline")
SNIPPET_KEYS = ("snippet", "description", "summary", "excerpt", "abstract", "content", "text", "body", "markdown")
HIGHLIGHT_KEYS = ("highlights", "excerpts", "extra_snippets", "snippets")
DATE_KEYS = ("publishedDate", "published_date", "publish_date", "published", "date", "page_age", "age", "lastModified")
LIST_KEYS = ("results", "items", "web", "organic", "organic_results", "data", "pages", "sources", "hits", "documents")
FAVICON_KEYS = ("favicon", "favicon_url", "faviconUrl")

_NO_RESULTS = re.compile(r"\b(no|zero|0)\s+(search\s+)?(results|matches|pages)\b", re.I)
_MD_LINK = re.compile(r"\[([^\]]{1,300})\]\((https?://[^\s)]+)\)")
_BARE_URL = re.compile(r"https?://[^\s<>\")\]]+")
_KV = re.compile(r"^\s*[-*]?\s*([A-Za-z][A-Za-z _/-]{1,30}?)\s*:\s*(.*)$")
_KV_URL = {"url", "link", "source", "source url", "href"}
_KV_TITLE = {"title", "name", "headline"}
_KV_DATE = {"page age", "published", "published date", "publication date", "date", "publisheddate", "published at"}
_KV_SNIPPET = {"snippets", "summary", "description", "snippet", "text", "content", "excerpt", "highlights", "abstract"}


def _first(d: dict, keys: tuple[str, ...]) -> Any:
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _is_url(v: Any) -> bool:
    return isinstance(v, str) and v.startswith(("http://", "https://"))


def _find_result_list(obj: Any, depth: int = 0) -> list[dict] | None:
    if depth > 5:
        return None
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if dicts and sum(1 for x in dicts if _is_url(_first(x, URL_KEYS))) >= max(1, len(dicts) // 2):
            return dicts
        for x in obj:
            found = _find_result_list(x, depth + 1)
            if found:
                return found
    elif isinstance(obj, dict):
        for k in LIST_KEYS:
            if k in obj:
                found = _find_result_list(obj[k], depth + 1)
                if found:
                    return found
        for v in obj.values():
            found = _find_result_list(v, depth + 1)
            if found:
                return found
    return None


def _find_sections(obj: Any, depth: int = 0) -> dict[str, list[dict]] | None:
    """Some engines answer with separate ``web`` and ``news`` lists. Both must be kept."""
    if depth > 5 or not isinstance(obj, dict):
        return None
    found = {
        k: [x for x in obj[k] if isinstance(x, dict) and _is_url(_first(x, URL_KEYS))]
        for k in ("web", "news") if isinstance(obj.get(k), list)
    }
    if found.get("news"):
        return {k: v for k, v in found.items() if v}
    for value in obj.values():
        nested = _find_sections(value, depth + 1)
        if nested:
            return nested
    return None


def _build_payload(payload: Any, max_results: int) -> list[SearchResult]:
    """Results from one decoded payload. ``max_results`` applies per section when the engine splits web and news."""
    sections = _find_sections(payload)
    if not sections:
        return _build(_find_result_list(payload) or [], max_results)
    out: list[SearchResult] = []
    seen: set[str] = set()
    for name, items in sections.items():
        for r in _build(items, max_results):
            if r.url not in seen:
                seen.add(r.url)
                r.rank = len(out) + 1
                r.metadata["section"] = name
                out.append(r)
    return out


def _with_text(results: list[SearchResult]) -> int:
    return sum(1 for r in results if r.snippet)


def _from_object(item: dict, rank: int) -> SearchResult | None:
    url = _first(item, URL_KEYS)
    if not _is_url(url):
        return None
    title = _first(item, TITLE_KEYS)
    raw_snip = _first(item, SNIPPET_KEYS)
    snippet_src = raw_snip if isinstance(raw_snip, str) else None
    highlights = _first(item, HIGHLIGHT_KEYS)
    hl = [strip_html(x) or "" for x in highlights if isinstance(x, str)] if isinstance(highlights, list) else []
    if isinstance(highlights, str):
        hl = [highlights]
    hl = [x for x in hl if x]
    if snippet_src is None and hl:
        snippet_src = hl[0]
    date = _first(item, DATE_KEYS)
    meta: dict[str, Any] = {}
    used = set(URL_KEYS + TITLE_KEYS + HIGHLIGHT_KEYS + DATE_KEYS + FAVICON_KEYS)
    for k, v in item.items():
        if k in used or v is None or isinstance(v, (dict, list)) and not v:
            continue
        if isinstance(v, str):
            meta[k] = v[:2000]
        elif isinstance(v, (int, float, bool)) or (isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v)):
            meta[k] = v
    snippet = None
    if snippet_src:
        flat = strip_html(snippet_src) or ""
        if len(flat) > SNIPPET_MAX:
            meta["content"] = flat[:CONTENT_KEEP]
            meta["content_chars"] = len(flat)
            flat = flat[:SNIPPET_MAX].rstrip() + "…"
        snippet = flat or None
        meta.pop(next((k for k in SNIPPET_KEYS if item.get(k) is snippet_src), ""), None)
    score = item.get("score")
    return SearchResult(
        title=(strip_html(title) or url) if isinstance(title, str) and title.strip() else url,
        url=url, rank=rank, snippet=snippet,
        published_at=str(date) if date is not None and not isinstance(date, (dict, list)) else None,
        favicon_url=_first(item, FAVICON_KEYS) if _is_url(_first(item, FAVICON_KEYS)) else None,
        highlights=hl, score=float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else None, metadata=meta,
    )


def _from_key_value_text(text: str) -> list[dict]:
    """Blocks like ``Title: ...\\nURL: ...\\nPublished: ...``; a new block starts at a repeated key or blank line."""
    items: list[dict] = []
    cur: dict[str, Any] = {}
    last: str | None = None

    def flush() -> None:
        nonlocal cur, last
        if cur.get("url"):
            items.append(cur)
        cur, last = {}, None

    for line in text.splitlines():
        if not line.strip() or set(line.strip()) <= set("-=_*#"):
            if cur.get("url"):
                flush()
            continue
        m = _KV.match(line)
        key = m.group(1).strip().lower() if m else None
        if m and key in (_KV_URL | _KV_TITLE | _KV_DATE | _KV_SNIPPET | {"author"}):
            val = m.group(2).strip()
            if key in _KV_URL:
                if cur.get("url"):
                    flush()
                u = _BARE_URL.search(val)
                if u:
                    cur["url"] = u.group(0)
                last = None
            elif key in _KV_TITLE:
                if cur.get("title") and cur.get("url"):
                    flush()
                cur["title"], last = val, "title"
            elif key in _KV_DATE:
                cur["published_date"], last = val, None
            elif key == "author":
                cur["author"], last = val, None
            else:
                cur["text"] = (cur.get("text", "") + " " + val).strip()
                last = "text"
        elif last == "text":
            cur["text"] = (cur.get("text", "") + " " + line.strip().removeprefix("- ")).strip()
    flush()
    return items


def _from_markdown(text: str) -> list[dict]:
    items: list[dict] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for m in _MD_LINK.finditer(line):
            tail = line[m.end():].strip(" -–—:|")
            if not tail and i + 1 < len(lines) and not _MD_LINK.search(lines[i + 1]) and lines[i + 1].strip():
                tail = lines[i + 1].strip()
            items.append({"title": m.group(1), "url": m.group(2).rstrip(".,;"), **({"text": tail} if tail else {})})
    if items:
        return items
    for i, line in enumerate(lines):  # bare URLs, with the previous non-empty line as a title
        found_url = _BARE_URL.search(line)
        if found_url:
            m = found_url
            prev = next((x.strip() for x in reversed(lines[:i]) if x.strip() and not _BARE_URL.search(x)), "")
            items.append({"title": prev[:200] or m.group(0), "url": m.group(0).rstrip(".,;")})
    return items


def _texts(result: dict[str, Any]) -> list[str]:
    out = []
    for c in result.get("content") or []:
        if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str):
            out.append(c["text"])
    return out


def raw_output(result: dict[str, Any]) -> str:
    parts = _texts(result)
    if result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"])[:RAW_KEEP])
    return "\n\n".join(parts)[:RAW_KEEP]


def tool_error_text(result: dict[str, Any]) -> str | None:
    if result.get("isError"):
        return (" ".join(_texts(result)) or "tool reported an error")[:300]
    return None


_AUTH_WORDS = ("api key", "api-key", "apikey", "unauthor", "forbidden", "subscri", "sign up", "payment required", "insufficient", "invalid key")
_RATE_WORDS = ("rate limit", "rate_limit", "too many requests", "too many keyless", "too many", "quota")


def classify_message(text: str) -> ErrorKind:
    low = text.lower()
    if any(w in low for w in _RATE_WORDS):
        return ErrorKind.RATE_LIMIT
    if any(w in low for w in _AUTH_WORDS):
        return ErrorKind.AUTH
    return ErrorKind.UPSTREAM


def _decode_json(text: str) -> Any:
    """JSON from a text block, allowing a short preamble such as ``HTTP 200``."""
    stripped = text.strip()
    starts = [i for i in (stripped.find("{"), stripped.find("[")) if 0 <= i <= 200]
    if not starts:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(stripped[min(starts):])
    except json.JSONDecodeError:
        return None
    return value


def _error_envelope(obj: Any) -> str | None:
    """An error object must be reported as an error, even if it happens to carry links."""
    if not isinstance(obj, dict) or any(isinstance(obj.get(k), list) and obj.get(k) for k in LIST_KEYS):
        return None
    failed = obj.get("success") is False or str(obj.get("status", "")).lower() == "error"
    for key in ("error", "message", "detail"):
        value = obj.get(key)
        if isinstance(value, dict):
            value = value.get("message") or value.get("detail")
        if isinstance(value, str) and value and (failed or key == "error" or classify_message(value) != ErrorKind.UPSTREAM):
            return value[:300]
    return "the server reported a failure" if failed else None


def _has_empty_result_list(obj: Any) -> bool:
    if isinstance(obj, dict):
        if any(obj.get(k) == [] for k in LIST_KEYS):
            return True
        return any(_has_empty_result_list(v) for v in obj.values())
    return False


def _parse_json_only(result: dict[str, Any], max_results: int) -> list[SearchResult]:
    payloads = [result["structuredContent"]] if result.get("structuredContent") is not None else []
    payloads += [v for v in (_decode_json(t) for t in _texts(result)) if v is not None]
    for payload in payloads:
        message = _error_envelope(payload)
        if message:
            kind = classify_message(message)
            raise ProviderError(kind, f"The search service returned an error: {message}", retryable=kind == ErrorKind.RATE_LIMIT)
    for payload in payloads:
        results = _build_payload(payload, max_results)
        if results:
            return results
    if any(_has_empty_result_list(p) for p in payloads):
        return []
    joined = " ".join(_texts(result))
    if not payloads and classify_message(joined) != ErrorKind.UPSTREAM:
        kind = classify_message(joined)
        raise ProviderError(kind, f"The search service did not run the search: {joined[:300]}", retryable=False)
    raise _unreadable(result)


def _build(items: list[dict], max_results: int) -> list[SearchResult]:
    results: list[SearchResult] = []
    seen: set[str] = set()
    for item in items:
        r = _from_object(item, len(results) + 1)
        if r and r.url not in seen:
            seen.add(r.url)
            results.append(r)
        if len(results) >= max_results:
            break
    return results


def _unreadable(result: dict[str, Any]) -> ProviderError:
    err = ProviderError(
        ErrorKind.PARSE,
        "Could not read search results from this MCP server's output. The raw output was kept for inspection.",
        retryable=False,
    )
    err.raw = raw_output(result)  # type: ignore[attr-defined]
    return err


def parse_tool_result(result: dict[str, Any], max_results: int, json_only: bool = False) -> list[SearchResult]:
    """Returns results, or raises ``ProviderError``. ``json_only`` is for API gateways, whose free-text replies
    (sign-up instructions, error pages) must never be turned into "results"."""
    if json_only:
        return _parse_json_only(result, max_results)
    payloads = [result["structuredContent"]] if result.get("structuredContent") is not None else []
    texts = _texts(result)
    for t in texts:
        if t.strip()[:1] in "[{":
            try:
                payloads.append(json.loads(t.strip()))
            except json.JSONDecodeError:
                pass
    best: list[SearchResult] = []
    for payload in payloads:
        found = _build_payload(payload, max_results)
        if found and (not best or _with_text(found) > _with_text(best)):
            best = found
    prose = [t for t in texts if _decode_json(t) is None]
    if not _with_text(best):  # structured data may hold only links while plain text carries the snippets
        for finder in (_from_key_value_text, _from_markdown):
            found = _build(finder("\n\n".join(prose)), max_results)
            if found and (not best or _with_text(found) > _with_text(best)):
                best = found
        if best and all(r.title == r.url and not r.snippet for r in best) and classify_message(" ".join(prose)) != ErrorKind.UPSTREAM:
            best = []  # a notice that merely mentions a link ("sign up at ...") is not a result
    if best:
        return best
    decoded = [v for v in (_decode_json(t) for t in texts) if v is not None] + payloads
    for payload in decoded:
        message = _error_envelope(payload)
        if message:
            kind = classify_message(message)
            raise ProviderError(kind, f"The search service returned an error: {message}", retryable=kind == ErrorKind.RATE_LIMIT)
    if any(_has_empty_result_list(p) for p in decoded):
        return []
    joined = "\n\n".join(texts)
    if len(joined) < 300 and _NO_RESULTS.search(joined):
        return []  # the server said, in so many words, that nothing matched
    raise _unreadable(result)
