import hashlib
import math
import platform
import statistics
import sys
import time
import tracemalloc
from datetime import UTC, datetime

from pydantic import AnyHttpUrl, TypeAdapter

from sga.crawler.schemas import CrawlResponse, LinkEvidence, PageEvidence
from sga.link_audit.engine import LinkIntelligenceEngine
from sga.link_audit.schemas import LinkAuditRequest

ITERATIONS = 25
PAGE_COUNT = 10
LINKS_PER_PAGE = 200
BASE_URL = "https://guavatrees.com"
TIMESTAMP = datetime(2026, 1, 1, tzinfo=UTC)
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def benchmark_crawl() -> CrawlResponse:
    pages = []
    for source_index in range(PAGE_COUNT):
        links = [
            LinkEvidence(
                url=HTTP_URL_ADAPTER.validate_python(
                    f"{BASE_URL}/page-{(source_index + link_index + 1) % PAGE_COUNT}"
                ),
                anchor_text=f"Tree care page {(source_index + link_index + 1) % PAGE_COUNT}",
                destination="internal",
                rel=[],
                raw_destination=f"/page-{(source_index + link_index + 1) % PAGE_COUNT}",
            )
            for link_index in range(LINKS_PER_PAGE)
        ]
        pages.append(
            PageEvidence(
                final_url=HTTP_URL_ADAPTER.validate_python(
                    f"{BASE_URL}/page-{source_index}"
                ),
                http_status=200,
                page_title=f"Tree care page {source_index}",
                headings=[f"Tree care heading {source_index}"],
                meta_robots=[],
                heading_structure_available=True,
                internal_links=links,
                outbound_links=[],
                images=[],
                main_text=f"Tree care services for page {source_index}.",
                main_content_available=True,
                word_count=7,
                link_evidence_available=True,
                link_evidence_complete=True,
                fetched_at=TIMESTAMP,
                content_fingerprint=hashlib.sha256(
                    f"page-{source_index}".encode()
                ).hexdigest(),
            )
        )
    return CrawlResponse(
        requested_url=f"{BASE_URL}/page-0",
        pages=pages,
        failures=[],
        request_count=PAGE_COUNT,
        elapsed_ms=0,
        completed_at=TIMESTAMP,
    )


def main() -> None:
    crawl = benchmark_crawl()
    options = LinkAuditRequest(crawl_evidence=crawl)
    engine = LinkIntelligenceEngine()
    durations: list[float] = []
    peak_bytes = 0
    tracemalloc.start()
    for _ in range(ITERATIONS):
        tracemalloc.reset_peak()
        start = time.perf_counter()
        engine.analyze(crawl, options)
        durations.append(time.perf_counter() - start)
        _, peak = tracemalloc.get_traced_memory()
        peak_bytes = max(peak_bytes, peak)
    tracemalloc.stop()
    ordered = sorted(durations)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    print(f"Python: {sys.version.split()[0]}")
    print(f"Platform: {platform.platform()}")
    print(f"Processor: {platform.processor() or 'not reported'}")
    print(f"Input: {PAGE_COUNT} pages, {PAGE_COUNT * LINKS_PER_PAGE} internal links")
    print(f"Iterations: {ITERATIONS}")
    print(f"Median: {statistics.median(durations) * 1000:.2f} ms")
    print(f"P95: {p95 * 1000:.2f} ms")
    print(f"Peak traced allocations: {peak_bytes:,} bytes")
    print(
        "Limitations: synthetic in-memory evidence; traced Python allocations only; "
        "single-machine uncontrolled run; no before/after comparison."
    )


if __name__ == "__main__":
    main()
