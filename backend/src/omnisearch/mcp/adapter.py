"""Search adapter backed by a pinned remote MCP server."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import re
import time
import uuid
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from omnisearch.analysis.recency import WINDOW_DAYS
from omnisearch.domain.models import (
    Capability,
    ErrorKind,
    ExecutionStatus,
    Metrics,
    ProviderError,
    ProviderResponse,
    ProviderStatus,
    ResponseType,
    SearchRequest,
    Usage,
)
from omnisearch.mcp import serp
from omnisearch.mcp.client import McpClient, ToolInfo
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.mcp.parse import classify_message, parse_tool_result, raw_output, tool_error_text
from omnisearch.providers.base import Credential, HttpRequest, ProviderAdapter, ProviderInfo, Transport

QUERY_PROPS = ("query", "q", "search_query", "searchQuery", "keywords", "keyword", "term", "search", "objective", "search_queries", "queries")
LIMIT_PROPS = ("numResults", "num_results", "limit", "max_results", "maxResults", "count", "num")
WRAPPER_PROPS = ("query", "params", "body", "arguments")  # gateways that nest REST parameters in an object
_NOT_WEB_SEARCH = re.compile(r"image|video|news|shop|map|suggest|autocomplete|complete|related|scholar|trend|status|usage", re.I)
MAX_RAW_IN_RESPONSE = 20_000


def _properties(schema: dict[str, Any]) -> dict[str, Any]:
    props = schema.get("properties")
    return props if isinstance(props, dict) else {}


def _typed(spec: Any, value: Any) -> Any:
    kind = spec.get("type") if isinstance(spec, dict) else None
    if kind == "array":
        return [value]
    if kind == "string":
        return str(value)
    return value


def _wrapper(props: dict[str, Any]) -> str | None:
    """Name of an object parameter that holds the real query parameter, if the tool nests it."""
    for name in WRAPPER_PROPS:
        spec = props.get(name)
        if isinstance(spec, dict) and spec.get("type") == "object" and any(q in _properties(spec) for q in QUERY_PROPS):
            return name
    return None


def declares_query(tool: ToolInfo) -> bool:
    props = _properties(tool.input_schema)
    return _wrapper(props) is not None or any(q in props for q in QUERY_PROPS)


_TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
_DATE_PROPS = ("startPublishedDate", "start_published_date", "after_date", "start_date")
_DATE_WRAPPERS = ("advanced_settings", "source_policy")


def date_filter_args(props: dict[str, Any], freshness: str | None, today: date | None = None) -> dict[str, Any]:
    """The tool's own date filter, if it declares one OmniSearch understands. Empty when it does not."""
    if not freshness:
        return {}
    today = today or date.today()

    def accepts(name: str, value: str) -> bool:
        spec = props.get(name)
        return isinstance(spec, dict) and (value in spec["enum"] if isinstance(spec.get("enum"), list) else spec.get("type") in (None, "string"))

    if accepts("tbs", _TBS[freshness]):
        return {"tbs": _TBS[freshness]}
    for name in ("time_range", "timeRange", "freshness"):
        if accepts(name, freshness):
            return {name: freshness}
    for name in _DATE_PROPS:
        if name in props:
            return {name: (today - timedelta(days=WINDOW_DAYS[freshness])).isoformat()}
    return {}


def build_arguments(
    tool: ToolInfo, query: str, max_results: int, fixed: dict[str, Any], freshness: str | None = None, today: date | None = None
) -> dict[str, Any]:
    """Fill the tool's declared parameters. Unknown parameters are never invented."""
    props = _properties(tool.input_schema)
    required = list(tool.input_schema.get("required") or [])
    nested = _wrapper(props)
    if nested:
        inner = build_arguments(ToolInfo(tool.name, "", props[nested]), query, max_results, fixed, freshness, today)
        outer = _defaults(props, [r for r in required if r != nested])
        return {**outer, nested: inner}
    args: dict[str, Any] = {}
    for name in QUERY_PROPS:
        if name in props:
            args[name] = _typed(props[name], query)
    if not args:
        string_required = [r for r in required if isinstance(props.get(r), dict) and props[r].get("type") == "string"]
        if len(string_required) == 1:
            args[string_required[0]] = query
    filled_query = bool(args)
    for name in LIMIT_PROPS:
        if name in props:
            args[name] = _typed(props[name], max_results)
            break
    dated = date_filter_args(props, freshness, today)
    args.update(dated)
    if freshness and freshness != "year":
        topic = props.get("topic")
        if isinstance(topic, dict) and "news" in (topic.get("enum") or []):
            args["topic"] = "news"
    if freshness and "objective" in args and isinstance(args["objective"], str):
        since = (today or date.today()) - timedelta(days=WINDOW_DAYS[freshness])
        args["objective"] += f" Only include results published after {since.isoformat()}."
    if "session_id" in required and "session_id" not in args:
        args["session_id"] = f"omnisearch-{uuid.uuid4().hex}"
    if "model_name" in required and "model_name" not in args:
        args["model_name"] = "omnisearch"
    for k, v in fixed.items():
        if k in props:
            args[k] = v
    if not filled_query:
        raise ProviderError(ErrorKind.PARSE, f"Tool '{tool.name}' has no query parameter OmniSearch recognises (declares: {', '.join(props) or 'none'})", retryable=False)
    args.update(_defaults(props, [r for r in required if r not in args]))
    missing = [r for r in required if r not in args]
    if missing:
        raise ProviderError(ErrorKind.PARSE, f"Tool '{tool.name}' requires parameters OmniSearch cannot fill: {', '.join(missing)}", retryable=False)
    return args


