import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from sga.config import Settings
from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.schemas import CrawlRequest, PageEvidence
from sga.crawler.service import WebsiteCrawler
from sga.crawler.urls import (
    canonical_public_url,
    canonicalize_url,
    resolve_public_addresses,
    set_property_hosts,
)
from sga.site_profile import crawl_priority, detect_site, prioritize_action


def page(path="/", text="", headings=None):
    return PageEvidence(
        final_url="https://new-client.example" + path,
        http_status=200,
        headings=headings or [],
        main_text=text,
        word_count=len(text.split()),
        internal_links=[],
        outbound_links=[],
        images=[],
        meta_robots=[],
        fetched_at=datetime.now(UTC),
        content_fingerprint="a" * 64,
    )


@pytest.mark.parametrize(
    "path,text,expected",
    [
        ("/products/shoes", "Add to cart", "ecommerce"),
        ("/pricing", "Start your free trial with our software platform", "saas"),
        (
            "/services/design",
            "Our services include software development",
            "service_business",
        ),
        ("/locations/london", "Opening hours and visit our store", "local_business"),
        ("/news/story", "Latest news from the editorial team", "publisher"),
        ("/docs/install", "Developer documentation and API reference", "documentation"),
        ("/portfolio/work", "My portfolio and selected work", "portfolio"),
        ("/donate", "Support our registered charity", "nonprofit"),
    ],
)
def test_type_requires_independent_signals_and_cites_observations(path, text, expected):
    result = detect_site([page(path, text)])
    assert result["website_type"] == expected
    assert result["confidence"] == "medium"
    assert len(result["evidence"]) == 2
    assert all(
        e["url"].startswith("https://new-client.example/") for e in result["evidence"]
    )
    assert crawl_priority("https://new-client.example" + path, result) == 0


def test_blog_volume_does_not_override_business_and_mixed_type_is_uncertain():
    pages = [
        page("/services", "Our services"),
        *[page(f"/blog/{i}", "Latest news") for i in range(100)],
    ]
    result = detect_site(pages)
    assert result["website_type"] == "service_business"
    assert result["secondary_types"] == ["publisher"]
    mixed = detect_site(
        [page("/products", "Add to cart"), page("/services", "Our services")]
    )
    assert mixed["confidence"] == "low"


def test_unknown_and_failed_pages_do_not_invent_type():
    assert detect_site([])["website_type"] == "unknown"
    assert detect_site([page("/products")])["website_type"] == "unknown"
    failed = page("/products", "Add to cart").model_copy(update={"http_status": 404})
    assert detect_site([failed])["website_type"] == "unknown"


def test_priorities_keep_confirmed_blockers_first_and_preserve_evidence():
    profile = detect_site([page("/services", "Our services")])
    blocker = {
        "rule_id": "HTTP_ERROR",
        "module": "technical",
        "evidence_label": "confirmed_issue",
        "affected_urls": ["https://new-client.example/blog/missing"],
        "priority": "high",
    }
    advisory = {
        "rule_id": "TITLE_LENGTH",
        "module": "onpage",
        "evidence_label": "advisory",
        "affected_urls": ["https://new-client.example/services"],
        "priority": "info",
    }
    assert (
        prioritize_action(blocker, profile)[0] < prioritize_action(advisory, profile)[0]
    )
    assert advisory["evidence_label"] == "advisory" and advisory["priority"] == "info"
    assert "service_business" in advisory["priority_reason"]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://localhost",
        "https://127.0.0.1",
        "https://private.internal",
        "https://user:pass@example.com",
        "https://example.com:444",
        "https://example.com./",
    ],
)
def test_public_syntax_rejects_unsafe_url_shapes(url):
    with pytest.raises(UrlRejected):
        canonical_public_url(url)


def test_new_hostname_needs_explicit_scope_and_dns_stays_public():
    assert (
        canonical_public_url("https://new-client.example/#part")
        == "https://new-client.example/"
    )
    with pytest.raises(UrlRejected):
        canonicalize_url("https://new-client.example/")

    async def check():
        set_property_hosts(frozenset({"new-client.example"}))
        assert canonicalize_url("https://new-client.example/")
        with pytest.raises(UrlRejected):
            canonicalize_url("https://other-client.example/")

        async def private(host):
            return ["127.0.0.1"]

        with pytest.raises(DnsRejected):
            await resolve_public_addresses("new-client.example", private)

    asyncio.run(check())
    with pytest.raises(UrlRejected):
        canonicalize_url("https://new-client.example/")


