"""Standard-library HTTP transport.

Blocking ``urllib`` calls run in a worker thread so the event loop stays free.
Production deployments may replace this with an httpx-based ``Transport``; the
adapters only depend on the ``Transport`` protocol.
"""

from __future__ import annotations

import asyncio
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from omnisearch.domain.models import ErrorKind, ProviderError
from omnisearch.providers.base import HttpRequest, HttpResponse

MAX_RESPONSE_BYTES = 10 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Provider APIs must not redirect; following one could leak the API key header."""

    def redirect_request(self, *args, **kwargs):  # noqa: D401
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class UrllibTransport:
    def __init__(self, user_agent: str = "OmniSearch/0.1") -> None:
        self._ua = user_agent

    async def send(self, request: HttpRequest, timeout: float) -> HttpResponse:
        return await asyncio.wait_for(
            asyncio.to_thread(self._send_blocking, request, timeout), timeout=timeout + 1
        )

    def _send_blocking(self, request: HttpRequest, timeout: float) -> HttpResponse:
        url = request.url
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise ProviderError(ErrorKind.BAD_REQUEST, "Only http(s) URLs are allowed", retryable=False)
        if request.params:
            clean = {k: v for k, v in request.params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(clean, doseq=True)}"
        data = None
        headers = {"User-Agent": self._ua, "Accept": "application/json", **request.headers}
        if request.json_body is not None:
            data = json.dumps(request.json_body).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=headers, method=request.method.upper())
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                return HttpResponse(resp.status, dict(resp.headers.items()), resp.read(MAX_RESPONSE_BYTES))
        except urllib.error.HTTPError as err:
            body = err.read(MAX_RESPONSE_BYTES) if err.fp else b""
            return HttpResponse(err.code, dict(err.headers.items()) if err.headers else {}, body)
        except TimeoutError as exc:
            raise ProviderError(ErrorKind.TIMEOUT, "Request timed out") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise ProviderError(ErrorKind.TIMEOUT, "Request timed out") from exc
            raise ProviderError(ErrorKind.NETWORK, "Network error") from exc
