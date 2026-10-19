import hashlib
import json
import os
import platform
import statistics
import sys
import time
import tracemalloc
from argparse import ArgumentParser
from datetime import UTC, datetime

from pydantic import AnyHttpUrl, TypeAdapter

from sga.crawler.schemas import (
    CrawlResponse,
    PageEvidence,
    StructuredMarkupEvidence,
    StructuredMarkupFormat,
)
from sga.structured_data.engine import StructuredDataEngine

URL = "https://guavatrees.com/benchmark/structured-data"
URL_ADAPTER = TypeAdapter(AnyHttpUrl)
CAPTURE_TIME = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


def _block(
    format_name: StructuredMarkupFormat,
    block_index: int,
    markup: str,
) -> StructuredMarkupEvidence:
    digest = hashlib.sha256(
        f"{format_name}\0{block_index}\0{URL}\0{markup}".encode()
    ).hexdigest()[:16]
    return StructuredMarkupEvidence(
        format=format_name,
        block_index=block_index,
        source_page_url=URL_ADAPTER.validate_python(URL),
        source_ref=f"markup-{digest}",
        markup=markup,
    )


def _fixture(name: str) -> CrawlResponse:
    schema_context = "https://schema.org"
    if name == "single_json_ld":
        fragments = [
            _block(
                "json_ld",
                0,
                json.dumps(
                    {
                        "@context": schema_context,
                        "@type": "WebPage",
                        "name": "Benchmark",
                        "url": URL,
                    }
                ),
            )
        ]
    elif name == "multiple_json_ld_blocks":
        fragments = [
            _block(
                "json_ld",
                index,
                json.dumps(
                    {
                        "@context": schema_context,
                        "@type": "Person",
                        "name": f"Person {index}",
                    }
                ),
            )
            for index in range(12)
        ]
    elif name == "nested_graph":
        graph = [
            {
                "@id": f"#{index}",
                "@type": ["Person", "Thing"],
                "name": f"Person {index}",
                "knows": {"@id": f"#{(index + 1) % 50}"},
            }
            for index in range(50)
        ]
        fragments = [
            _block(
                "json_ld",
                0,
                json.dumps({"@context": schema_context, "@graph": graph}),
            )
        ]
    elif name == "mixed_formats":
        fragments = [
            _block(
                "json_ld",
                0,
                json.dumps(
                    {
                        "@context": schema_context,
                        "@type": "Organization",
                        "name": "Benchmark Organization",
                    }
                ),
            ),
            _block(
                "microdata",
                1,
                '<div itemscope itemtype="https://schema.org/Person">'
                '<span itemprop="name">Benchmark Person</span></div>',
            ),
        ]
    elif name == "rdfa":
        fragments = [
            _block(
                "rdfa",
                0,
                '<div vocab="https://schema.org/" typeof="Person">'
                '<span property="name">Benchmark Person</span></div>',
            )
        ]
    elif name == "malformed":
        fragments = [
            _block(
                "json_ld",
                0,
                '{"@context":"https://schema.org","@type":"Person",',
            )
        ]
    elif name == "maximum_markup_boundary":
        fragments = []
        for index in range(5):
            markup = json.dumps(
                {
                    "@context": schema_context,
                    "@type": "Person",
                    "name": f"Boundary {index}",
                    "description": "x" * 19_850,
                },
                separators=(",", ":"),
            )
            fragments.append(_block("json_ld", index, markup))
        if any(len(item.markup.encode()) > 20_000 for item in fragments) or sum(
            len(item.markup.encode()) for item in fragments
        ) > 100_000:
            raise ValueError("Maximum-boundary benchmark fixture exceeds M8.0 limits")
    else:
        raise ValueError(f"Unknown benchmark fixture: {name}")

    page = PageEvidence(
        final_url=URL_ADAPTER.validate_python(URL),
        requested_url=URL_ADAPTER.validate_python(URL),
        http_status=200,
        page_title="Structured Data Benchmark",
        headings=["Structured Data Benchmark"],
        meta_robots=[],
        internal_links=[],
        outbound_links=[],
        images=[],
        main_text="Synthetic offline benchmark evidence.",
        word_count=4,
        main_content_available=True,
        fetched_at=CAPTURE_TIME,
        content_fingerprint=hashlib.sha256(name.encode()).hexdigest(),
        structured_data_markup=fragments,
        structured_data_extraction_available=True,
    )
    return CrawlResponse(
        requested_url=URL,
        pages=[page],
        failures=[],
        request_count=1,
        elapsed_ms=0,
        completed_at=CAPTURE_TIME,
    )


def _percentile_95(samples: list[float]) -> float:
    ordered = sorted(samples)
    index = max(0, (95 * len(ordered) + 99) // 100 - 1)
    return ordered[index]


def main() -> None:
    parser = ArgumentParser(description="Offline deterministic structured-data benchmark")
    parser.add_argument("--iterations", type=int, default=100)
    arguments = parser.parse_args()
    if arguments.iterations < 1 or arguments.iterations > 10_000:
        parser.error("--iterations must be between 1 and 10000")

    fixture_names = [
        "single_json_ld",
        "multiple_json_ld_blocks",
        "nested_graph",
        "mixed_formats",
        "rdfa",
        "malformed",
        "maximum_markup_boundary",
    ]
    engine = StructuredDataEngine()
    report: dict[str, object] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "os": os.name,
        "iterations": arguments.iterations,
        "cases": [],
    }
    cases: list[dict[str, object]] = []
    for name in fixture_names:
        crawl = _fixture(name)
        page = crawl.pages[0]
        input_bytes = sum(
            len(block.markup.encode("utf-8"))
            for block in page.structured_data_markup
        )
        samples: list[float] = []
        tracemalloc.start()
        result = None
        try:
            for _ in range(arguments.iterations):
                start = time.perf_counter()
                result = engine.analyze(crawl)
                samples.append((time.perf_counter() - start) * 1000)
            _, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert result is not None
        cases.append(
            {
                "fixture": name,
                "pages": result.pages_audited,
                "entities": len(result.entities),
                "input_bytes": input_bytes,
                "iterations": arguments.iterations,
                "median_ms": round(statistics.median(samples), 3),
                "p95_ms": round(_percentile_95(samples), 3),
                "peak_traced_allocations_bytes": peak_bytes,
            }
        )
    report["cases"] = cases
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