def test_new_domain_store_crawl_prioritizes_product_before_blog_and_blocks_redirect():
    async def resolve(host):
        return ["8.8.8.8"]

    def respond(request):
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /",
                headers={"content-type": "text/plain"},
            )
        if path.endswith(".xml"):
            return httpx.Response(404)
        if path == "/escape":
            return httpx.Response(
                302, headers={"location": "https://other-client.example/"}
            )
        html = (
            '<html><title>Store</title><main>Add to cart<a href="/blog">Blog</a><a href="/products">Products</a><a href="/escape">More</a></main></html>'
            if path == "/"
            else "<html><title>Page</title><main>Useful main content</main></html>"
        )
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    async def crawl():
        set_property_hosts(frozenset({"new-client.example"}))
        crawler = WebsiteCrawler(
            Settings(_env_file=None),
            resolver=resolve,
            transport=httpx.MockTransport(respond),
        )
        return await crawler.crawl(
            CrawlRequest(
                url="https://new-client.example/",
                full_site=True,
                max_pages=500,
                max_depth=50,
            )
        )

    result = asyncio.run(crawl())
    assert [str(p.final_url) for p in result.pages][:3] == [
        "https://new-client.example/",
        "https://new-client.example/products",
        "https://new-client.example/blog",
    ]
    assert any(f.code == "url_rejected" for f in result.failures)
    assert detect_site(result.pages)["website_type"] == "ecommerce"


def test_type_profile_and_priority_rationale_survive_report_exports():
    from sga.markdown_report import render_markdown
    from sga.report_summary import summarize

    profile = detect_site([page("/products", "Add to cart")])
    report = {
        "status": "partial",
        "site_profile": profile,
        "pages_collected": 1,
        "onpage": {
            "findings": [
                {
                    "rule_id": "HEADING_MISSING",
                    "title": "Missing heading",
                    "status": "verified",
                    "priority": "medium",
                    "affected_url": "https://new-client.example/products",
                }
            ]
        },
    }
    digest = summarize(report)
    assert digest["site_profile"] == profile
    assert digest["actions"][0]["site_relevance"] == "core_pages"
    markdown = render_markdown(
        {"requested_url": "https://new-client.example/", "report": report}
    )
    assert "Website type and audit focus" in markdown
    assert "ecommerce" in markdown and "Priority reason" in markdown
    assert "Assumed goal" in markdown


def test_homepage_business_is_not_reclassified_by_ecommerce_blog_and_product_example():
    from types import SimpleNamespace

    homepage = page("/", "Our services include software development").model_copy(
        update={
            "internal_links": [
                SimpleNamespace(url="https://new-client.example/services/"),
                SimpleNamespace(url="https://new-client.example/products/"),
            ]
        }
    )
    article = page(
        "/blog/ecommerce-guide", "Shopping cart and software platform advice"
    )
    product = page("/products/example", "A software product").model_copy(
        update={
            "structured_data_markup": [
                SimpleNamespace(format="json_ld", markup='{"@type":"Product"}')
            ]
        }
    )
    service = page("/services/engineering", "Our services").model_copy(
        update={
            "structured_data_markup": [
                SimpleNamespace(
                    format="json_ld",
                    markup='{"@type":"Service","offers":{"@type":"Offer"}}',
                )
            ]
        }
    )
    result = detect_site([homepage, article, product, service])
    assert result["website_type"] == "service_business"
    assert result["selection_basis"] == "homepage_signals_supported_by_crawl"
    assert result["confidence"] == "high"
    assert "ecommerce" in result["secondary_types"]
    assert "services" in result["priority_paths"]


def test_offer_markup_alone_does_not_make_a_service_site_a_store():
    from types import SimpleNamespace

    service = page("/products/", "Custom development").model_copy(
        update={
            "structured_data_markup": [
                SimpleNamespace(
                    format="json_ld",
                    markup='{"@type":"Service","offers":{"@type":"Offer"}}',
                )
            ]
        }
    )
    assert detect_site([service])["website_type"] == "unknown"
