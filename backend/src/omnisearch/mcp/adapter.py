"""Search adapter backed by a pinned remote MCP server."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import time
from typing import Any

from omnisearch.domain.models import (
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
from omnisearch.mcp.client import McpClient, ToolInfo
from omnisearch.mcp.config import McpConfig, McpServerConfig
from omnisearch.mcp.parse import parse_tool_result, raw_output, tool_error_text
from omnisearch.providers.base import Credential, HttpRequest, ProviderAdapter, ProviderInfo, Transport

QUERY_PROPS = ("query", "q", "search_query", "searchQuery", "keywords", "objective", "search_queries", "queries")
LIMIT_PROPS = ("numResults", "num_results", "limit", "max_results", "maxResults", "count", "num")
MAX_RAW_IN_RESPONSE = 20_000


def build_arguments(tool: ToolInfo, query: str, max_results: int, fixed: dict[str, Any]) -> dict[str, Any]:
    """Fill the tool's declared parameters. Unknown parameters are never invented."""
    raw_props = tool.input_schema.get("properties")
    props: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
    required = list(tool.input_schema.get("required") or [])
    args: dict[str, Any] = {}

    def value_for(name: str, scalar: Any) -> Any:
        return [scalar] if isinstance(props.get(name), dict) and props[name].get("type") == "array" else scalar

    for name in QUERY_PROPS:
        if name in props:
            args[name] = value_for(name, query)
    if not args:
        string_required = [r for r in required if isinstance(props.get(r), dict) and props[r].get("type") == "string"]
        if len(string_required) == 1:
            args[string_required[0]] = query
    for name in LIMIT_PROPS:
        if name in props:
            args[name] = max_results
            break
    for k, v in fixed.items():
        if k in props:
            args[k] = v
    filled_query = any(k in args for k in props if k not in LIMIT_PROPS and k not in fixed)
    if not filled_query:
        raise ProviderError(ErrorKind.PARSE, f"Tool '{tool.name}' has no query parameter OmniSearch recognises (declares: {', '.join(props) or 'none'})", retryable=False)
    missing = [r for r in required if r not in args]
    if missing:
        raise ProviderError(ErrorKind.PARSE, f"Tool '{tool.name}' requires parameters OmniSearch cannot fill: {', '.join(missing)}", retryable=False)
    return args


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
        return dataclasses.replace(base, default_status=ProviderStatus.NOT_VERIFIED, requires_credential=not cfg.keyless, credential_optional=cfg.keyless, status_reason=None)

    # ---- sessions ------------------------------------------------------
    def _client(self, credential: Credential | None) -> McpClient:
        cfg = self._config
        key = hashlib.sha256((credential.reveal() if credential else "").encode()).hexdigest()[:16]
        client = self._clients.get(key)
        if client is None:
            headers: dict[str, str] = {}
            if credential is not None:
                headers[cfg.auth.header] = f"{cfg.auth.scheme} {credential.reveal()}".strip()
            assert cfg.url is not None
            client = self._clients[key] = McpClient(self._transport, cfg.url, f"{self.info.name}", headers, timeout=self.default_timeout)
        return client

    def _pick_tool(self, tools: dict[str, ToolInfo]) -> ToolInfo:
        for name in self._config.search_tools:
            if name in tools:
                return tools[name]
        raise ProviderError(
            ErrorKind.UNSUPPORTED,
            f"{self.info.name} MCP server does not list any of the expected search tools {list(self._config.search_tools)}. "
            f"It lists: {', '.join(sorted(tools)) or 'nothing'}. Update search_tools in the MCP config.",
            retryable=False,
        )

    # ---- adapter contract ----------------------------------------------
    def build_request(self, request: SearchRequest, credential: Credential) -> HttpRequest:  # pragma: no cover - MCP does not use it
        raise ProviderError(ErrorKind.UNSUPPORTED, "MCP adapters do not build raw HTTP requests", retryable=False)

    def parse_response(self, request: SearchRequest, payload: Any) -> ProviderResponse:  # pragma: no cover
        raise ProviderError(ErrorKind.UNSUPPORTED, "MCP adapters do not parse raw HTTP responses", retryable=False)

    def validate(self, request: SearchRequest) -> None:
        super().validate(request)
        if request.freshness or request.include_domains or request.exclude_domains or request.country or request.language:
            raise ProviderError(ErrorKind.UNSUPPORTED, f"{self.info.name} over MCP does not support search filters in this app", retryable=False)

    async def search(self, request: SearchRequest, credential: Credential | None, timeout: float | None = None) -> ProviderResponse:
        if not self.executable:
            raise ProviderError(ErrorKind.UNSUPPORTED, self.info.status_reason or f"{self.info.name} has no MCP server configured", retryable=False)
        if credential is None and not self._config.keyless:
            raise ProviderError(ErrorKind.NOT_CONFIGURED, f"{self.info.name} needs an API key (OMNISEARCH_KEY_{self.id.upper()})", retryable=False)
        self.validate(request)
        client = self._client(credential)
        try:
            tools = await client.ensure_ready()
            tool = self._pick_tool(tools)
            args = build_arguments(tool, request.query.strip(), request.max_results, self._config.fixed_args)
            started = time.perf_counter()
            result = await asyncio.wait_for(client.call_tool(tool.name, args), timeout=timeout or self.default_timeout)
            latency_ms = int((time.perf_counter() - started) * 1000)
        except ProviderError as exc:
            if exc.kind in (ErrorKind.AUTH, ErrorKind.UPSTREAM, ErrorKind.NETWORK, ErrorKind.TIMEOUT):
                client.reset()  # next attempt starts a fresh session
            raise
        except TimeoutError as exc:
            client.reset()
            raise ProviderError(ErrorKind.TIMEOUT, f"{self.info.name} timed out") from exc

        failure = tool_error_text(result)
        if failure:
            low = failure.lower()
            kind = ErrorKind.RATE_LIMIT if ("rate limit" in low or "429" in low or "too many" in low) else ErrorKind.AUTH if any(
                w in low for w in ("unauthor", "api key", "api-key", "forbidden", "sign in", "401", "403")) else ErrorKind.UPSTREAM
            raise ProviderError(kind, f"{self.info.name} tool error: {failure}", retryable=kind == ErrorKind.RATE_LIMIT)
        try:
            results = parse_tool_result(result, request.max_results)
        except ProviderError as exc:
            exc.raw = getattr(exc, "raw", raw_output(result))  # type: ignore[attr-defined]
            raise
        usage = Usage(requests=1, billing_unit_hint=self._billing_hint(credential))
        return ProviderResponse(
            provider=self.id, query=request.query, response_type=ResponseType.RAW_SEARCH_RESULTS, results=results,
            usage=usage, metrics=Metrics(latency_ms=latency_ms, result_count=len(results)), status=ExecutionStatus.SUCCESS,
            provider_data={"transport": "mcp", "mcp_tool": tool.name, "mcp_server": (client.server_info or {}).get("name"),
                           "mcp_handshake_ms": client.handshake_ms, "keyless": credential is None},
        )

    def _billing_hint(self, credential: Credential | None) -> str | None:
        """Keyless use is the provider's free tier. With a key the account is billed by the provider and the
        MCP reply carries no per-call cost, so the call stays unpriced instead of guessing a mode and price."""
        return f"{self.id}_mcp_free" if credential is None else None

    async def check_connection(self, credential: Credential | None, timeout: float = 15.0) -> tuple[bool, str, ErrorKind | None]:  # type: ignore[override]
        if not self.executable:
            return False, self.info.status_reason or "No MCP server configured", ErrorKind.UNSUPPORTED
        if credential is None and not self._config.keyless:
            return False, f"No key set. Export OMNISEARCH_KEY_{self.id.upper()} and restart.", ErrorKind.NOT_CONFIGURED
        try:
            client = self._client(credential)
            client.reset()
            tools = await asyncio.wait_for(client.ensure_ready(), timeout=timeout)
            tool = self._pick_tool(tools)
        except ProviderError as exc:
            return False, exc.message, exc.kind
        except TimeoutError:
            return False, f"{self.info.name} MCP server timed out", ErrorKind.TIMEOUT
        mode = "keyless" if credential is None else "with key"
        return True, f"Connected ({mode}). Server lists {len(tools)} tools; search tool: {tool.name}", None

    async def test_connection(self, credential: Credential | None, timeout: float = 15.0) -> tuple[bool, str]:  # type: ignore[override]
        ok, message, _ = await self.check_connection(credential, timeout)
        return ok, message
