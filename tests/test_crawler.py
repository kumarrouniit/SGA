import asyncio
from collections import Counter
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx
import pytest
from fastapi.testclient import TestClient

from sga.api import create_app
from sga.config import Settings
from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.schemas import CrawlRequest
from sga.crawler.service import WebsiteCrawler
from sga.crawler.transport import PinnedHttpxTransport, PinnedNetworkBackend
from sga.crawler.urls import (
    canonicalize_url,
    parse_authorized_url,
    resolve_public_addresses,
)

ROOT = "https://guavatrees.com/"
ROBOTS = b"User-agent: *\nAllow: /\n"
PUBLIC_IP = "8.8.8.8"


def crawler_settings(**values: object) -> Settings:
    defaults: dict[str, object] = {
        "crawler_enabled": True,
        "crawler_cache_ttl_seconds": 0,
    }
    defaults.update(values)
    return Settings.model_validate(defaults)


def response(
    request: httpx.Request,
    *,
    content: bytes = b"<html><body><main>hello SEO</main></body></html>",
    status_code: int = 200,
    content_type: str = "text/html; charset=utf-8",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    response_headers = {"content-type": content_type}
    if headers:
        response_headers.update(headers)
    return httpx.Response(
        status_code, headers=response_headers, content=content, request=request
    )


def mock_transport(handler: Any) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


async def public_resolver(hostname: str) -> list[str]:
    assert hostname in {"guavatrees.com", "www.guavatrees.com"}
    return [PUBLIC_IP]


def test_url_policy_accepts_only_canonical_authorized_https_hosts() -> None:
    assert canonicalize_url("https://www.guavatrees.com/path#fragment") == (
        "https://www.guavatrees.com/path"
    )
    for url in (
        "http://guavatrees.com/",
        "https://notguavatrees.com/",
        "https://guavatrees.com.evil.test/",
        "https://evil.test/guavatrees.com/",
        "https://user@guavatrees.com/",
        "https://guavatrees.com:8443/",
        "https://127.0.0.1/",
        "https://localhost/",
        "https://guavatrees.com./",
    ):
        with pytest.raises(UrlRejected):
            parse_authorized_url(url)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.2.3.4",
        "169.254.169.254",
        "192.0.2.1",
        "::1",
        "fc00::1",
        "fe80::1",
    ],
)
def test_dns_rejects_private_reserved_loopback_and_link_local(
    address: str,
) -> None:
    async def resolver(_: str) -> list[str]:
        return [address]

    with pytest.raises(DnsRejected):
        asyncio.run(resolve_public_addresses("guavatrees.com", resolver))


def test_dns_rebinding_second_resolution_never_fetches_private_destination() -> None:
    lookups = 0
    fetched: list[str] = []

    async def resolver(_: str) -> list[str]:
        nonlocal lookups
        lookups += 1
        return [PUBLIC_IP] if lookups == 1 else ["127.0.0.1"]

    def handler(request: httpx.Request) -> httpx.Response:
        fetched.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert fetched == ["/robots.txt"]
    assert result.pages == []
    assert result.failures[0].code == "dns_rejected"


