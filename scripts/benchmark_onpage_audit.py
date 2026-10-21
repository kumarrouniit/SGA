import json
import platform
import statistics
import time
import tracemalloc
import unicodedata
from datetime import UTC, datetime
from hashlib import sha256

from pydantic import AnyHttpUrl, TypeAdapter

from sga.crawler.schemas import (
    ContentBlockEvidence,
    CrawlResponse,
    HeadingEvidence,
    PageEvidence,
)
from sga.onpage_audit.engine import OnPageContentEngine
from sga.onpage_audit.schemas import OnPageAuditRequest

FIXED_TIME = datetime(2026, 10, 13, tzinfo=UTC)
URL_ADAPTER = TypeAdapter(AnyHttpUrl)
REPEATED_PARAGRAPH = (
    "Guavatrees provides experienced tree care with careful safety planning, "
    "clear communication, and services tailored to the needs of each property."
)


def _content_block(text: str) -> ContentBlockEvidence:
    normalized = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return ContentBlockEvidence(
        fingerprint=sha256(normalized.encode("utf-8")).hexdigest(),
        excerpt=text[:180],
        word_count=len(text.split()),
    )


def sample_evidence() -> CrawlResponse:
    pages = []
    for page_number in range(10):
        page_url = f"https://guavatrees.com/content-{page_number}"
        blocks = [
            _content_block(
                f"{REPEATED_PARAGRAPH} This unique section number "
                f"{page_number} explains service details."
            )
            for _ in range(20)
        ]
        main_text = " ".join(
            f"{REPEATED_PARAGRAPH} This unique section number "
            f"{page_number} explains service details."
            for _ in blocks
        )
        pages.append(
            PageEvidence(
                final_url=URL_ADAPTER.validate_python(page_url),
                requested_url=URL_ADAPTER.validate_python(page_url),
                http_status=200,
                page_title="Tree care services",
                meta_description="Tree care planning and service information.",
                title_declarations=["Tree care services"],
                meta_description_declarations=[
                    "Tree care planning and service information."
                ],
                metadata_declarations_available=True,
                headings=["Tree care", "Tree care", "Service planning"],
                heading_elements=[
                    HeadingEvidence(tag="h1", text="Tree care"),
                    HeadingEvidence(tag="h2", text="Tree care"),
                    HeadingEvidence(tag="h2", text="Service planning"),
                ],
                heading_structure_available=True,
                canonical_url=URL_ADAPTER.validate_python(page_url),
                canonical_declarations=[page_url],
                meta_robots=["index", "follow"],
                internal_links=[],
                outbound_links=[],
                images=[],
                main_text=main_text[:20_000],
                word_count=len(main_text.split()),
                main_content_available=True,
                main_content_source="main",
                content_blocks=blocks[:30],
                content_blocks_available=True,
                link_evidence_available=True,
                fetched_at=FIXED_TIME,
                content_fingerprint=f"{page_number:064x}",
            )
        )
    return CrawlResponse(
        requested_url="https://guavatrees.com/",
        pages=pages,
        failures=[],
        request_count=len(pages),
        elapsed_ms=0,
        completed_at=FIXED_TIME,
    )


def main() -> None:
    evidence = sample_evidence()
    options = OnPageAuditRequest(
        crawl_evidence=evidence,
        target_keywords=["tree care"],
        target_intent="commercial",
        minimum_word_count=100,
    )
    engine = OnPageContentEngine()
    engine.analyze(evidence, options)
    timings: list[float] = []
    for _ in range(25):
        started = time.perf_counter()
        engine.analyze(evidence, options)
        timings.append((time.perf_counter() - started) * 1000)
    tracemalloc.start()
    engine.analyze(evidence, options)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(timings)
    p95_index = max(0, int(0.95 * len(ordered) + 0.999999) - 1)
    print(
        json.dumps(
            {
                "benchmark": "onpage-content-audit",
                "python": platform.python_version(),
                "platform": platform.platform(),
                "processor": platform.processor(),
                "pages": len(evidence.pages),
                "content_blocks": sum(
                    len(page.content_blocks) for page in evidence.pages
                ),
                "processed_words": sum(page.word_count for page in evidence.pages),
                "iterations": len(timings),
                "median_ms": round(statistics.median(timings), 3),
                "p95_ms": round(ordered[p95_index], 3),
                "peak_traced_bytes": peak_bytes,
                "note": "Synthetic offline evidence only; no network, website, or LLM calls.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
