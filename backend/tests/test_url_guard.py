import asyncio

import pytest

from omnisearch.security.url_guard import UnsafeUrlError, UrlGuard, fetch_with_redirect_validation, is_public_address

DNS = {
    "example.com": ["93.184.216.34"],
    "evil.test": ["10.0.0.5"],
    "mixed.test": ["93.184.216.34", "192.168.1.10"],
    "meta.test": ["169.254.169.254"],
    "v6loop.test": ["::1"],
    "mapped.test": ["::ffff:127.0.0.1"],
    "cgnat.test": ["100.64.1.1"],
    "nxdomain.test": [],
    "public6.test": ["2606:4700:4700::1111"],
}


async def fake_resolver(host, port):
    # IP literals resolve to themselves, as getaddrinfo would
    import ipaddress
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        return DNS.get(host, [])


guard = UrlGuard(fake_resolver)


def check(url):
    return asyncio.run(guard.check(url))


def test_accepts_public_http_and_https():
    c = check("https://example.com/path?q=1")
    assert c.host == "example.com" and c.port == 443 and c.addresses == ("93.184.216.34",)
    assert check("http://example.com").port == 80
    assert check("https://public6.test/").addresses == ("2606:4700:4700::1111",)


@pytest.mark.parametrize("url", [
    "ftp://example.com/x", "file:///etc/passwd", "gopher://example.com", "javascript:alert(1)", "data:text/html,hi",
    "http://localhost/", "http://LOCALHOST./", "http://api.localhost/", "http://printer.local/", "http://db.internal/",
    "http://127.0.0.1/", "http://127.1/", "http://0.0.0.0/", "http://10.0.0.1/", "http://172.16.5.4/", "http://192.168.0.1/",
    "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://[fe80::1]/",
    "http://100.64.0.1/", "http://224.0.0.1/", "http://255.255.255.255/",
    "http://evil.test/", "http://mixed.test/", "http://meta.test/", "http://v6loop.test/", "http://mapped.test/", "http://cgnat.test/",
    "http://nxdomain.test/",
    "http://user:pw@example.com/", "http://user@example.com/",
    "https://example.com:8443/", "http://example.com:22/", "http://example.com:99999/",
    "", "   ", "http://", "https://example.com/a b", "https://exa\nmple.com/", "http://example.com/" + "a" * 2100,
])
def test_blocks_unsafe_urls(url):
    with pytest.raises(UnsafeUrlError):
        check(url)


def test_error_message_does_not_reveal_resolved_internal_address():
    with pytest.raises(UnsafeUrlError) as e:
        check("http://evil.test/")
    assert "10.0.0.5" not in str(e.value)


def test_is_public_address():
    assert is_public_address("8.8.8.8") and is_public_address("2606:4700:4700::1111")
    for a in ("127.0.0.1", "10.1.1.1", "192.168.1.1", "169.254.169.254", "::1", "::ffff:10.0.0.1", "0.0.0.0", "fc00::1", "not-an-ip", "100.127.255.255"):
        assert not is_public_address(a)


def fetcher(script):
    calls = []

    async def fetch_once(checked):
        calls.append(checked.url)
        return script[checked.url]

    return fetch_once, calls


def test_redirects_are_followed_only_through_safe_hops():
    fetch, calls = fetcher({
        "https://example.com/a": (302, {"Location": "/b"}, b""),
        "https://example.com/b": (200, {}, b"ok"),
    })
    r = asyncio.run(fetch_with_redirect_validation(guard, "https://example.com/a", fetch))
    assert r.status == 200 and r.body == b"ok" and r.redirects == 1 and r.url == "https://example.com/b"


@pytest.mark.parametrize("target", ["http://169.254.169.254/latest", "http://evil.test/", "http://localhost/admin", "file:///etc/passwd", "https://example.com:8443/"])
def test_redirect_to_internal_target_is_blocked_before_it_is_fetched(target):
    fetch, calls = fetcher({"https://example.com/a": (301, {"location": target}, b"")})
    with pytest.raises(UnsafeUrlError):
        asyncio.run(fetch_with_redirect_validation(guard, "https://example.com/a", fetch))
    assert calls == ["https://example.com/a"]  # the internal hop was never requested


def test_redirect_loop_and_missing_location():
    fetch, _ = fetcher({"https://example.com/a": (302, {"Location": "/a"}, b"")})
    with pytest.raises(UnsafeUrlError, match="Too many redirects"):
        asyncio.run(fetch_with_redirect_validation(guard, "https://example.com/a", fetch))
    fetch2, _ = fetcher({"https://example.com/a": (302, {}, b"")})
    with pytest.raises(UnsafeUrlError, match="Location"):
        asyncio.run(fetch_with_redirect_validation(guard, "https://example.com/a", fetch2))


@pytest.mark.parametrize("url", [
    "http://127.1/", "http://2130706433/", "http://0x7f.0.0.1/", "http://0177.0.0.1/", "http://[::ffff:7f00:1]/", "http://0/",
])
def test_numeric_ip_obfuscation_is_blocked_with_the_real_resolver(url):
    """IP literals need no DNS, so this runs offline against the real getaddrinfo normalisation."""
    from omnisearch.security.url_guard import system_resolver
    with pytest.raises(UnsafeUrlError):
        asyncio.run(UrlGuard(system_resolver).check(url))
