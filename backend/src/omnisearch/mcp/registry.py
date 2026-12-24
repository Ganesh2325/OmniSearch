"""Client for the official MCP registry (https://registry.modelcontextprotocol.io).

Used to *discover* servers and to *verify* that a pinned URL really is listed under the expected registry name.
Registry content is untrusted data: descriptions are shown to the user as plain text and nothing here is
executed. Only ``remotes`` (hosted servers) are surfaced as usable; ``packages`` (code to install and run
locally) are listed for information and never launched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from omnisearch.domain.models import ErrorKind, ProviderError
from omnisearch.mcp.config import McpServerConfig
from omnisearch.providers.base import HttpRequest, Transport, raise_for_http_status

REGISTRY_BASE = "https://registry.modelcontextprotocol.io/v0/servers"


@dataclass(frozen=True)
class RemoteInfo:
    type: str
    url: str
    headers: tuple[str, ...] = ()  # names of headers the server asks for (e.g. Authorization)


@dataclass(frozen=True)
class RegistryEntry:
    name: str
    description: str
    version: str
    repository: str | None
    remotes: tuple[RemoteInfo, ...]
    packages: tuple[str, ...] = field(default_factory=tuple)  # "npm:@scope/pkg" style labels, informational only


def _text(v: Any, limit: int = 400) -> str:
    return v[:limit] if isinstance(v, str) else ""


def parse_entry(raw: dict[str, Any]) -> RegistryEntry | None:
    inner = raw.get("server")
    server: dict[str, Any] = inner if isinstance(inner, dict) else raw
    name = server.get("name")
    if not isinstance(name, str) or not name:
        return None
    remotes = []
    for r in server.get("remotes") or []:
        if isinstance(r, dict) and isinstance(r.get("url"), str):
            hdrs = tuple(str(h["name"]) for h in (r.get("headers") or []) if isinstance(h, dict) and isinstance(h.get("name"), str))
            remotes.append(RemoteInfo(_text(r.get("type"), 40), r["url"], hdrs))
    pkgs = []
    for p in server.get("packages") or []:
        if isinstance(p, dict):
            pkgs.append(f"{_text(p.get('registryType') or p.get('registry_name'), 20)}:{_text(p.get('identifier') or p.get('name'), 120)}")
    repo = server.get("repository")
    return RegistryEntry(
        name=name, description=_text(server.get("description")), version=_text(server.get("version"), 40),
        repository=_text(repo.get("url"), 200) if isinstance(repo, dict) else None, remotes=tuple(remotes), packages=tuple(pkgs),
    )


class RegistryClient:
    def __init__(self, transport: Transport, base_url: str = REGISTRY_BASE) -> None:
        if urlsplit(base_url).scheme != "https":
            raise ValueError("registry URL must be https")
        self._transport, self._base = transport, base_url

    async def search(self, query: str, limit: int = 10) -> list[RegistryEntry]:
        req = HttpRequest("GET", self._base, params={"search": query, "limit": min(max(limit, 1), 50)})
        resp = await self._transport.send(req, 20.0)
        raise_for_http_status("MCP registry", resp)
        data = resp.json()
        items = data.get("servers") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ProviderError(ErrorKind.PARSE, "Unexpected MCP registry response shape")
        entries = [e for e in (parse_entry(i) for i in items if isinstance(i, dict)) if e]
        # The registry can list several versions of one name; keep the first (newest-first order is not guaranteed, so prefer highest version string).
        best: dict[str, RegistryEntry] = {}
        for e in entries:
            if e.name not in best or e.version > best[e.name].version:
                best[e.name] = e
        return list(best.values())

    async def verify(self, cfg: McpServerConfig) -> tuple[bool, str]:
        """Is ``cfg.url`` listed as a remote under ``cfg.registry_name``?"""
        if not cfg.registry_name or not cfg.url:
            return False, "no registry_name or url pinned"
        found = [e for e in await self.search(cfg.registry_name, 20) if e.name == cfg.registry_name]
        if not found:
            return False, f"'{cfg.registry_name}' is not listed in the registry"
        want = cfg.url.rstrip("/")
        if any(r.url.rstrip("/") == want for r in found[0].remotes):
            return True, f"listed in registry as {found[0].name} v{found[0].version}"
        listed = ", ".join(r.url for r in found[0].remotes) or "no remotes"
        return False, f"pinned URL is not among the registry's remotes for {found[0].name} ({listed})"
