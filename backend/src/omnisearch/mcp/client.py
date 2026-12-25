"""Minimal MCP client for remote servers over the Streamable HTTP transport (spec 2025-06-18).

Only remote HTTPS servers are supported. Local stdio servers are deliberately out of scope: they mean
running third-party code on the user's machine.

Flow: POST ``initialize`` -> read ``Mcp-Session-Id`` -> POST ``notifications/initialized`` ->
``tools/list`` -> ``tools/call``. A POST reply is either ``application/json`` or a short
``text/event-stream`` that ends after the response; both are handled. Redirects are never followed
(the transport refuses them), so credentials cannot leak to another host.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from omnisearch.domain.models import ErrorKind, ProviderError
from omnisearch.providers.base import HttpRequest, HttpResponse, Transport, raise_for_http_status

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "omnisearch", "version": "0.1.0"}
MAX_TOOL_PAGES = 5


@dataclass
class ToolInfo:
    name: str
    description: str
    input_schema: dict[str, Any]


def _header(resp: HttpResponse, name: str) -> str | None:
    for k, v in resp.headers.items():
        if k.lower() == name:
            return v
    return None


def parse_rpc_body(resp: HttpResponse, request_id: int) -> dict[str, Any]:
    """Extract the JSON-RPC message answering ``request_id`` from a JSON or SSE body."""
    text = resp.body.decode("utf-8", errors="replace")
    ctype = (_header(resp, "content-type") or "").lower()
    messages: list[Any] = []
    if "text/event-stream" in ctype:
        for block in text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(line[5:].lstrip() for line in block.split("\n") if line.startswith("data:"))
            if data.strip():
                try:
                    messages.append(json.loads(data))
                except json.JSONDecodeError:
                    continue
    else:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProviderError(ErrorKind.PARSE, "MCP server returned a non-JSON response") from exc
        messages = parsed if isinstance(parsed, list) else [parsed]
    for msg in messages:
        if isinstance(msg, dict) and msg.get("id") == request_id and ("result" in msg or "error" in msg):
            return msg
    raise ProviderError(ErrorKind.PARSE, "MCP server reply did not contain the expected response")


class McpClient:
    """One session with one MCP server. Not safe for concurrent initialization; use ``ensure_ready``."""

    def __init__(self, transport: Transport, url: str, name: str, headers: dict[str, str] | None = None, timeout: float = 30.0) -> None:
        self._transport = transport
        self._url = url
        self._name = name
        self._headers = dict(headers or {})
        self._timeout = timeout
        self._next_id = 0
        self._session_id: str | None = None
        self._initialized = False  # stateless servers never issue a session id
        self._tools: dict[str, ToolInfo] | None = None
        self._lock = asyncio.Lock()
        self.server_info: dict[str, Any] = {}
        self.handshake_ms: int | None = None

    # ---- low level -----------------------------------------------------
    def _request_headers(self) -> dict[str, str]:
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", **self._headers}
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
        if self._initialized:
            h["MCP-Protocol-Version"] = PROTOCOL_VERSION
        return h

    async def _post(self, message: dict[str, Any]) -> HttpResponse:
        req = HttpRequest("POST", self._url, headers=self._request_headers(), json_body=message)
        try:
            return await self._transport.send(req, self._timeout)
        except ProviderError:
            raise
        except TimeoutError as exc:
            raise ProviderError(ErrorKind.TIMEOUT, f"{self._name} MCP server timed out") from exc
        except OSError as exc:
            raise ProviderError(ErrorKind.NETWORK, f"Network error contacting {self._name} MCP server") from exc

    def _redact(self, text: str) -> str:
        """A server may echo the key back in an error; it must not reach logs or the UI."""
        for value in self._headers.values():
            secret = value.split()[-1] if value.split() else ""
            if len(secret) >= 8:
                text = text.replace(secret, "[redacted]")
        return text

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            return await self._rpc_unredacted(method, params)
        except ProviderError as exc:
            exc.message = self._redact(exc.message)
            exc.args = (exc.message,)
            raise

    async def _rpc_unredacted(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        rid = self._next_id
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        resp = await self._post(msg)
        if resp.status == 404 and self._session_id and method != "initialize":
            raise _SessionExpired()
        raise_for_http_status(f"{self._name} MCP server", resp)
        if method == "initialize":
            self._session_id = _header(resp, "mcp-session-id")
        reply = parse_rpc_body(resp, rid)
        if "error" in reply:
            err = reply["error"] if isinstance(reply["error"], dict) else {}
            code, text = err.get("code"), str(err.get("message", "error"))[:300]
            kind = ErrorKind.BAD_REQUEST if code in (-32600, -32601, -32602) else ErrorKind.UPSTREAM
            raise ProviderError(kind, f"{self._name} MCP error {code}: {text}", retryable=False)
        result = reply.get("result")
        return result if isinstance(result, dict) else {}

    async def _notify(self, method: str) -> None:
        resp = await self._post({"jsonrpc": "2.0", "method": method})
        if resp.status >= 400:
            raise_for_http_status(f"{self._name} MCP server", resp)

    # ---- protocol ------------------------------------------------------
    async def initialize(self) -> None:
        self._session_id = None
        self._initialized = False
        result = await self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO})
        info = result.get("serverInfo")
        self.server_info = info if isinstance(info, dict) else {}
        self._initialized = True
        await self._notify("notifications/initialized")

    async def list_tools(self) -> dict[str, ToolInfo]:
        tools: dict[str, ToolInfo] = {}
        cursor: str | None = None
        for _ in range(MAX_TOOL_PAGES):
            result = await self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            for t in result.get("tools") or []:
                if isinstance(t, dict) and isinstance(t.get("name"), str):
                    raw_schema = t.get("inputSchema")
                    schema: dict[str, Any] = raw_schema if isinstance(raw_schema, dict) else {}
                    tools[t["name"]] = ToolInfo(t["name"], str(t.get("description", ""))[:500], schema)
            cursor = result.get("nextCursor") if isinstance(result.get("nextCursor"), str) else None
            if not cursor:
                break
        return tools

    async def ensure_ready(self) -> dict[str, ToolInfo]:
        """Initialize once and cache the tool list. Re-initializes if the server expired the session."""
        async with self._lock:
            if self._tools is None:
                import time

                t0 = time.perf_counter()
                await self.initialize()
                self._tools = await self.list_tools()
                self.handshake_ms = int((time.perf_counter() - t0) * 1000)
            return self._tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        await self.ensure_ready()
        try:
            return await self._rpc("tools/call", {"name": name, "arguments": arguments})
        except _SessionExpired:
            async with self._lock:
                self._tools = None
            await self.ensure_ready()
            try:
                return await self._rpc("tools/call", {"name": name, "arguments": arguments})
            except _SessionExpired as exc:
                raise ProviderError(ErrorKind.UPSTREAM, f"{self._name} MCP session could not be re-established") from exc

    def reset(self) -> None:
        """Drop the cached session so the next call re-initializes."""
        self._tools = None
        self._session_id = None
        self._initialized = False


class _SessionExpired(Exception):
    pass