def test_pinned_backend_connects_to_validated_ip_not_hostname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeBackend(httpcore.AsyncNetworkBackend):
        def __init__(self) -> None:
            self.hosts: list[str] = []
            self.delegate: httpcore.AsyncNetworkBackend = httpcore.AsyncMockBackend([])

        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            self.hosts.append(host)
            return await self.delegate.connect_tcp(
                host,
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )

        async def connect_unix_socket(
            self,
            path: str,
            timeout: float | None = None,
            socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            return await self.delegate.connect_unix_socket(
                path,
                timeout=timeout,
                socket_options=socket_options,
            )

        async def sleep(self, seconds: float) -> None:
            await self.delegate.sleep(seconds)

    async def verify_pin() -> None:
        backend = PinnedNetworkBackend()
        fake = FakeBackend()
        monkeypatch.setattr(backend, "_backend", fake)
        backend.set_pins("guavatrees.com", [PUBLIC_IP])
        stream = await backend.connect_tcp(
            "guavatrees.com",
            443,
            timeout=1,
            local_address=None,
            socket_options=None,
        )
        await stream.aclose()
        assert fake.hosts == [PUBLIC_IP]
        with pytest.raises(httpcore.ConnectError, match="No validated DNS pin"):
            await backend.connect_tcp("www.guavatrees.com", 443)

    asyncio.run(verify_pin())


def test_crawler_settings_fixture_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        crawler_settings(crawler_max_response_bytes=1)


def test_pinned_httpx_transport_wires_backend_without_proxy() -> None:
    transport = PinnedHttpxTransport()
    try:
        assert transport._pool._network_backend is transport.pinned_backend
        assert transport._pool._proxy is None
    finally:
        asyncio.run(transport.aclose())


def test_redirect_to_unauthorized_host_is_blocked_before_request() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(str(request.url))
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(
            request,
            status_code=302,
            headers={"location": "https://evil.test/steal"},
        )

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert len(paths) == 2
    assert all("evil.test" not in path for path in paths)
    assert result.failures[0].code == "url_rejected"


def test_robots_disallow_is_respected() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert not request.headers.get("authorization")
        assert not request.headers.get("cookie", "").strip()
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nDisallow: /\n",
            )
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert requested == ["/robots.txt"]
    assert result.failures[0].code == "robots_disallowed"


def test_specific_robots_disallow_overrides_broad_allow() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\nDisallow: /private\n",
            )
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=f"{ROOT}private", max_pages=1))
    )

    assert requested == ["/robots.txt"]
    assert result.failures[0].code == "robots_disallowed"


@pytest.mark.parametrize(
    "rules,path,blocked",
    [
        ("Disallow: /private/*", "private/file", True),
        ("Disallow: /draft$", "draft", True),
        ("Disallow: /draft$", "draft-copy", False),
        ("Disallow: /*?preview=*$", "article?preview=yes", True),
        ("Disallow: /private/*\nAllow: /private/public$", "private/public", False),
        ("Disallow: /private/*\nAllow: /private/*", "private/file", False),
        ("Disallow: /file%2A$", "file%2A", True),
        ("Disallow: /file%2A$", "file-other", False),
    ],
)
def test_robots_patterns_are_enforced_before_fetch(rules, path, blocked):
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(request, content=("User-agent: *\n" + rules).encode())
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT + path, max_pages=1)))
    if blocked:
        assert requested == ["/robots.txt"]
        assert result.failures[0].code == "robots_disallowed"
    else:
        assert len(result.pages) == 1


def test_robots_disallowed_page_does_not_trigger_sitemap_fetch() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=(
                    b"User-agent: *\nDisallow: /\n"
                    b"Sitemap: https://guavatrees.com/sitemap.xml\n"
                ),
            )
        return response(
            request,
            content=b"<urlset><url><loc>https://guavatrees.com/about</loc></url></urlset>",
            content_type="application/xml",
        )

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=2))
    )

    assert requested == ["/robots.txt"]
    assert result.failures[0].code == "robots_disallowed"


def test_robots_fetch_error_fails_closed() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return response(request, status_code=503)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert requested == ["/robots.txt"]
    assert result.failures[0].code == "robots_unavailable"
    assert result.failures[0].http_status == 503


@pytest.mark.parametrize("recover", [True, False])
def test_robots_timeout_retries_once_and_fails_closed_if_unverified(recover: bool) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            if len(requested) == 1 or not recover:
                raise httpx.ReadTimeout("timed out reading robots.txt", request=request)
            return response(request, content=ROBOTS)
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )

    assert requested[:2] == ["/robots.txt", "/robots.txt"]
    if recover:
        assert requested[2:] == ["/"]
        assert len(result.pages) == 1
        assert not result.failures
    else:
        assert len(requested) == 2
        assert not result.pages
        assert result.failures[0].code == "robots_unavailable"
        assert "ReadTimeout" in result.failures[0].message


def test_malformed_robots_rules_fail_closed() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        return response(request, content=b"not a robots directive")

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    assert requested == ["/robots.txt"]
    assert result.failures[0].code == "robots_unavailable"


