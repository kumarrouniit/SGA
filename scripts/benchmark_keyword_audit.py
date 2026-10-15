import hashlib
import platform
import statistics
import time
import tracemalloc
from datetime import UTC, datetime

from pydantic import AnyHttpUrl, TypeAdapter

from sga.crawler.schemas import (
    CrawlResponse,
    HeadingEvidence,
    LinkEvidence,
    PageEvidence,
)
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.schemas import (
    EntityTaxonomyEntry,
    KeywordAuditRequest,
    KeywordEvidence,
    PagePurposeEvidence,
    TargetTopic,
)

PAGES = 10
LINKS_PER_PAGE = 200
KEYWORD_RECORDS = 250
ITERATIONS = 25
URL_ADAPTER = TypeAdapter(AnyHttpUrl)
AUDITED_AT = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
FETCHED_AT = datetime(2026, 10, 14, 11, 0, tzinfo=UTC)


def make_crawl() -> CrawlResponse:
    pages: list[PageEvidence] = []
    for index in range(PAGES):
        url = f"https://guavatrees.com/services/topic-{index}"
        text = (
            "Tree care service information for pruning and seasonal maintenance. "
            "Our tree care guide explains pruning methods and safe maintenance. "
        ) * 12
        links = [
            LinkEvidence(
                url=URL_ADAPTER.validate_python(
                    f"https://guavatrees.com/services/topic-{(index + offset + 1) % PAGES}"
                ),
                anchor_text=f"tree care services {offset % 10}",
                destination="internal",
                rel=[],
                raw_destination=f"/services/topic-{(index + offset + 1) % PAGES}",
            )
            for offset in range(LINKS_PER_PAGE)
        ]
        pages.append(
            PageEvidence(
                final_url=URL_ADAPTER.validate_python(url),
                requested_url=URL_ADAPTER.validate_python(url),
                http_status=200,
                page_title=f"Tree care services topic {index}",
                headings=[f"Tree care topic {index}", "Seasonal pruning"],
                heading_elements=[
                    HeadingEvidence(tag="h1", text=f"Tree care topic {index}"),
                    HeadingEvidence(tag="h2", text="Seasonal pruning"),
                ],
                heading_structure_available=True,
                internal_links=links,
                meta_robots=[],
                outbound_links=[],
                images=[],
                main_text=text,
                word_count=len(text.split()),
                main_content_available=True,
                link_evidence_available=True,
                link_evidence_complete=True,
                fetched_at=FETCHED_AT,
                content_fingerprint=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
    return CrawlResponse(
        requested_url="https://guavatrees.com/",
        pages=pages,
        failures=[],
        request_count=PAGES,
        elapsed_ms=10,
        completed_at=FETCHED_AT,
    )


def make_request(crawl: CrawlResponse) -> KeywordAuditRequest:
    terms = [
        KeywordEvidence(
            keyword=f"tree care topic {index}",
            evidence_kind="analyst_supplied",
            source_name="synthetic-benchmark",
            observed_at=FETCHED_AT,
        )
        for index in range(KEYWORD_RECORDS)
    ]
    return KeywordAuditRequest(
        audited_at=AUDITED_AT,
        crawl_evidence=crawl,
        keyword_evidence=terms,
        target_topics=[
            TargetTopic(
                topic="tree care",
                related_topics=["seasonal pruning", "tree maintenance"],
                intended_intent="informational",
                business_relevance="medium",
                rationale="synthetic benchmark only",
            )
        ],
        page_purposes=[
            PagePurposeEvidence(
                url=page.final_url,
                purpose="Tree care informational service topic",
                intended_intent="informational",
                evidence_summary="Synthetic benchmark page purpose",
            )
            for page in crawl.pages
        ],
        entity_taxonomy=[
            EntityTaxonomyEntry(label="tree care", category="service"),
            EntityTaxonomyEntry(label="pruning", category="concept"),
        ],
    )


def percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, int(0.95 * len(ordered) + 0.999999) - 1)]


def main() -> None:
    crawl = make_crawl()
    request = make_request(crawl)
    engine = KeywordIntelligenceEngine()
    durations: list[float] = []
    peak_bytes = 0
    for _ in range(ITERATIONS):
        tracemalloc.start()
        started = time.perf_counter()
        engine.analyze(crawl, request)
        durations.append((time.perf_counter() - started) * 1000)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_bytes = max(peak_bytes, peak)
    print(f"Python: {platform.python_version()}")
    print(f"Platform: {platform.platform()}")
    print(f"Processor: {platform.processor() or 'not reported'}")
    print(
        f"Dataset: {PAGES} pages, {PAGES * LINKS_PER_PAGE} internal links, "
        f"{KEYWORD_RECORDS} imported terms, 2 taxonomy entries"
    )
    print(f"Iterations: {ITERATIONS}")
    print(f"Median: {statistics.median(durations):.2f} ms")
    print(f"P95: {percentile_95(durations):.2f} ms")
    print(f"Peak traced allocations: {peak_bytes:,} bytes")
    print(
        "Limitations: synthetic in-memory evidence; traced Python allocations only; "
        "single-machine uncontrolled run; no before/after or live-site claim."
    )


if __name__ == "__main__":
    main()
