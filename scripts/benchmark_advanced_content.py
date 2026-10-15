"""Repeatable synthetic, offline benchmark for the M6 deterministic engine."""

import argparse
import json
import statistics
import tracemalloc
from datetime import UTC, datetime
from time import perf_counter

from pydantic import AnyHttpUrl, TypeAdapter

from sga.advanced_content.engine import ContentIntelligenceEngine
from sga.advanced_content.schemas import AdvancedContentAuditRequest
from sga.crawler.schemas import CrawlResponse, HeadingEvidence, PageEvidence


def _fixture(page_count: int) -> tuple[CrawlResponse, AdvancedContentAuditRequest]:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    url_type = TypeAdapter(AnyHttpUrl)
    pages = []
    for index in range(page_count):
        url = f"https://synthetic.invalid/page-{index}"
        text = (
            "This synthetic evidence describes an example service and its "
            "documented process. " * 150
        )
        pages.append(
            PageEvidence(
                final_url=url_type.validate_python(url),
                requested_url=url_type.validate_python(url),
                http_status=200,
                page_title=f"Synthetic page {index}",
                meta_description="Synthetic benchmark evidence.",
                title_declarations=[f"Synthetic page {index}"],
                meta_description_declarations=[],
                metadata_declarations_available=True,
                headings=["Synthetic service", "Process"],
                heading_elements=[
                    HeadingEvidence(tag="h1", text="Synthetic service"),
                    HeadingEvidence(tag="h2", text="Process"),
                ],
                heading_structure_available=True,
                canonical_url=url_type.validate_python(url),
                canonical_declarations=[url],
                meta_robots=[],
                internal_links=[],
                outbound_links=[],
                images=[],
                main_text=text,
                word_count=len(text.split()),
                main_content_available=True,
                main_content_source="main",
                content_blocks=[],
                content_blocks_available=True,
                link_evidence_available=True,
                link_evidence_complete=True,
                fetched_at=now,
                content_fingerprint=f"{index:064x}",
            )
        )
    crawl = CrawlResponse(
        requested_url=str(pages[0].final_url),
        pages=pages,
        failures=[],
        request_count=page_count,
        elapsed_ms=0,
        completed_at=now,
    )
    return crawl, AdvancedContentAuditRequest(crawl_evidence=crawl)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--pages", type=int, default=5)
    args = parser.parse_args()
    if args.iterations < 5 or args.iterations > 10_000:
        parser.error("--iterations must be between 5 and 10000")
    if args.pages < 1 or args.pages > 10:
        parser.error("--pages must be between 1 and 10")

    crawl, request = _fixture(args.pages)
    engine = ContentIntelligenceEngine()
    durations_ms: list[float] = []
    tracemalloc.start()
    for _ in range(args.iterations):
        started = perf_counter()
        engine.analyze(crawl, request)
        durations_ms.append((perf_counter() - started) * 1000)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(durations_ms)
    p95_index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95 + 0.999) - 1))
    print(
        json.dumps(
            {
                "benchmark": "synthetic_offline_advanced_content",
                "live_site_performance": False,
                "iterations": args.iterations,
                "pages": args.pages,
                "median_ms": round(statistics.median(durations_ms), 3),
                "p95_ms": round(ordered[p95_index], 3),
                "peak_traced_python_allocation_bytes": peak_bytes,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
