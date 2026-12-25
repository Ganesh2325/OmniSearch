"""Provider logos: which file to serve, and fetching a brand's own icon from its website.

``python -m omnisearch.cli fetch-logo you`` downloads the icon You.com publishes on you.com. The download
is validated: public https hosts only, small, a real image, and no active content in SVG.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

from omnisearch.providers.base import HttpRequest, Transport
from omnisearch.security.url_guard import CheckedUrl, UnsafeUrlError, UrlGuard, fetch_with_redirect_validation

LOGO_DIR = Path(__file__).parent / "static" / "logos"
BRAND_SITES = {"you": "https://you.com/"}
MAX_PAGE = 2 * 1024 * 1024
MAX_ICON = 512 * 1024
_ACTIVE_SVG = re.compile(rb"<script|<foreignobject|javascript:|\son\w+\s*=|<!entity", re.I)


class LogoError(Exception):
    pass


def logo_url(provider_id: str, directory: Path = LOGO_DIR) -> str:
    for name in (f"{provider_id}.svg", f"{provider_id}.png", f"{provider_id}.ico", f"{provider_id}.placeholder.svg"):
        if (directory / name).is_file():
            return f"/logos/{name}"
    return f"/logos/{provider_id}.svg"


class _Icons(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        rel = a.get("rel", "").lower()
        if tag == "link" and "icon" in rel and a.get("href"):
            href = a["href"]
            rank = 0 if ".svg" in href or "svg" in a.get("type", "") else 1 if "apple-touch" in rel else 2
            self.found.append((rank, href))


def icon_extension(body: bytes) -> str | None:
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if body.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    head = body.lstrip()[:1000].lower()
    if (head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head)) and not _ACTIVE_SVG.search(body):
        return "svg"
    return None


async def fetch_logo(provider_id: str, transport: Transport, guard: UrlGuard | None = None, directory: Path = LOGO_DIR) -> Path:
    site = BRAND_SITES.get(provider_id)
    if not site:
        raise LogoError(f"No brand website is configured for '{provider_id}'")
    guard = guard or UrlGuard()

    async def once(checked: CheckedUrl):
        resp = await transport.send(HttpRequest("GET", checked.url, headers={"Accept": "text/html,image/*"}), 20.0)
        return resp.status, resp.headers, resp.body

    async def get(url: str, limit: int):
        if not url.lower().startswith("https://"):
            raise LogoError("Logo downloads must use https")
        resp = await fetch_with_redirect_validation(guard, url, once)
        if resp.status != 200:
            raise LogoError(f"{url} answered HTTP {resp.status}")
        if len(resp.body) > limit:
            raise LogoError(f"{url} is too large")
        return resp

    try:
        page = await get(site, MAX_PAGE)
        parser = _Icons()
        parser.feed(page.body.decode("utf-8", errors="replace"))
        candidates = [urljoin(page.url, href) for _, href in sorted(parser.found, key=lambda x: x[0])] + [urljoin(page.url, "/favicon.ico")]
        for url in candidates:
            try:
                body = (await get(url, MAX_ICON)).body
            except (LogoError, UnsafeUrlError):
                continue
            ext = icon_extension(body)
            if ext:
                for old in ("svg", "png", "ico"):
                    (directory / f"{provider_id}.{old}").unlink(missing_ok=True)
                target = directory / f"{provider_id}.{ext}"
                target.write_bytes(body)
                return target
    except UnsafeUrlError as exc:
        raise LogoError(str(exc)) from exc
    raise LogoError(f"No usable icon was found on {site}")
