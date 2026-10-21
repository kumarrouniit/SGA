import json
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
from sga.technical_audit.engine import TechnicalAuditEngine

FIXED_TIME = datetime(2026, 10, 13, tzinfo=UTC)
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def sample_evidence() -> CrawlResponse:
    pages = []
    for page_number in range(10):
        page_url = f"https://guavatrees.com/page-{page_number}"
        links = [
            LinkEvidence(
                url=HTTP_URL_ADAPTER.validate_python(
                    f"https://guavatrees.com/target-{page_number}-{link_number}"
                ),
                anchor_text="Tree services",
                destination="internal",
                rel=[],
            )
            for link_number in range(200)
        ]
        pages.append(
            PageEvidence(
                final_url=HTTP_URL_ADAPTER.validate_python(page_url),
                requested_url=HTTP_URL_ADAPTER.validate_python(page_url),
                http_status=200,
                page_title="Local tree care services",
                meta_description=(
                    "A concise summary of local tree care and maintenance services."
                ),
                title_declarations=["Local tree care services"],
                meta_description_declarations=[
                    "A concise summary of local tree care and maintenance services."
                ],
                metadata_declarations_available=True,
                headings=["Tree services"],
                heading_elements=[HeadingEvidence(tag="h1", text="Tree services")],
                heading_structure_available=True,
                canonical_url=HTTP_URL_ADAPTER.validate_python(page_url),
                canonical_declarations=[page_url],
                meta_robots=["index", "follow"],
                internal_links=links,
                outbound_links=[],
                images=[],
                main_text="Deterministic benchmark page evidence.",
                word_count=4,
                fetched_at=FIXED_TIME,
                content_fingerprint=f"{page_number:064x}",
            )
        )
    return CrawlResponse(
        requested_url="https://guavatrees.com/",
        pages=pages,
        failures=[],
        request_count=10,
        elapsed_ms=100,
        completed_at=FIXED_TIME,
    )


def main() -> None:
    evidence = sample_evidence()
    engine = TechnicalAuditEngine()
    engine.analyze(evidence)
    timings: list[float] = []
    for _ in range(25):
        started = time.perf_counter()
        engine.analyze(evidence)
        timings.append((time.perf_counter() - started) * 1000)
    tracemalloc.start()
    engine.analyze(evidence)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(timings)
    p95_index = max(0, int(0.95 * len(ordered) + 0.999999) - 1)
    print(
        json.dumps(
            {
                "benchmark": "technical-seo-audit",
                "python": platform.python_version(),
                "platform": platform.platform(),
                "processor": platform.processor(),
                "pages": len(evidence.pages),
                "internal_links": sum(
                    len(page.internal_links) for page in evidence.pages
                ),
                "iterations": len(timings),
                "median_ms": round(statistics.median(timings), 3),
                "p95_ms": round(ordered[p95_index], 3),
                "peak_traced_bytes": peak_bytes,
                "note": "Offline synthetic evidence only; no network, website, or Claude calls.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
