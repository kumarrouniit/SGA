"""Repeatable synthetic, offline benchmark for M7 deterministic analysis."""

import argparse
import json
import platform
import statistics
import sys
import tracemalloc
from datetime import UTC, datetime
from time import perf_counter

from pydantic import AnyHttpUrl, TypeAdapter

from sga.advanced_content.engine import ContentIntelligenceEngine
from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    SnippetEvidence,
    SnippetFormatObservation,
)
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.competitor_intelligence.schemas import CompetitorAuditRequest
from sga.crawler.schemas import CrawlResponse, HeadingEvidence, PageEvidence
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.schemas import (
    EntityTaxonomyEntry,
    KeywordAuditRequest,
    KeywordEvidence,
    TargetTopic,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
URL_TYPE = TypeAdapter(AnyHttpUrl)


def _fixture(
    guava_pages: int,
    competitors: int,
    competitor_pages: int,
    topics: int,
) -> CompetitorAuditRequest:
    page_count = guava_pages
    pages: list[PageEvidence] = []
    for index in range(page_count):
        url = f"https://guavatrees.com/benchmark/page-{index}"
        text = (
            "Synthetic Guava Trees service information describes a documented "
            "process for local homeowners. " * 30
        )
        pages.append(
            PageEvidence(
                final_url=URL_TYPE.validate_python(url),
                requested_url=URL_TYPE.validate_python(url),
                http_status=200,
                page_title=f"Guava Trees synthetic service {index}",
                headings=["Synthetic service", "Process"],
                heading_elements=[
                    HeadingEvidence(tag="h1", text="Synthetic service"),
                    HeadingEvidence(tag="h2", text="Process"),
                ],
                meta_robots=[],
                internal_links=[],
                outbound_links=[],
                images=[],
                main_text=text,
                word_count=len(text.split()),
                main_content_available=True,
                main_content_source="main",
                fetched_at=NOW,
                content_fingerprint=f"{index:064x}",
            )
        )
    crawl = CrawlResponse(
        requested_url=str(pages[0].final_url),
        pages=pages,
        failures=[],
        site_discovery_urls=[page.final_url for page in pages],
        site_discovery_complete=True,
        crawl_coverage_complete=True,
        request_count=page_count,
        elapsed_ms=0,
        completed_at=NOW,
    )
    services = [f"synthetic topic {index}" for index in range(topics)]
    pages = [
        page.model_copy(
            update={
                "main_text": f"{page.main_text} {' '.join(services)}",
                "word_count": len(f"{page.main_text} {' '.join(services)}".split()),
            }
        )
        for page in pages
    ]
    crawl = crawl.model_copy(
        update={
            "pages": pages,
            "completed_at": NOW,
        }
    )
    keyword = KeywordIntelligenceEngine().analyze(
        crawl,
        KeywordAuditRequest(
            audited_at=NOW,
            crawl_evidence=crawl,
            keyword_evidence=[
                KeywordEvidence(
                    keyword=services[0],
                    evidence_kind="search_query_evidence",
                    source_name="synthetic benchmark fixture",
                    observed_at=NOW,
                    evidence_status="independently_verified",
                )
            ],
            target_topics=[
                TargetTopic(topic=service, business_relevance="high")
                for service in services
            ],
            entity_taxonomy=[
                EntityTaxonomyEntry(label=service, category="concept")
                for service in services
            ],
        ),
    )
    snippet_evidence = [
        SnippetEvidence(
            url=str(pages[0].final_url),
            observed_at=NOW,
            source="synthetic benchmark fixture",
            target_queries=[services[0]],
            formats=[
                SnippetFormatObservation(
                    format="definition",
                    observed_text=f"A definition of {services[0]}",
                    heading=services[0],
                    source="synthetic benchmark fixture",
                )
            ],
        )
    ]
    advanced_content = ContentIntelligenceEngine().analyze(
        crawl,
        AdvancedContentAuditRequest(
            crawl_evidence=crawl,
            keyword_evidence=keyword,
            snippet_evidence=snippet_evidence,
        ),
    )
    candidates = []
    for candidate_index in range(competitors):
        host = f"competitor-{candidate_index}.example"
        evidence_pages = []
        evidence_ids = []
        for page_index in range(competitor_pages):
            evidence_id = f"C{candidate_index}-P{page_index}"
            evidence_ids.append(evidence_id)
            evidence_pages.append(
                {
                    "evidence_id": evidence_id,
                    "url": f"https://{host}/services/page-{page_index}",
                    "observed_at": NOW,
                    "source_name": "synthetic benchmark fixture",
                    "page_type": "service",
                    "title": f"Synthetic service {page_index}",
                    "headings": ["Synthetic service"],
                    "main_text": (
                        " ".join(services)
                        + " service information for homeowners in San Diego. "
                    )
                    * 10,
                    "semantic_entities": [
                        {
                            "entity_id": entity.entity_id,
                            "observed_text": entity.label,
                            "source_reference": evidence_id,
                        }
                        for entity in keyword.semantic_entities
                    ],
                    "snippet_evidence": [
                        {
                            "target_query": services[0],
                            "format": "definition",
                            "heading": services[0],
                            "source_reference": evidence_id,
                        }
                    ],
                    "extraction_complete": True,
                }
            )
        candidates.append(
            {
                "candidate_id": f"competitor-{candidate_index}",
                "name": f"Synthetic Competitor {candidate_index}",
                "homepage_url": f"https://{host}/",
                "profile": {
                    "services": services,
                    "audiences": ["homeowners"],
                    "markets": ["San Diego"],
                    "business_type": "service_provider",
                    "evidence_ids": evidence_ids,
                },
                "pages": evidence_pages,
            }
        )
    return CompetitorAuditRequest.model_validate(
        {
            "audited_at": NOW,
            "guava_crawl_evidence": crawl,
            "guava_service_page_urls": [page.final_url for page in pages],
            "target_services": services,
            "target_audiences": ["homeowners"],
            "target_markets": ["San Diego"],
            "candidates": candidates,
            "keyword_evidence": keyword,
            "advanced_content_evidence": advanced_content,
        }
    )


def _percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95 + 0.999) - 1))
    return ordered[index]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--sessions", type=int, default=3)
    parser.add_argument("--guava-pages", type=int, default=5)
    parser.add_argument("--competitors", type=int, default=3)
    parser.add_argument("--competitor-pages", type=int, default=2)
    parser.add_argument("--topics", type=int, default=10)
    args = parser.parse_args()
    if not 5 <= args.iterations <= 10_000:
        parser.error("--iterations must be between 5 and 10000")
    if not 1 <= args.sessions <= 10:
        parser.error("--sessions must be between 1 and 10")
    if not 1 <= args.guava_pages <= 10:
        parser.error("--guava-pages must be between 1 and 10")
    if not 1 <= args.competitors <= 10:
        parser.error("--competitors must be between 1 and 10")
    if not 1 <= args.competitor_pages <= 10 or (
        args.competitors * args.competitor_pages > 50
    ):
        parser.error("competitor pages must be 1..10 and at most 50 total")
    if not 1 <= args.topics <= 30:
        parser.error("--topics must be between 1 and 30")

    request = _fixture(
        args.guava_pages,
        args.competitors,
        args.competitor_pages,
        args.topics,
    )
    engine = CompetitorIntelligenceEngine()
    sessions = []
    for _ in range(args.sessions):
        durations_ms: list[float] = []
        tracemalloc.start()
        for _ in range(args.iterations):
            started = perf_counter()
            engine.analyze(request)
            durations_ms.append((perf_counter() - started) * 1000)
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        sessions.append(
            {
                "median_ms": round(statistics.median(durations_ms), 3),
                "p95_ms": round(_percentile_95(durations_ms), 3),
                "peak_traced_python_allocation_bytes": peak_bytes,
            }
        )
    print(
        json.dumps(
            {
                "benchmark": "synthetic_offline_competitor_intelligence",
                "live_site_performance": False,
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "iterations_per_session": args.iterations,
                "sessions": args.sessions,
                "guava_pages": args.guava_pages,
                "competitor_pages": args.competitors * args.competitor_pages,
                "competitors": args.competitors,
                "topic_records": args.topics,
                "results": sessions,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
