from datetime import timedelta

import pytest
from test_keyword_research_v2 import _crawl, _page

from sga.automatic_sources import SourceUnavailable
from sga.business_competitors import qualify_business_competitors
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.crawler.schemas import LinkEvidence
from sga.crawler.urls import set_property_hosts


def page(url, body, links=()):
    return _page(url=url, body=body).model_copy(
        update={
            "page_title": "Custom Software Development",
            "internal_links": [
                LinkEvidence(
                    url=l,
                    anchor_text="Custom software development",
                    destination="internal",
                    rel=[],
                )
                for l in links
            ],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,market,cached",
    [
        (2840, "USA", False),
        (2840, "USA", True),
        (2356, "India", False),
        (2784, "Dubai", False),
        (2682, "Saudi Arabia", False),
    ],
)
async def test_qualified_business_has_real_service_audience_market_citations(
    code, market, cached
):
    set_property_hosts(frozenset({"guavatrees.com", "www.guavatrees.com"}))
    home = page(
        "https://guavatrees.com/",
        "We develop custom software development solutions for businesses and startups.",
        ["https://guavatrees.com/services/custom-software-development/"],
    )

    class Provider:
        def __init__(self):
            self.competitor_collection = {}

        async def _items(self, path, task):
            assert task["location_code"] == code
            expected = (
                "software development company "
                if code == 2682
                else "custom software development services "
                if code == 2840
                else "custom software development company "
            )
            assert task["keyword"].startswith(expected)
            return [{"type": "organic", "domain": "provider.example"}]

    class Crawler:
        async def crawl(self, request):
            if "guavatrees.com" in request.url:
                p = page(
                    request.url,
                    "Custom software development services for businesses and startups.",
                )
                p = p.model_copy(
                    update={"fetched_at": p.fetched_at + timedelta(minutes=1)}
                )
            elif request.url.endswith(".example/"):
                p = page(
                    request.url,
                    f"We develop custom software development services for businesses in {market}.",
                    ["https://provider.example/services/custom-software-development/"],
                )
            else:
                p = page(
                    request.url,
                    f"Our developers provide custom software development services for businesses in {market}.",
                )
            return _crawl(p).model_copy(update={"completed_at": p.fetched_at})

    provider = Provider()
    discovery = (
        {
            "search_query": "custom software development company United States",
            "serp_results": [{"type": "organic", "domain": "provider.example"}],
            "qualified_businesses": [{"name": "provider.example"}],
        }
        if cached
        else None
    )
    request = await qualify_business_competitors(
        provider,
        "https://guavatrees.com/",
        _crawl(home),
        Crawler(),
        location_code=code,
        discovery=discovery,
    )
    if discovery:
        assert provider.competitor_collection["serp_reused"]
    result = CompetitorIntelligenceEngine().analyze(request)
    assert request.guava_crawl_evidence.completed_at >= max(
        p.fetched_at for p in request.guava_crawl_evidence.pages
    )
    assert not request.guava_crawl_evidence.crawl_coverage_complete
    assert not request.homepage_comparison_only
    assert result.qualifications[0].classification == "direct_competitor"
    assert result.comparisons
    assert any(x.status == "observed" for x in result.comparisons)
    facts = provider.competitor_collection["qualified_businesses"][0]["facts"]
    assert all(f and f["attribute"].lower() in f["excerpt"].lower() for f in facts)
    assert all(
        p.page_type == "service"
        for p in request.candidates[0].pages
        if "/services/" in str(p.url)
    )


@pytest.mark.asyncio
async def test_directory_and_missing_market_are_never_promoted_to_competitors():
    set_property_hosts(frozenset({"guavatrees.com"}))
    home = page(
        "https://guavatrees.com/",
        "Custom software development for businesses",
        ["https://guavatrees.com/services/custom-software-development/"],
    )

    class Provider:
        def __init__(self):
            self.competitor_collection = {}

        async def _items(self, *args):
            return [
                {"type": "organic", "domain": "einforma.com"},
                {"type": "organic", "domain": "unknown.example"},
            ]

    class Crawler:
        async def crawl(self, request):
            return _crawl(
                page(
                    request.url,
                    "We develop custom software development for businesses",
                    ["https://unknown.example/services/custom-software-development/"],
                )
            )

    provider = Provider()
    with pytest.raises(SourceUnavailable, match="No candidate met all business"):
        await qualify_business_competitors(
            provider,
            "https://guavatrees.com/",
            _crawl(home),
            Crawler(),
            location_code=2840,
        )
    assert len(provider.competitor_collection["rejected_candidates"]) == 2


@pytest.mark.asyncio
async def test_regional_service_entry_works_when_homepage_is_unavailable_without_new_search():
    set_property_hosts(frozenset({"guavatrees.com"}))
    home = page(
        "https://guavatrees.com/",
        "Custom software development for businesses",
        ["https://guavatrees.com/services/custom-software-development/"],
    )

    class Provider:
        async def _items(self, *args):
            pytest.fail("Saved paid results must be reused")

    class Crawler:
        async def crawl(self, request):
            if request.url == "https://provider.example/":
                return _crawl()
            return _crawl(
                page(
                    request.url,
                    "We develop custom software development services for businesses in Saudi Arabia.",
                )
            )

    discovery = {
        "search_query": "software development company Saudi Arabia",
        "serp_results": [
            {
                "type": "organic",
                "domain": "provider.example",
                "url": "https://provider.example/software-development-saudi-arabia/",
            }
        ],
    }
    provider = Provider()
    result = await qualify_business_competitors(
        provider,
        "https://guavatrees.com/",
        _crawl(home),
        Crawler(),
        location_code=2682,
        discovery=discovery,
    )
    compared = CompetitorIntelligenceEngine().analyze(result)
    assert compared.qualifications[0].classification == "direct_competitor"
    assert all(p.page_type == "service" for p in result.candidates[0].pages)
    assert provider.competitor_collection["serp_reused"]


def test_marketing_for_software_companies_and_roundups_are_not_service_pages():
    from sga.business_competitors import is_service_page, service_url

    assert not service_url(
        "https://agency.example/paid-advertising-for-software-development-companies/"
    )
    assert not service_url(
        "https://agency.example/software-development-marketing-strategy-consulting-services/"
    )
    assert not service_url("https://provider.example/top-software-developers-in-india/")
    marketing = page(
        "https://agency.example/software-development/",
        "We help software companies improve their marketing.",
    )
    marketing = marketing.model_copy(
        update={"page_title": "Marketing for Software Development Companies"}
    )
    assert not is_service_page(marketing)
    assert is_service_page(
        page(
            "https://provider.example/custom-software-development/",
            "We develop software for businesses.",
        )
    )


def test_delivery_evidence_distinguishes_software_product_from_marketing_customer():
    from sga.business_competitors import delivery_evidence, page_record

    marketer = page_record(
        page(
            "https://agency.example/software-development/",
            "We build marketing campaigns for software development companies.",
        ),
        "service",
    )
    provider = page_record(
        page(
            "https://provider.example/software-development/",
            "We build custom software development solutions for businesses.",
        ),
        "service",
    )
    assert delivery_evidence([marketer]) is None
    assert delivery_evidence([provider])["url"] == str(provider.url)


def test_named_provider_identity_is_cited_as_software_delivery():
    from sga.business_competitors import delivery_evidence, page_record

    own = page_record(
        page(
            "https://uae.mplussoft.com/custom-software-development-company",
            "As a custom software development company in UAE, Mplussoft specialises in delivering scalable custom solutions for businesses.",
        ),
        "service",
    )
    assert delivery_evidence([own], "mplussoft")["url"] == str(own.url)
