"""URL validation and SSRF protection.

Used before any URL is handed to an extraction provider or fetched by us.

Rules:
* scheme must be http or https; no userinfo; only ports 80 and 443;
* hostname must resolve, and *every* resolved address must be public;
* private, loopback, link-local (incl. cloud metadata 169.254.169.254), CGNAT,
  multicast, reserved and unspecified ranges are rejected, as are IPv4-mapped IPv6 forms of those;
* every redirect hop is re-validated and the hop count is capped.

DNS rebinding: ``check`` returns the validated addresses. Callers that perform the connection
themselves must connect to one of those addresses (pin) instead of resolving again.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443}
MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5

_CGNAT = ipaddress.ip_network("100.64.0.0/10")

Resolver = Callable[[str, int], Awaitable[list[str]]]


class UnsafeUrlError(ValueError):
    """The URL failed validation. The message is safe to show to users."""


@dataclass(frozen=True)
class CheckedUrl:
    url: str
    host: str
    port: int
    addresses: tuple[str, ...]


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError("Hostname could not be resolved") from exc
    return sorted({str(info[4][0]) for info in infos})


def is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # strip IPv6 zone id
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_address(str(ip.ipv4_mapped))
        if ip.sixtofour is not None and not is_public_address(str(ip.sixtofour)):
            return False
        if ip.teredo is not None:
            return False
    if ip in _CGNAT:
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_unspecified)


class UrlGuard:
    def __init__(self, resolver: Resolver = system_resolver, allowed_ports: set[int] | None = None) -> None:
        self._resolve = resolver
        self._ports = allowed_ports or ALLOWED_PORTS

    async def check(self, url: str) -> CheckedUrl:
        if not isinstance(url, str) or not url.strip():
            raise UnsafeUrlError("URL is empty")
        url = url.strip()
        if len(url) > MAX_URL_LENGTH:
            raise UnsafeUrlError("URL is too long")
        if any(ord(c) < 0x21 or ord(c) == 0x7F for c in url):
            raise UnsafeUrlError("URL contains whitespace or control characters")
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as exc:
            raise UnsafeUrlError("URL is malformed") from exc
        if parts.scheme.lower() not in ALLOWED_SCHEMES:
            raise UnsafeUrlError("Only http and https URLs are allowed")
        if parts.username is not None or parts.password is not None:
            raise UnsafeUrlError("URLs with embedded credentials are not allowed")
        host = parts.hostname
        if not host:
            raise UnsafeUrlError("URL has no hostname")
        host = host.rstrip(".").lower()
        port = port or (443 if parts.scheme.lower() == "https" else 80)
        if port not in self._ports:
            raise UnsafeUrlError(f"Port {port} is not allowed")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
            raise UnsafeUrlError("Local hostnames are not allowed")
        addresses = await self._resolve(host, port)
        if not addresses:
            raise UnsafeUrlError("Hostname could not be resolved")
        bad = [a for a in addresses if not is_public_address(a)]
        if bad:
            # Do not echo resolved internal addresses back to the caller.
            raise UnsafeUrlError("URL points to a private or reserved network address")
        return CheckedUrl(url=url, host=host, port=port, addresses=tuple(addresses))


@dataclass
class GuardedResponse:
    url: str  # final URL after validated redirects
    status: int
    headers: dict[str, str]
    body: bytes
    redirects: int = 0


FetchOnce = Callable[[CheckedUrl], Awaitable[tuple[int, dict[str, str], bytes]]]


async def fetch_with_redirect_validation(
    guard: UrlGuard, url: str, fetch_once: FetchOnce, *, max_redirects: int = MAX_REDIRECTS
) -> GuardedResponse:
    """Follow redirects manually, validating each hop. ``fetch_once`` must NOT follow redirects."""
    current = url
    for hop in range(max_redirects + 1):
        checked = await guard.check(current)
        status, headers, body = await fetch_once(checked)
        if status in (301, 302, 303, 307, 308):
            location = next((v for k, v in headers.items() if k.lower() == "location"), None)
            if not location:
                raise UnsafeUrlError("Redirect without a Location header")
            current = urljoin(checked.url, location)
            continue
        return GuardedResponse(checked.url, status, headers, body, redirects=hop)
    raise UnsafeUrlError("Too many redirects")
