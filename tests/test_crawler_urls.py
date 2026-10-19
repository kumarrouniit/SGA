import asyncio
import socket
from urllib.parse import urlsplit

import httpcore
import pytest

from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.transport import PinnedNetworkBackend
from sga.crawler.urls import (
    canonicalize_url,
    parse_authorized_url,
    resolve_public_addresses,
    system_resolve,
)


def test_pinned_backend_implements_httpcore_public_network_interface() -> None:
    assert isinstance(PinnedNetworkBackend(), httpcore.AsyncNetworkBackend)


def test_url_policy_preserves_canonical_allowed_host_behavior() -> None:
    assert canonicalize_url("https://guavatrees.com?source=test#section") == (
        "https://guavatrees.com/?source=test"
    )
    assert canonicalize_url("https://www.guavatrees.com/path#fragment") == (
        "https://www.guavatrees.com/path"
    )
    assert canonicalize_url("https://GUAVATREES.COM:443/a%2Fb?q=x#fragment") == (
        "https://guavatrees.com/a%2Fb?q=x"
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://guavatrees.com/",
        "https://notguavatrees.com/",
        "https://guavatrees.com.evil.test/",
        "https://evil.test/guavatrees.com/",
        "https://user@guavatrees.com/",
        "https://guavatrees.com:8443/",
        "https://guavatrees.com:444/",
        "https://guavatrees.com:notaport/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://localhost/",
        "https://guavatrees.com./",
        "https:///missing-host",
        "https://guavatrees.com%2eevil.test/",
        "https://guavátrees.com/",
        "https://xn--guavtrees-9za.com/",
        "https://[malformed/",
    ],
)
def test_url_policy_rejects_unauthorized_and_malformed_urls(url: str) -> None:
    with pytest.raises(UrlRejected):
        parse_authorized_url(url)


def test_canonicalize_url_rejects_unexpected_missing_hostname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "sga.crawler.urls.parse_authorized_url",
        lambda _: urlsplit("https:///missing-host"),
    )

    with pytest.raises(UrlRejected, match="URL host is not authorized"):
        canonicalize_url("https://guavatrees.com/")


def test_system_resolve_extracts_ipv4_and_ipv6_socket_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_getaddrinfo(
        *_: object,
        **__: object,
    ) -> list[
        tuple[
            object,
            object,
            object,
            object,
            tuple[str, int] | tuple[str, int, int, int],
        ]
    ]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443)),
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                0,
                "",
                ("2001:4860:4860::8888", 443, 0, 0),
            ),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443)),
        ]

    async def resolve() -> list[str]:
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
        return await system_resolve("guavatrees.com")

    assert asyncio.run(resolve()) == ["8.8.8.8", "2001:4860:4860::8888"]


def test_system_resolve_rejects_non_string_socket_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_getaddrinfo(
        *_: object,
        **__: object,
    ) -> list[tuple[object, object, object, object, tuple[object, ...]]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (1234, 443))]

    async def resolve() -> None:
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
        await system_resolve("guavatrees.com")

    with pytest.raises(DnsRejected, match="DNS returned an invalid address"):
        asyncio.run(resolve())


def test_dns_resolution_does_not_expand_the_host_allowlist() -> None:
    async def resolve(_: str) -> list[str]:
        return ["8.8.8.8"]

    with pytest.raises(UrlRejected, match="URL host is not authorized"):
        asyncio.run(resolve_public_addresses("example.com", resolve))