def test_robots_sitemap_urls_are_discovered_and_crawled_within_page_limit() -> None:
    requested: list[str] = []
    sitemap = b"""<?xml version="1.0"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://guavatrees.com/about</loc></url>
      <url><loc>https://guavatrees.com/services</loc></url>
    </urlset>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\nSitemap: https://guavatrees.com/sitemap.xml\n",
            )
        if request.url.path == "/sitemap.xml":
            return response(request, content=sitemap, content_type="application/xml")
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=3))
    )

    assert requested.count("/sitemap.xml") == 1
    assert [str(page.final_url) for page in result.pages] == [
        ROOT,
        "https://guavatrees.com/about",
        "https://guavatrees.com/services",
    ]
    assert {str(url) for url in result.site_discovery_urls} == {
        ROOT,
        "https://guavatrees.com/about",
        "https://guavatrees.com/services",
    }
    assert {str(url) for url in result.sitemap_urls} == {
        "https://guavatrees.com/about",
        "https://guavatrees.com/services",
    }
    assert not result.site_discovery_complete
    assert not result.crawl_coverage_complete


def test_sitemap_index_is_followed_within_file_limit() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\nSitemap: https://guavatrees.com/index.xml\n",
            )
        if request.url.path == "/index.xml":
            body = (
                b"<sitemapindex><sitemap><loc>"
                b"https://guavatrees.com/pages.xml"
                b"</loc></sitemap></sitemapindex>"
            )
            return response(request, content=body, content_type="application/xml")
        if request.url.path == "/pages.xml":
            body = (
                b"<urlset><url><loc>https://guavatrees.com/about</loc></url></urlset>"
            )
            return response(request, content=body, content_type="application/xml")
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=2))
    )

    assert requested.count("/index.xml") == 1
    assert requested.count("/pages.xml") == 1
    assert "https://guavatrees.com/about" in {
        str(url) for url in result.site_discovery_urls
    }


def test_sitemap_file_limit_is_enforced_per_crawl() -> None:
    requested_sitemaps: list[str] = []
    sitemap_directives = "".join(
        f"Sitemap: https://guavatrees.com/map-{index}.xml\n" for index in range(6)
    ).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\n" + sitemap_directives,
            )
        if request.url.path.startswith("/map-"):
            requested_sitemaps.append(request.url.path)
            return response(
                request,
                content=(
                    b"<urlset><url><loc>https://guavatrees.com/page"
                    + request.url.path.removeprefix("/map-")
                    .removesuffix(".xml")
                    .encode()
                    + b"</loc></url></urlset>"
                ),
                content_type="application/xml",
            )
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )

    assert len(requested_sitemaps) == 5
    assert any(failure.code == "sitemap_unavailable" for failure in result.failures)


def test_sitemap_rejects_external_urls_and_never_fetches_them() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\nSitemap: https://guavatrees.com/sitemap.xml\n",
            )
        if request.url.path == "/sitemap.xml":
            body = b"<urlset><url><loc>https://evil.test/private</loc></url></urlset>"
            return response(request, content=body, content_type="application/xml")
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=2))
    )

    assert not any("evil.test" in url for url in requested)
    assert [str(page.final_url) for page in result.pages] == [ROOT]
    assert not any("evil.test" in str(url) for url in result.site_discovery_urls)


def test_sitemap_path_disallowed_by_robots_is_not_fetched() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=(
                    b"User-agent: *\nAllow: /\nDisallow: /private.xml\n"
                    b"Sitemap: https://guavatrees.com/private.xml\n"
                ),
            )
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )

    assert requested == ["/robots.txt", "/"]
    assert result.pages
    assert any(failure.code == "sitemap_unavailable" for failure in result.failures)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_sitemap_doctype_and_entity_expansion_are_rejected(encoding: str) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=b"User-agent: *\nAllow: /\nSitemap: https://guavatrees.com/sitemap.xml\n",
            )
        if request.url.path == "/sitemap.xml":
            body = (
                "<!DOCTYPE urlset [<!ENTITY xxe SYSTEM "
                '"https://evil.test/private">]>'
                "<urlset><url><loc>&xxe;</loc></url></urlset>"
            ).encode(encoding)
            return response(request, content=body, content_type="application/xml")
        return response(request)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )

    assert not any("evil.test" in url for url in requested)
    assert result.pages
    assert any(failure.code == "sitemap_unavailable" for failure in result.failures)


def test_extracts_metadata_headings_links_images_and_visible_main_text() -> None:
    html = b"""
    <html>
      <head>
        <title> Guava Trees </title>
        <meta name="description" content="Tree care services">
        <meta name="robots" content="index, follow">
        <link rel="canonical" href="/services">
      </head>
      <body>
        <nav>Navigation text</nav>
        <main>
          <h1>Services</h1><h2>Tree Care</h2>
          <a href="/about" rel="nofollow">About us</a>
          <a href="https://outside.example/path">External partner</a>
          <a href="mailto:hello@example.test">Mail</a>
          <img src="/tree.jpg" alt="Mature tree">
          <script>ignore this script</script>
          <p style="display:none">hidden terms</p>
          <p>Visible tree services.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(
                request,
                content=ROBOTS,
                headers={"set-cookie": "crawler-test=must-not-be-sent"},
            )
        assert request.method == "GET"
        assert not request.headers.get("authorization")
        assert not request.headers.get("cookie", "").strip()
        return response(request, content=html)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    page = result.pages[0]
    assert str(page.final_url) == ROOT
    assert page.http_status == 200
    assert page.page_title == "Guava Trees"
    assert page.meta_description == "Tree care services"
    assert page.headings == ["Services", "Tree Care"]
    assert str(page.canonical_url) == "https://guavatrees.com/services"
    assert page.meta_robots == ["index", "follow"]
    assert [(link.anchor_text, link.destination) for link in page.internal_links] == [
        ("About us", "internal")
    ]
    assert page.internal_links[0].rel == ["nofollow"]
    assert page.link_evidence_complete is True
    assert [(link.anchor_text, link.destination) for link in page.outbound_links] == [
        ("External partner", "outbound")
    ]
    assert page.images[0].alt == "Mature tree"
    assert "Visible tree services." in page.main_text
    assert "hidden terms" not in page.main_text
    assert "ignore this script" not in page.main_text
    assert page.word_count == len(page.main_text.split())
    assert len(page.content_fingerprint) == 64


