from datetime import UTC, datetime

from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.site_comparisons import compare_site


def page(index, **options):
    data = {
        "final_url": f"https://playtambola.live/{index}",
        "http_status": 200,
        "page_title": f"Page {index}",
        "headings": [],
        "meta_robots": [],
        "internal_links": [],
        "outbound_links": [],
        "images": [],
        "main_text": f"Unique page {index}",
        "word_count": 3,
        "fetched_at": datetime.now(UTC),
        "content_fingerprint": "a" * 64,
    }
    return PageEvidence(**(data | options))


def test_comparisons_cross_previous_batch_boundary_and_keyword_selection():
    pages = [page(i) for i in range(13)]
    shared = {
        "page_title": "Orchard planning",
        "meta_description": "Planning an orchard",
        "main_text": "Orchard planning for growers",
        "main_content_available": True,
        "content_blocks_available": True,
        "content_blocks": [
            {"fingerprint": "b" * 64, "excerpt": "Orchard planning", "word_count": 2}
        ],
    }
    pages[0] = page(
        0,
        **shared,
        link_evidence_available=True,
        internal_links=[
            {
                "url": "https://playtambola.live/12",
                "destination": "internal",
                "anchor_text": "Orchard guide",
                "rel": [],
            }
        ],
    )
    pages[12] = page(12, **shared)
    crawl = CrawlResponse(
        requested_url="https://playtambola.live/",
        pages=pages,
        failures=[],
        request_count=13,
        elapsed_ms=1,
    )
    modules = {
        name: {"batches": []} for name in ["technical", "links", "keywords", "content"]
    }
    modules["keywords"]["batches"] = [
        {
            "keywords": [
                {
                    "keyword": "Orchard planning",
                    "normalized_keyword": "orchard planning",
                    "page_urls": ["https://playtambola.live/0"],
                }
            ]
        }
    ]
    result = compare_site(crawl, modules)
    assert result["pages_compared"] == 13
    for rule in [
        "SITE_TITLES",
        "SITE_DESCRIPTIONS",
        "SITE_CONTENT",
        "SITE_PASSAGES",
        "SITE_KEYWORD_OVERLAP",
    ]:
        finding = next(f for f in result["findings"] if f["rule_id"] == rule)
        assert set(finding["affected_urls"]) == {
            "https://playtambola.live/0",
            "https://playtambola.live/12",
        }
    target = next(row for row in result["graph"] if row["url"].endswith("/12"))
    assert target["incoming_sources"] == ["https://playtambola.live/0"]
    assert not any(
        f["rule_id"] == "SITE_ORPHAN_CANDIDATE" and f["affected_url"].endswith("/12")
        for f in result["findings"]
    )


def test_unavailable_extraction_does_not_create_verified_graph_edges():
    source = page(
        0,
        internal_links=[
            {
                "url": "https://playtambola.live/1",
                "destination": "internal",
                "anchor_text": "A guide",
                "rel": [],
            }
        ],
    )
    crawl = CrawlResponse(
        requested_url="https://playtambola.live/",
        pages=[source, page(1)],
        failures=[],
        request_count=2,
        elapsed_ms=1,
    )
    result = compare_site(crawl, {"links": {}})
    assert result["internal_links_examined"] == 0
    assert all(not row["incoming_sources"] for row in result["graph"])


def test_structured_data_engine_accepts_every_batch_scope():
    import asyncio

    from sga.audit_workflow import AuditWorkflowRequest, AuditWorkflowResponse
    from sga.crawler.schemas import CrawlRequest
    from sga.site_audit import audit_site
    from sga.structured_data.engine import StructuredDataEngine

    evidence = CrawlResponse(
        requested_url="https://playtambola.live/",
        pages=[page(i) for i in range(13)],
        failures=[],
        request_count=13,
        elapsed_ms=1,
        stop_reason="discovery_exhausted",
        discovered_count=13,
    )
    scopes = []

    async def crawl(*args):
        return evidence

    async def analyze(payload, request):
        batch = payload.crawl_evidence
        scopes.append(batch.requested_url)
        result = StructuredDataEngine().analyze(batch)
        return AuditWorkflowResponse(
            status="completed",
            pages_collected=len(batch.pages),
            crawl_failures=0,
            structured=result,
        )

    result = asyncio.run(
        audit_site(
            AuditWorkflowRequest(
                crawl_request=CrawlRequest(
                    url="https://playtambola.live/",
                    full_site=True,
                    max_pages=500,
                    max_depth=50,
                ),
                modules=["structured"],
            ),
            None,
            crawl,
            analyze,
        )
    )
    assert scopes == ["https://playtambola.live/0", "https://playtambola.live/10"]
    assert result.status == "completed" and not result.failures
    assert len(result.structured["batches"]) == 2


def test_redirect_aliases_and_non_success_responses_are_accounted_for():
    source = page(
        0,
        link_evidence_available=True,
        internal_links=[
            {
                "url": "https://playtambola.live/old-a",
                "destination": "internal",
                "anchor_text": "A guide",
                "rel": [],
            },
            {
                "url": "https://playtambola.live/old-b",
                "destination": "internal",
                "anchor_text": "A guide",
                "rel": [],
            },
        ],
    )
    first = page(1, requested_url="https://playtambola.live/old-a")
    second = page(1, requested_url="https://playtambola.live/old-b")
    missing = page(2, http_status=404)
    evidence = CrawlResponse(
        requested_url="https://playtambola.live/0",
        pages=[source, first, second, missing],
        failures=[],
        request_count=4,
        elapsed_ms=1,
    )
    result = compare_site(evidence, {"links": {}})
    assert result["input_page_responses"] == 4
    assert result["pages_compared"] == 2
    assert result["non_successful_responses"] == 1
    assert result["duplicate_successful_responses"] == 1
    target = next(row for row in result["graph"] if row["url"].endswith("/1"))
    assert target["incoming_sources"] == ["https://playtambola.live/0"]
    assert not result["uncollected_destinations"]
    assert not any(f["rule_id"] == "SITE_ORPHAN_CANDIDATE" for f in result["findings"])
