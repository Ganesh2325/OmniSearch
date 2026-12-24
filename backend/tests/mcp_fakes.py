"""Test-only fake MCP server. It speaks JSON-RPC over the Transport protocol so the client and adapters run
their real code paths. It exists only under tests/ and is never reachable from the product."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from omnisearch.providers.base import HttpRequest, HttpResponse

PROTOCOL = "2025-06-18"


def text_result(text: str, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def search_tool(name: str = "web_search", query_prop: str = "query", limit_prop: str | None = "numResults", extra_required: list[str] | None = None) -> dict:
    props: dict[str, Any] = {query_prop: {"type": "string"}}
    if limit_prop:
        props[limit_prop] = {"type": "number"}
    return {"name": name, "description": f"{name} tool", "inputSchema": {"type": "object", "properties": props, "required": [query_prop, *(extra_required or [])]}}


class FakeMcpServer:
    def __init__(
        self,
        tools: list[dict[str, Any]] | None = None,
        handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None,
        sse: bool = False,
        require_header: tuple[str, str] | None = None,
        server_name: str = "fake-mcp",
        stateless: bool = False,
        key_for_calls: str | None = None,  # like an API gateway: tools are listed to anyone, calls need the key
    ) -> None:
        self.stateless = stateless
        self.key_for_calls = key_for_calls
        self.tools = tools if tools is not None else [search_tool()]
        self.handlers = handlers or {}
        self.sse = sse
        self.require_header = require_header
        self.server_name = server_name
        self.session_id = "sess-1"
        self.requests: list[HttpRequest] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.initializations = 0
        self.expire_next_call = False
        self.http_error: int | None = None
        self.rpc_error: dict[str, Any] | None = None

    def _reply(self, rid: Any, result: dict[str, Any] | None = None, error: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> HttpResponse:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": rid}
        msg.update({"error": error} if error else {"result": result})
        h = dict(headers or {})
        if self.sse:
            # a server notification first, as real servers sometimes send, then the response
            note = {"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "hello"}}
            body = f"event: message\ndata: {json.dumps(note)}\n\nevent: message\ndata: {json.dumps(msg)}\n\n".encode()
            h["Content-Type"] = "text/event-stream"
        else:
            body = json.dumps(msg).encode()
            h["Content-Type"] = "application/json"
        return HttpResponse(200, h, body)

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        if self.http_error:
            return HttpResponse(self.http_error, {}, b'{"error": "server said no"}')
        if self.require_header:
            name, value = self.require_header
            got = {k.lower(): v for k, v in request.headers.items()}.get(name.lower())
            if got != value:
                return HttpResponse(401, {}, b'{"error": "unauthorized"}')
        body = request.json_body or {}
        method, rid = body.get("method"), body.get("id")
        hdrs = {k.lower(): v for k, v in request.headers.items()}
        assert "text/event-stream" in hdrs.get("accept", "") and "application/json" in hdrs.get("accept", ""), "spec requires both Accept types"
        if method == "initialize":
            self.initializations += 1
            return self._reply(rid, {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}}, "serverInfo": {"name": self.server_name, "version": "1"}},
                               headers={} if self.stateless else {"Mcp-Session-Id": self.session_id})
        if method == "notifications/initialized":
            assert self.stateless or hdrs.get("mcp-session-id") == self.session_id, "session id must accompany notifications"
            return HttpResponse(202, {}, b"")
        assert self.stateless or hdrs.get("mcp-session-id") == self.session_id or self.expire_next_call, "session id missing"
        assert hdrs.get("mcp-protocol-version") == PROTOCOL, "protocol version header required after initialize"
        if self.expire_next_call and method == "tools/call":
            self.expire_next_call = False
            self.session_id = f"sess-{self.initializations + 1}"
            return HttpResponse(404, {}, b"session not found")
        if self.rpc_error and method == "tools/call":
            return self._reply(rid, error=self.rpc_error)
        if method == "tools/list":
            return self._reply(rid, {"tools": self.tools})
        if method == "tools/call":
            p = body["params"]
            self.calls.append((p["name"], p["arguments"]))
            if self.key_for_calls and hdrs.get("authorization") != f"Bearer {self.key_for_calls}":
                return self._reply(rid, text_result("To call this API you need an API key. Sign up to get one.", is_error=False))
            handler = self.handlers.get(p["name"])
            if handler is None:
                return self._reply(rid, error={"code": -32602, "message": "Unknown tool"})
            return self._reply(rid, handler(p["arguments"]))
        return self._reply(rid, error={"code": -32601, "message": "Method not found"})