def test_internal_link_extraction_preserves_raw_href_and_accessible_evidence() -> None:
    html = b"""
    <html><body><main>
      <p>Tree care links:
        <a href="/tree#services" aria-label="Tree care services"
           title="Service details"><img src="/tree.jpg" alt="Tree pruning"></a>
      </p>
    </main></body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request, content=html)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    link = result.pages[0].internal_links[0]
    assert link.raw_destination == "/tree#services"
    assert link.anchor_text == ""
    assert link.image_alt_text == "Tree pruning"
    assert link.aria_label == "Tree care services"
    assert link.title_text == "Service details"
    assert "Tree care links" in (link.context or "")
    assert result.pages[0].link_evidence_complete is True


def test_link_extraction_cap_is_recorded_as_incomplete() -> None:
    anchors = "".join(
        f'<a href="/destination-{index}">destination {index}</a>'
        for index in range(201)
    ).encode()
    html = b"<html><body><main>" + anchors + b"</main></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request, content=html)

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    assert len(result.pages[0].internal_links) == 200
    assert result.pages[0].link_evidence_available is True
    assert result.pages[0].link_evidence_complete is False


def test_missing_metadata_and_broken_html_are_returned_safely() -> None:
    html = b"<html><main><h1>Broken<p>Still parseable &amp; visible"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request, content=html)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    page = result.pages[0]
    assert page.page_title is None
    assert page.meta_description is None
    assert page.canonical_url is None
    assert page.main_text == "Broken Still parseable & visible"


def test_http_404_is_observed_without_inventing_url_intent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request, status_code=404, content=b"<main>Not found</main>")

    result = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    assert result.pages[0].http_status == 404
    assert result.pages[0].main_text == "Not found"
    assert result.failures == []


def test_crawler_bounds_concurrent_requests_across_crawl_calls() -> None:
    active = 0
    peak = 0
    lock = asyncio.Lock()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        async with lock:
            active += 1
            peak = max(peak, active)
        try:
            await asyncio.sleep(0.01)
            if request.url.path == "/robots.txt":
                return response(request, content=ROBOTS)
            if request.url.path == "/":
                return response(
                    request,
                    content=b'<main><a href="/a">A</a><a href="/b">B</a></main>',
                )
            return response(request, content=b"<main>bounded</main>")
        finally:
            async with lock:
                active -= 1

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=httpx.MockTransport(handler),
    )

    async def run_crawls() -> None:
        await asyncio.gather(
            crawler.crawl(CrawlRequest(url=ROOT, max_pages=3, max_depth=1)),
            crawler.crawl(
                CrawlRequest(
                    url="https://www.guavatrees.com/",
                    max_pages=3,
                    max_depth=1,
                )
            ),
        )

    asyncio.run(run_crawls())
    assert peak == 2


def test_duplicate_internal_links_are_fetched_once_and_capped() -> None:
    counts: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        counts[request.url.path] += 1
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        if request.url.path == "/":
            return response(
                request,
                content=(
                    b'<main><a href="/about">A</a><a href="/about#team">B</a>'
                    b'<a href="/about?tab=one">C</a></main>'
                ),
            )
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(
        crawler.crawl(CrawlRequest(url=ROOT, max_pages=2, max_depth=1))
    )
    assert len(result.pages) == 2
    assert counts["/about"] == 1
    assert result.request_count == 3


def test_oversized_content_is_rejected() -> None:
    settings = crawler_settings(crawler_max_response_bytes=1024)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(
            request,
            content=b"x" * 2048,
            headers={"content-length": "2048"},
        )

    crawler = WebsiteCrawler(
        settings,
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert result.failures[0].code == "response_too_large"
    assert result.pages == []


def test_page_retry_recovers_one_timeout() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("timeout", request=request)
        return response(request, content=b"<html><title>FAQ</title></html>")

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert attempts == 2
    assert len(result.pages) == 1
    assert not result.failures


def test_timeout_and_wrong_content_type_are_explicit() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        raise httpx.ReadTimeout(
            "timeout",
            request=request,
        )

    timed_out = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(timeout_handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    assert timed_out.failures[0].code == "timeout"
    assert timed_out.request_count == 3  # robots.txt and two page attempts
    assert not timed_out.pages

    def type_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return response(request, content=ROBOTS)
        return response(request, content=b"plain", content_type="text/plain")

    wrong_type = asyncio.run(
        WebsiteCrawler(
            crawler_settings(),
            resolver=public_resolver,
            transport=mock_transport(type_handler),
        ).crawl(CrawlRequest(url=ROOT, max_pages=1))
    )
    assert wrong_type.failures[0].code == "unsupported_content_type"


def test_cache_reuses_successful_crawl_without_network() -> None:
    settings = crawler_settings(crawler_cache_ttl_seconds=60)
    counts: Counter[str] = Counter()

    def handler(request: httpx.Request) -> httpx.Response:
        counts[request.url.path] += 1
        return response(
            request,
            content=ROBOTS if request.url.path == "/robots.txt" else b"<main>ok</main>",
        )

    crawler = WebsiteCrawler(
        settings,
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    first = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    second = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert first.cached is False
    assert second.cached is True
    assert counts == Counter({"/robots.txt": 1, "/": 1})


def test_api_disabled_by_default_and_requires_loopback() -> None:
    app = create_app(
        Settings(),
    )
    disabled = TestClient(app, client=("127.0.0.1", 1234)).post(
        "/api/v1/crawl",
        json={"url": ROOT},
    )
    assert disabled.status_code == 404

    enabled = create_app(
        crawler_settings(),
    )
    nonlocal_client = TestClient(enabled, client=("203.0.113.10", 1234)).post(
        "/api/v1/crawl",
        json={"url": ROOT},
    )
    assert nonlocal_client.status_code == 403
    forwarded_client = TestClient(enabled, client=("127.0.0.1", 1234)).post(
        "/api/v1/crawl",
        headers={"x-forwarded-for": "127.0.0.1"},
        json={"url": ROOT},
    )
    assert forwarded_client.status_code == 403


def test_crawl_api_works_without_calling_claude() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert not request.headers.get("authorization")
        assert not request.headers.get("cookie", "").strip()
        requested.append(request.url.path)
        return response(
            request,
            content=ROBOTS
            if request.url.path == "/robots.txt"
            else b"<main>read-only</main>",
        )

    app = create_app(crawler_settings())
    app.state.website_crawler = WebsiteCrawler(
        crawler_settings(),
        resolver=public_resolver,
        transport=mock_transport(handler),
    )
    client = TestClient(app, client=("127.0.0.1", 1234))
    result = client.post("/api/v1/crawl", json={"url": ROOT, "max_pages": 1})
    assert result.status_code == 200
    assert result.json()["pages"][0]["main_text"] == "read-only"
    assert requested == ["/robots.txt", "/"]


def test_indented_json_ld_preserves_raw_bytes_and_validates_provenance():
    import hashlib

    from pydantic import ValidationError

    from sga.crawler.schemas import StructuredMarkupEvidence
    from sga.crawler.service import FetchedPage

    markup = '\n  {"@context":"https://schema.org","@type":"Organization"}\n'
    fetched = FetchedPage(
        requested_url=ROOT,
        url=ROOT,
        status=200,
        headers=httpx.Headers({"content-type": "text/html"}),
        body=(
            '<html><head><script type="application/ld+json">'
            + markup
            + "</script></head><body><main>Software development services.</main></body></html>"
        ).encode(),
        redirects=[],
    )
    page, _ = WebsiteCrawler(crawler_settings())._extract(fetched)
    evidence = page.structured_data_markup[0]
    assert evidence.markup == markup
    assert (
        evidence.source_ref
        == "markup-"
        + hashlib.sha256(f"json_ld\0{0}\0{ROOT}\0{markup}".encode()).hexdigest()[:16]
    )
    data = evidence.model_dump()
    data["markup"] = markup + " "
    with pytest.raises(ValidationError, match="source_ref"):
        StructuredMarkupEvidence.model_validate(data)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_chain_checks_each_page_before_request(status):
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return response(request, content=b"User-agent: *\nDisallow: /end?q=1$\n")
        target = "/middle" if request.url.path == "/" else "/end?q=1#fragment"
        return response(request, status_code=status, headers={"location": target})

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert requested == ["/robots.txt", "/", "/middle"]
    assert result.request_count == 3
    assert not result.pages
    assert [failure.code for failure in result.failures] == ["robots_disallowed"]


@pytest.mark.parametrize("policy", ["allow", "deny", "timeout", "loop"])
def test_redirect_uses_destination_host_policy(policy):
    requested = []
    destination = "https://www.guavatrees.com/landing"

    def handler(request):
        requested.append(str(request.url))
        if str(request.url) == ROOT + "robots.txt":
            return response(request, content=b"User-agent: *\nDisallow: /landing\n")
        if request.url.path == "/":
            return response(request, status_code=302, headers={"location": destination})
        if request.url.path == "/robots.txt":
            if policy == "timeout":
                raise httpx.ReadTimeout("fixture", request=request)
            if policy == "loop":
                return response(
                    request, status_code=301, headers={"location": "/robots.txt"}
                )
            rules = (
                ROBOTS if policy == "allow" else b"User-agent: *\nDisallow: /landing\n"
            )
            return response(request, content=rules)
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    attempts = 2 if policy == "timeout" else 1
    expected = [ROOT + "robots.txt", ROOT] + [
        "https://www.guavatrees.com/robots.txt"
    ] * attempts
    if policy == "allow":
        assert requested == expected + [destination]
        assert len(result.pages[0].redirects) == 1
        assert len(result.robots_evidence) == 2
    else:
        assert requested == expected
        assert not result.pages
        code = "robots_disallowed" if policy == "deny" else "robots_unavailable"
        assert [failure.code for failure in result.failures] == [code]


@pytest.mark.parametrize("route", ["direct", "redirect", "child", "unavailable"])
def test_sitemap_policy_failure_is_scoped_to_discovery(route):
    requested = []
    target = "https://www.guavatrees.com/private.xml"

    def handler(request):
        requested.append(str(request.url))
        if str(request.url) == ROOT + "robots.txt":
            source = target if route == "direct" else ROOT + "index.xml"
            return response(request, content=ROBOTS + f"Sitemap: {source}\n".encode())
        if request.url.path == "/robots.txt":
            if route == "unavailable":
                return response(request, status_code=503)
            return response(request, content=b"User-agent: *\nDisallow: /private.xml\n")
        if request.url.path == "/index.xml":
            if route == "child":
                xml = f"<sitemapindex><sitemap><loc>{target}</loc></sitemap></sitemapindex>"
                return response(
                    request, content=xml.encode(), content_type="application/xml"
                )
            return response(request, status_code=307, headers={"location": target})
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert target not in requested
    assert requested.count("https://www.guavatrees.com/robots.txt") == 1
    assert len(result.pages) == 1
    assert [failure.code for failure in result.failures] == ["sitemap_unavailable"]
    reason = "503" if route == "unavailable" else "disallowed"
    assert reason in result.failures[0].message


def test_denied_sitemaps_do_not_exhaust_discovery_budget() -> None:
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            rules = "User-agent: *\nDisallow: /private\n"
            rules += "".join(f"Sitemap: {ROOT}private{i}.xml\n" for i in range(5))
            rules += f"Sitemap: {ROOT}public.xml\n"
            return response(request, content=rules.encode())
        if request.url.path == "/public.xml":
            return response(
                request, content=b"<urlset/>", content_type="application/xml"
            )
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT, max_pages=1)))
    assert requested == ["/robots.txt", "/public.xml", "/"]
    assert len(result.sitemap_documents) == 1
    assert len(result.failures) == 5
    assert all("disallowed" in failure.message for failure in result.failures)


@pytest.mark.parametrize(
    "route", ["direct", "relative", "intermediate", "normalized", "retry"]
)
def test_prohibited_navigation_never_reaches_transport(route, caplog):
    paths = []

    def handler(request):
        path = request.url.path
        paths.append(path)
        if path == "/robots.txt":
            return response(request, content=b"User-agent: *\nDisallow: /excluded\n")
        if path == "/folder/start":
            if route == "retry" and paths.count(path) == 1:
                raise httpx.ReadTimeout("synthetic timeout", request=request)
            location = (
                ROOT + "folder/../excluded" if route == "normalized" else "../excluded"
            )
            return response(
                request,
                status_code=302,
                headers={"location": location + "?marker=synthetic"},
            )
        if path == "/excluded" and route == "intermediate":
            return response(request, status_code=302, headers={"location": "/allowed"})
        return response(request)

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    seed = "excluded" if route == "direct" else "folder/start"
    result = asyncio.run(crawler.crawl(CrawlRequest(url=ROOT + seed, max_pages=1)))
    attempts = 0 if route == "direct" else 2 if route == "retry" else 1
    assert paths == ["/robots.txt"] + ["/folder/start"] * attempts
    assert not result.pages
    assert [item.code for item in result.failures] == ["robots_disallowed"]
    assert len(result.page_attempts) == attempts
    assert "marker=synthetic" not in result.model_dump_json() + caplog.text


@pytest.mark.parametrize("mode", ["allowed", "redirect_loop", "redirect_limit"])
def test_relative_redirect_bounds_and_policy_cache(mode):
    paths = []

    def handler(request):
        path = request.url.path
        paths.append(path)
        if path == "/robots.txt":
            return response(request, status_code=302, headers={"location": "/rules"})
        if path == "/rules":
            return response(request, content=ROBOTS)
        step = int(path.rsplit("/", 1)[1])
        if mode == "allowed" and step == 5:
            return response(request)
        target = "0" if mode == "redirect_loop" and step else str(step + 1)
        return response(request, status_code=302, headers={"location": target})

    crawler = WebsiteCrawler(
        crawler_settings(), resolver=public_resolver, transport=mock_transport(handler)
    )
    result = asyncio.run(
        crawler.crawl(CrawlRequest(url=ROOT + "folder/0", max_pages=1))
    )
    count = 2 if mode == "redirect_loop" else 6
    assert paths == ["/robots.txt", "/rules"] + [f"/folder/{i}" for i in range(count)]
    assert len(result.robots_attempts) == 1
    if mode == "allowed":
        assert str(result.pages[0].final_url) == ROOT + "folder/5"
        assert len(result.pages[0].redirects) == 5
        assert not result.failures
    else:
        assert not result.pages
        assert [item.code for item in result.failures] == [mode]
