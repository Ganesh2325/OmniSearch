import asyncio
import json
import os
from pathlib import Path

import pytest

from omnisearch.providers.base import HttpRequest, HttpResponse

FIXTURES = Path(__file__).parent / "fixtures"
os.environ["OMNISEARCH_ENV_FILE"] = os.devnull  # a developer's real keys must never reach a test


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run(coro):
    return asyncio.run(coro)


def json_response(payload, status: int = 200, headers: dict | None = None) -> HttpResponse:
    return HttpResponse(status, headers or {}, json.dumps(payload).encode())


class FakeTransport:
    """Scripted transport. ``routes`` maps a URL prefix to a response, a list of responses
    (consumed in order, the last repeats), an exception, or an async callable(request)."""

    def __init__(self, routes: dict | None = None):
        self.routes = routes or {}
        self.requests: list[HttpRequest] = []

    async def send(self, request: HttpRequest, timeout: float) -> HttpResponse:
        self.requests.append(request)
        for prefix, handler in self.routes.items():
            if request.url.startswith(prefix):
                if isinstance(handler, list):
                    item = handler.pop(0) if len(handler) > 1 else handler[0]
                else:
                    item = handler
                if callable(item):
                    item = await item(request)
                if isinstance(item, BaseException):
                    raise item
                return item
        raise AssertionError(f"unexpected request {request.method} {request.url}")


@pytest.fixture
def fake():
    return FakeTransport()