def _defaults(props: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """Only values the server itself declares as defaults."""
    return {n: props[n]["default"] for n in names if isinstance(props.get(n), dict) and "default" in props[n]}


def select_tool(tools: dict[str, ToolInfo], preferred: tuple[str, ...], auto_select: str) -> ToolInfo | None:
    """A configured name wins. Otherwise auto-select only when exactly one candidate is unambiguous."""
    for name in preferred:
        if name in tools:
            return tools[name]
    if auto_select == "none":
        return None
    web = [t for t in tools.values() if declares_query(t) and not _NOT_WEB_SEARCH.search(t.name)]
    named = [t for t in web if "search" in t.name.lower()]
    if len(named) == 1:
        return named[0]
    if auto_select == "single_query_tool" and not named and len(web) == 1:
        return web[0]
    return None


def _clean_query(query: str) -> str:
    """Strip redundant trailing punctuation (e.g. ``..??``) that stalls some search engines."""
    q = query.strip()
    return re.sub(r"\s*[.?!]{2,}$", "", q).strip() or q


class McpSearchAdapter(ProviderAdapter):
    """Subclasses set ``server_id`` and ``base_info``; the config decides whether it is executable."""

    server_id: str
    base_info: ProviderInfo

    def __init__(self, transport: Transport, mcp_config: McpConfig | None = None) -> None:
        super().__init__(transport)
        self._config = (mcp_config or McpConfig({})).get(self.server_id)
        self._clients: dict[str, McpClient] = {}
        self.info = self._derive_info()

    # ---- configuration-dependent facts ---------------------------------
    @property
    def server(self) -> McpServerConfig:
        return self._config

    @property
    def executable(self) -> bool:
        return self._config.configured

    def _derive_info(self) -> ProviderInfo:
        base, cfg = self.base_info, self._config
        if not cfg.configured:
            reason = (
                f"No MCP server is pinned for {base.name}. Find one with `python -m omnisearch.cli mcp search {base.id}`, "
                "review it, then pin it with `mcp pin`."
                if cfg.enabled else f"The {base.name} MCP server is disabled in config."
            )
            status = ProviderStatus.NOT_CONFIGURED if base.default_status == ProviderStatus.NOT_VERIFIED else base.default_status
            return dataclasses.replace(base, capabilities=frozenset(), supported_filters=frozenset(), default_status=status, status_reason=base.status_reason or reason)
        return dataclasses.replace(
            base, default_status=ProviderStatus.NOT_VERIFIED, requires_credential=not cfg.keyless, credential_optional=cfg.keyless,
            status_reason=None, key_env=cfg.key_env, verify_by_search=cfg.verify_by_search, third_party=cfg.third_party,
            metered=cfg.metered, timeout_seconds=cfg.timeout_s,
        )

    # ---- sessions ------------------------------------------------------
    def _client(self, credential: Credential | None) -> McpClient:
        cfg = self._config
        key = hashlib.sha256((credential.reveal() if credential else "").encode()).hexdigest()[:16]
        client = self._clients.get(key)
        if client is None:
            headers: dict[str, str] = {}
            if credential is not None:
                headers[cfg.auth.header] = f"{cfg.auth.scheme} {credential.reveal()}".strip()
            else:
                headers.update(cfg.keyless_headers)
            assert cfg.url is not None
            url = cfg.url if credential is not None else cfg.keyless_url or cfg.url
            client = self._clients[key] = McpClient(self._transport, url, f"{self.info.name}", headers, timeout=cfg.timeout_s or self.default_timeout)
        return client

    def _discard(self, client: McpClient) -> None:
        """Forget a session without mutating it: parallel searches may still be using it."""
        for key, value in list(self._clients.items()):
            if value is client:
                del self._clients[key]

    def _pick_tool(self, tools: dict[str, ToolInfo]) -> ToolInfo:
        tool = select_tool(tools, self._config.search_tools, self._config.auto_select)
        if tool is not None:
            return tool
        raise ProviderError(
            ErrorKind.NO_SEARCH_TOOL,
            f"{self.info.name}: could not identify a web-search tool on {self._host()}. It lists: {', '.join(sorted(tools)) or 'nothing'}. "
            f"If one of these is web search, run `python -m omnisearch.cli mcp set-tool {self.id} TOOL`.",
            retryable=False,
        )

    def _host(self) -> str:
        return urlsplit(self._config.url or "").hostname or "the server"

    @property
    def key_variable(self) -> str:
        return self._config.key_env or f"OMNISEARCH_KEY_{self.id.upper()}"

    # ---- adapter contract ----------------------------------------------
    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:  # pragma: no cover - MCP does not use it
        raise ProviderError(ErrorKind.UNSUPPORTED, "MCP adapters do not build raw HTTP requests", retryable=False)

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:  # pragma: no cover
        raise ProviderError(ErrorKind.UNSUPPORTED, "MCP adapters do not parse raw HTTP responses", retryable=False)

    def validate(self, request: SearchRequest) -> None:
        super().validate(request)
        if request.include_domains or request.exclude_domains or request.country or request.language:
            raise ProviderError(ErrorKind.UNSUPPORTED, f"{self.info.name} over MCP does not support search filters in this app", retryable=False)

    async def search(self, request: SearchRequest, credential: Credential | None, timeout: float | None = None) -> ProviderResponse:
        try:
            return await self._search(request, credential, timeout)
        except ProviderError as exc:
            if credential is not None:  # a server may echo the key back in an error; it must not reach the UI
                secret = credential.reveal()
                exc.message = exc.message.replace(secret, "[redacted]")
                exc.args = (exc.message,)
                if getattr(exc, "raw", None):
                    exc.raw = exc.raw.replace(secret, "[redacted]")  # type: ignore[attr-defined]
            raise

    async def _search(self, request: SearchRequest, credential: Credential | None, timeout: float | None) -> ProviderResponse:
        if not self.executable:
            raise ProviderError(ErrorKind.UNSUPPORTED, self.info.status_reason or f"{self.info.name} has no MCP server configured", retryable=False)
        if credential is None and not self._config.keyless:
            raise ProviderError(ErrorKind.NOT_CONFIGURED, f"{self.info.name} needs an API key ({self.key_variable})", retryable=False)
        self.validate(request)
        call = self._call_serp if self._config.serp else self._call_tool
        results, tool_name, latency_ms, client, dated = await call(request, credential, timeout)
        if Capability.RAW_WEB_RESULTS not in self.info.capabilities:
            self.info = dataclasses.replace(self.info, capabilities=self.info.capabilities | {Capability.RAW_WEB_RESULTS})
        usage = Usage(requests=1, billing_unit_hint=self._billing_hint(credential))
        return ProviderResponse(
            provider=self.id, query=request.query, response_type=ResponseType.RAW_SEARCH_RESULTS, results=results,
            usage=usage, metrics=Metrics(latency_ms=latency_ms, result_count=len(results)), status=ExecutionStatus.SUCCESS,
            provider_data={"transport": "mcp", "mcp_tool": tool_name, "mcp_server": (client.server_info or {}).get("name"),
                           "mcp_host": self._host(), "mcp_handshake_ms": client.handshake_ms, "keyless": credential is None,
                           "third_party": self._config.third_party,
                           "date_filter": None if not request.freshness else ("server" if dated else "local")},
        )

    async def _call_tool(self, request: SearchRequest, credential: Credential | None, timeout: float | None):
        """A server with its own search tool: fill what it declares and read its reply."""
        holder: dict[str, Any] = {}

        def arguments(tool: ToolInfo) -> dict[str, Any]:
            holder["tool"] = tool.name
            holder["dated"] = bool(date_filter_args(_properties(tool.input_schema), request.freshness))
            return build_arguments(tool, _clean_query(request.query), request.max_results, self._config.fixed_args, request.freshness)

        result, latency_ms, client = await self._invoke(credential, timeout, arguments)
        failure = tool_error_text(result)
        if failure:
            kind = classify_message(failure)
            raise ProviderError(kind, f"{self.info.name} tool error: {failure}", retryable=kind == ErrorKind.RATE_LIMIT)
        try:
            results = parse_tool_result(result, request.max_results, self._config.json_only)
        except ProviderError as exc:
            exc.raw = getattr(exc, "raw", raw_output(result))  # type: ignore[attr-defined]
            exc.reached_provider = exc.kind == ErrorKind.PARSE  # type: ignore[attr-defined]
            raise
        return results, holder["tool"], latency_ms, client, holder["dated"]

    async def _call_serp(self, request: SearchRequest, credential: Credential | None, timeout: float | None):
        """SerpApi: try the configured engine name(s); an unknown name is rejected before it costs a search."""
        engines = list(self._config.serp.get("engines") or [self.id])
        for index, engine in enumerate(engines):
            holder: dict[str, Any] = {}

            def arguments(tool: ToolInfo, engine: str = engine, holder: dict[str, Any] = holder) -> dict[str, Any]:
                holder["tool"] = tool.name
                props = tool.input_schema.get("properties") or {}
                return serp.build_arguments(props, self._config.serp, engine, _clean_query(request.query), request.freshness)

            result, latency_ms, client = await self._invoke(credential, timeout, arguments)
            try:
                results = serp.parse_result(result, request.max_results, self._config.serp.get("link_base", ""))
            except ProviderError as exc:
                if serp.is_unknown_engine(exc) and index + 1 < len(engines):
                    continue
                exc.reached_provider = exc.kind == ErrorKind.PARSE  # type: ignore[attr-defined]
                raise
            dated = bool(request.freshness and request.freshness in (self._config.serp.get("date_values") or {}))
            return results, holder["tool"], latency_ms, client, dated
        raise ProviderError(ErrorKind.UNSUPPORTED, f"{self.info.name}: no engine is configured", retryable=False)

    async def _invoke(self, credential: Credential | None, timeout: float | None, arguments):
        """Pick the search tool and call it once, with session cleanup on failure."""
        client = self._client(credential)
        sent = False  # once the tool call is sent, a metered service may bill it
        try:
            tools = await client.ensure_ready()
            tool = self._pick_tool(tools)
            args = arguments(tool)
            started = time.perf_counter()
            sent = True
            result = await asyncio.wait_for(client.call_tool(tool.name, args), timeout=timeout or self.default_timeout)
            return result, int((time.perf_counter() - started) * 1000), client
        except ProviderError as exc:
            exc.reached_provider = sent and exc.kind == ErrorKind.TIMEOUT  # type: ignore[attr-defined]
            if exc.kind in (ErrorKind.AUTH, ErrorKind.UPSTREAM, ErrorKind.NETWORK, ErrorKind.TIMEOUT):
                self._discard(client)  # next attempt starts a fresh session
            raise
        except TimeoutError as exc:
            self._discard(client)
            timed_out = ProviderError(ErrorKind.TIMEOUT, f"{self.info.name} timed out")
            timed_out.reached_provider = sent  # type: ignore[attr-defined]
            raise timed_out from exc

    def _billing_hint(self, credential: Credential | None) -> str | None:
        """Keyless use is the provider's free tier. With a key the account is billed by the provider and the MCP
        reply carries no per-call cost: it is priced only if the price book has a keyed rate for this provider."""
        return f"{self.id}_mcp_free" if credential is None else f"{self.id}_mcp_keyed"

    async def check_connection(self, credential: Credential | None, timeout: float = 15.0) -> tuple[bool, str, ErrorKind | None]:  # type: ignore[override]
        if not self.executable:
            return False, self.info.status_reason or "No MCP server configured", ErrorKind.UNSUPPORTED
        if credential is None and not self._config.keyless:
            return False, f"No key set. Export {self.key_variable} and restart.", ErrorKind.NOT_CONFIGURED
        try:
            self._discard(self._client(credential))
            client = self._client(credential)
            tools = await asyncio.wait_for(client.ensure_ready(), timeout=timeout)
            tool = self._pick_tool(tools)
        except ProviderError as exc:
            return False, exc.message, exc.kind
        except TimeoutError:
            return False, f"{self.info.name} MCP server timed out", ErrorKind.TIMEOUT
        mode = "keyless" if credential is None else "with key"
        if self._config.verify_by_search:
            return True, f"Server reachable; search tool: {tool.name} ({len(tools)} listed). It lists tools without checking access, so run a search to verify.", None
        return True, f"Connected ({mode}). Server lists {len(tools)} tools; search tool: {tool.name}", None

    async def test_connection(self, credential: Credential | None, timeout: float = 15.0) -> tuple[bool, str]:  # type: ignore[override]
        ok, message, _ = await self.check_connection(credential, timeout)
        return ok, message
