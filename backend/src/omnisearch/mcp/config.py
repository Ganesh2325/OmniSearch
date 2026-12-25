"""Pinned MCP server configuration.

Search traffic only ever goes to servers listed here. The official MCP registry is used to *find* and
*verify* servers (see ``registry.py``), never to decide at request time where a user's key is sent:
a compromised or typosquatted registry entry would otherwise receive credentials.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT_CONFIG = Path(os.environ.get("OMNISEARCH_MCP_CONFIG", Path(__file__).resolve().parents[3] / "config" / "mcp_servers.json"))
_SECRETISH = re.compile(r"(key|token|secret|auth|password|pass)", re.I)
_KEY_ENV = re.compile(r"^OMNISEARCH_KEY_[A-Z0-9_]+$")  # a config must not be able to send other env vars
AUTO_SELECT = ("none", "single_query_tool", "search_named_only")
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class McpConfigError(ValueError):
    pass


@dataclass(frozen=True)
class AuthConfig:
    header: str = "Authorization"
    scheme: str = "Bearer"  # prefix before the key; "" sends the key raw (e.g. x-api-key)


@dataclass(frozen=True)
class McpServerConfig:
    id: str
    url: str | None  # None = no server pinned yet
    enabled: bool = True
    keyless: bool = False  # server works without a key (usually at lower rate limits)
    auth: AuthConfig = field(default_factory=AuthConfig)
    search_tools: tuple[str, ...] = ()  # candidate tool names, first one the server lists wins
    fixed_args: dict[str, Any] = field(default_factory=dict)  # sent only if the tool schema declares them
    registry_name: str | None = None
    source: str = ""  # where the URL and tool names were taken from
    verified_on: str | None = None  # date the pin was last checked against the registry and a live server
    notes: str = ""
    key_env: str | None = None  # shared key variable, e.g. OMNISEARCH_KEY_JOJAPI
    json_only: bool = False  # accept only JSON results; never scrape links out of free text
    auto_select: str = "none"  # none | single_query_tool | search_named_only
    verify_by_search: bool = False
    third_party: bool = False
    metered: bool = False
    timeout_s: float | None = None
    keyless_headers: dict[str, str] = field(default_factory=dict)  # sent only when there is no key
    keyless_url: str | None = None  # separate free endpoint used when there is no key
    serp: dict[str, Any] = field(default_factory=dict)  # SerpApi options; see mcp/serp.py

    @property
    def configured(self) -> bool:
        return bool(self.url) and self.enabled


def validate_server_url(url: str, allow_loopback: bool = False) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if not host:
        raise McpConfigError("MCP server URL has no host")
    if parts.username or parts.password:
        raise McpConfigError("MCP server URL must not embed credentials")
    for key in re.findall(r"([^&=?]+)=", parts.query):
        if _SECRETISH.search(key):
            raise McpConfigError("Do not put keys in the MCP URL; configure a header instead")
    if re.search(r"/(sk|fc|key|tvly)[-_][A-Za-z0-9]{8,}", parts.path):
        raise McpConfigError("MCP URL path looks like it contains an API key; configure a header instead")
    loopback = host in _LOOPBACK_HOSTS
    if loopback:
        if not allow_loopback:
            raise McpConfigError("Loopback MCP servers need OMNISEARCH_ALLOW_LOOPBACK_MCP=1")
        if parts.scheme not in ("http", "https"):
            raise McpConfigError("MCP URL must be http(s)")
        return url.strip()
    if parts.scheme != "https":
        raise McpConfigError("MCP server URL must use https")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and not ip.is_global:
        raise McpConfigError("MCP server URL must not be a private or reserved address")
    if host.endswith((".local", ".internal", ".lan")):
        raise McpConfigError("MCP server URL must be a public hostname")
    return url.strip()


class McpConfig:
    def __init__(self, servers: dict[str, McpServerConfig], path: Path | None = None) -> None:
        self._servers = servers
        self.path = path

    def get(self, server_id: str) -> McpServerConfig:
        return self._servers.get(server_id) or McpServerConfig(id=server_id, url=None)

    def all(self) -> list[McpServerConfig]:
        return list(self._servers.values())

    @classmethod
    def load(cls, path: str | Path | None = None, allow_loopback: bool | None = None) -> McpConfig:
        p = Path(path) if path else DEFAULT_CONFIG
        if allow_loopback is None:
            allow_loopback = os.environ.get("OMNISEARCH_ALLOW_LOOPBACK_MCP") == "1"
        if not p.exists():
            return cls({}, p)
        data = json.loads(p.read_text(encoding="utf-8"))
        servers: dict[str, McpServerConfig] = {}
        for sid, raw in (data.get("servers") or {}).items():
            url = raw.get("url")
            if url:
                url = validate_server_url(url, allow_loopback)
            keyless_url = raw.get("keyless_url")
            if keyless_url:
                keyless_url = validate_server_url(keyless_url, allow_loopback)
            auth = raw.get("auth") or {}
            key_env = raw.get("key_env")
            if key_env and not _KEY_ENV.match(key_env):
                raise McpConfigError(f"{sid}: key_env must look like OMNISEARCH_KEY_NAME")
            auto = raw.get("auto_select", "none")
            if auto not in AUTO_SELECT:
                raise McpConfigError(f"{sid}: auto_select must be one of {', '.join(AUTO_SELECT)}")
            servers[sid] = McpServerConfig(
                id=sid, url=url, enabled=bool(raw.get("enabled", True)), keyless=bool(raw.get("keyless", False)),
                auth=AuthConfig(auth.get("header", "Authorization"), auth.get("scheme", "Bearer")),
                search_tools=tuple(raw.get("search_tools") or ()), fixed_args=dict(raw.get("fixed_args") or {}),
                registry_name=raw.get("registry_name"), source=raw.get("source", ""), verified_on=raw.get("verified_on"), notes=raw.get("notes", ""),
                key_env=key_env, json_only=bool(raw.get("json_only", False)), auto_select=auto,
                verify_by_search=bool(raw.get("verify_by_search", False)), third_party=bool(raw.get("third_party", False)),
                metered=bool(raw.get("metered", False)), timeout_s=raw.get("timeout_s"),
                keyless_headers={str(k): str(v) for k, v in (raw.get("keyless_headers") or {}).items()}, keyless_url=keyless_url, serp=dict(raw.get("serp") or {}),
            )
        return cls(servers, p)

    def pin(self, server: McpServerConfig, allow_loopback: bool = False) -> None:
        """Add or replace a server entry and write the file atomically."""
        if server.url:
            validate_server_url(server.url, allow_loopback)
        if server.keyless_url:
            validate_server_url(server.keyless_url, allow_loopback)
        self._servers[server.id] = server
        if self.path is None:
            return
        raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"servers": {}}
        raw.setdefault("servers", {})[server.id] = {
            "url": server.url, "enabled": server.enabled, "keyless": server.keyless,
            "auth": {"header": server.auth.header, "scheme": server.auth.scheme},
            "search_tools": list(server.search_tools), "fixed_args": server.fixed_args, "registry_name": server.registry_name,
            "source": server.source, "verified_on": server.verified_on, "notes": server.notes,
            "key_env": server.key_env, "json_only": server.json_only, "auto_select": server.auto_select,
            "verify_by_search": server.verify_by_search, "third_party": server.third_party, "metered": server.metered,
            "timeout_s": server.timeout_s, "keyless_headers": server.keyless_headers, "keyless_url": server.keyless_url, "serp": server.serp,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)
