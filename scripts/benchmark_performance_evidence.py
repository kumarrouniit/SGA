import argparse
import json
import platform
import statistics
import sys
import time
import tracemalloc
from datetime import UTC, datetime
from math import ceil

from sga.performance.engine import PerformanceEvidenceEngine
from sga.performance.reports import render_report
from sga.performance.schemas import (
    DeviceStrategy,
    EvidenceCompleteness,
    PerformanceAuditRequest,
    PerformanceEvidenceSource,
)

BENCH_URL = "https://guavatrees.com/performance-benchmark"


def _lighthouse_result(
    *,
    url: str = BENCH_URL,
    partial: bool = False,
    padding_bytes: int = 0,
    extra_audits: dict[str, object] | None = None,
) -> dict[str, object]:
    audits: dict[str, object] = {
        "largest-contentful-paint": {"numericValue": 2400},
        "cumulative-layout-shift": {"numericValue": 0.08},
        "server-response-time": {"numericValue": 320},
        "first-contentful-paint": {"numericValue": 1600},
        "total-blocking-time": {"numericValue": 90},
        "speed-index": {"numericValue": 2100},
    }
    if not partial:
        audits["interaction-to-next-paint"] = {"numericValue": 170}
    if extra_audits:
        audits.update(extra_audits)
    return {
        "requestedUrl": url,
        "finalUrl": url,
        "categories": {"performance": {"score": 0.9}},
        "audits": audits,
        "padding": "x" * padding_bytes,
    }


def _source(
    index: int,
    *,
    partial: bool = False,
    device: DeviceStrategy = "mobile",
    padding_bytes: int = 0,
    url: str = BENCH_URL,
    source_type: str = "lighthouse_json",
    raw_evidence: dict[str, object] | None = None,
    rendered_page_evidence: dict[str, object] | None = None,
) -> PerformanceEvidenceSource:
    completeness: EvidenceCompleteness = "partial" if partial else "complete"
    return PerformanceEvidenceSource.model_validate(
        {
            "source_type": source_type,
            "source_id": f"benchmark-{index}",
            "requested_url": url,
            "audited_url": url,
            "device_strategy": device,
            "captured_at": datetime(2026, 10, 1, tzinfo=UTC),
            "source_version": "benchmark-fixture-v1",
            "completeness": completeness,
            "raw_evidence": raw_evidence
            if raw_evidence is not None
            else _lighthouse_result(
                url=url,
                partial=partial,
                padding_bytes=padding_bytes,
            ),
            **(
                {"rendered_page_evidence": rendered_page_evidence}
                if rendered_page_evidence is not None
                else {}
            ),
        }
    )


def _fold_evidence(
    *,
    capture_id: str,
    viewport_width_px: int,
    viewport_height_px: int,
) -> dict[str, object]:
    return {
        "capture_id": capture_id,
        "method": "browser_trace",
        "viewport_width_px": viewport_width_px,
        "viewport_height_px": viewport_height_px,
        "device_pixel_ratio": 1,
        "fold_boundary_y_px": viewport_height_px,
        "above_fold_paint_at_ms": 500,
        "hero_visible": True,
        "primary_content_visible": True,
        "lcp_resource_id": "hero-image",
        "resources": [
            {
                "resource_id": "hero-image",
                "resource_type": "image",
                "element_role": "hero",
                "rendered_position": "above_fold",
                "top_px": 100,
                "bottom_px": 400,
                "critical": True,
                "loading_behavior": "eager",
                "fetch_priority": "high",
                "width_px": 1200,
                "height_px": 800,
                "image_format": "webp",
                "discovered_at_ms": 10,
                "request_start_ms": 20,
                "loaded_at_ms": 200,
            },
            {
                "resource_id": "below-image",
                "resource_type": "image",
                "rendered_position": "below_fold",
                "top_px": viewport_height_px + 100,
                "bottom_px": viewport_height_px + 300,
                "critical": False,
                "loading_behavior": "lazy",
                "width_px": 640,
                "height_px": 480,
                "image_format": "avif",
                "discovered_at_ms": 40,
                "request_start_ms": 600,
                "loaded_at_ms": 800,
            },
        ],
        "resource_inventory_complete": True,
        "total_resource_count": 2,
        "layout_shifts": [],
        "layout_shift_trace_complete": True,
    }


def _pagespeed_result(
    *,
    url: str,
    lcp: int = 2400,
    inp: int | None = 170,
    cls: float = 0.08,
    diagnostic: bool = False,
) -> dict[str, object]:
    audits = _lighthouse_result(
        url=url,
        extra_audits=(
            {
                "render-blocking-resources": {
                    "score": 0,
                    "details": {"items": [{"url": url + "/styles.css"}]},
                }
            }
            if diagnostic
            else None
        ),
    )
    field_metrics: dict[str, object] = {
        "largest_contentful_paint": {"percentile": lcp},
        "cumulative_layout_shift": {"percentile": cls},
    }
    if inp is not None:
        field_metrics["interaction_to_next_paint"] = {"percentile": inp}
    return {
        "id": url,
        "lighthouseResult": audits,
        "loadingExperience": {"id": url, "metrics": field_metrics},
        "originLoadingExperience": {
            "id": "https://guavatrees.com/",
            "metrics": {},
        },
    }


def _pagespeed_request(
    index: int,
    *,
    url: str = BENCH_URL,
    device: DeviceStrategy = "mobile",
    lcp: int = 2400,
    inp: int | None = 170,
    cls: float = 0.08,
    diagnostic: bool = False,
) -> PerformanceAuditRequest:
    return PerformanceAuditRequest(
        requested_url=url,
        device_strategies=[device],
        evidence_sources=[
            _source(
                index,
                device=device,
                url=url,
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(
                    url=url,
                    lcp=lcp,
                    inp=inp,
                    cls=cls,
                    diagnostic=diagnostic,
                ),
            )
        ],
    )


def _scenarios() -> dict[str, tuple[list[PerformanceAuditRequest], bool]]:
    five = [_source(index) for index in range(5)]
    ten = [_source(index) for index in range(10)]
    mixed = [
        _source(0, device="mobile"),
        _source(1, device="desktop"),
    ]
    contradictory = PerformanceAuditRequest(
        requested_url=BENCH_URL,
        evidence_sources=[
            _source(
                0,
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(url=BENCH_URL, lcp=2100),
            ),
            _source(
                1,
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(url=BENCH_URL, lcp=3800),
            ),
        ],
    )
    missing = _pagespeed_request(2, inp=None)
    aggregate = [
        _pagespeed_request(3, device="mobile", lcp=2500, inp=200, cls=0.1),
        _pagespeed_request(
            4,
            device="desktop",
            lcp=3100,
            inp=280,
            cls=0.12,
        ),
    ]
    fold_request = PerformanceAuditRequest(
        requested_url=BENCH_URL,
        evidence_sources=[
            _source(
                7,
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(url=BENCH_URL),
                rendered_page_evidence=_fold_evidence(
                    capture_id="fold-mobile",
                    viewport_width_px=390,
                    viewport_height_px=844,
                ),
            )
        ],
    )
    fold_mobile_desktop = PerformanceAuditRequest(
        requested_url=BENCH_URL,
        device_strategies=["mobile", "desktop"],
        evidence_sources=[
            _source(
                8,
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(url=BENCH_URL),
                rendered_page_evidence=_fold_evidence(
                    capture_id="fold-mobile",
                    viewport_width_px=390,
                    viewport_height_px=844,
                ),
            ),
            _source(
                9,
                device="desktop",
                source_type="pagespeed_insights_json",
                raw_evidence=_pagespeed_result(url=BENCH_URL),
                rendered_page_evidence=_fold_evidence(
                    capture_id="fold-desktop",
                    viewport_width_px=1440,
                    viewport_height_px=900,
                ),
            ),
        ],
    )
    return {
        "one_report": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=[_source(0)],
                )
            ],
            False,
        ),
        "five_reports": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=five,
                )
            ],
            False,
        ),
        "ten_reports": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=ten,
                )
            ],
            False,
        ),
        "partial_and_missing": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=[_source(0, partial=True)],
                )
            ],
            False,
        ),
        "large_bounded_input": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=[_source(0, padding_bytes=200_000)],
                )
            ],
            False,
        ),
        "mixed_mobile_desktop": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    device_strategies=["mobile", "desktop"],
                    evidence_sources=mixed,
                )
            ],
            False,
        ),
        "one_page_complete_cwv": ([_pagespeed_request(5)], False),
        "five_pages": (
            [
                _pagespeed_request(
                    index,
                    url=f"{BENCH_URL}/page-{index}",
                    lcp=2300 + index * 100,
                    inp=160 + index * 10,
                    cls=0.05 + index * 0.01,
                )
                for index in range(5)
            ],
            False,
        ),
        "ten_pages": (
            [
                _pagespeed_request(
                    index,
                    url=f"{BENCH_URL}/page-{index}",
                    lcp=2200 + index * 100,
                    inp=150 + index * 10,
                    cls=0.04 + index * 0.01,
                )
                for index in range(10)
            ],
            False,
        ),
        "schema_max_source_batch": (
            [
                PerformanceAuditRequest(
                    requested_url=BENCH_URL,
                    evidence_sources=[_source(index) for index in range(20)],
                )
            ],
            False,
        ),
        "field_plus_lab_diagnostics": (
            [_pagespeed_request(6, lcp=4500, diagnostic=True)],
            False,
        ),
        "missing_and_contradictory": ([missing, contradictory], False),
        "fold_rendered_evidence": ([fold_request], True),
        "fold_mobile_desktop": ([fold_mobile_desktop], True),
        "aggregate_and_reports": (aggregate, True),
    }


def _percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[ceil(0.95 * len(ordered)) - 1]


def run_benchmark(iterations: int) -> dict[str, object]:
    engine = PerformanceEvidenceEngine()
    scenarios: dict[str, object] = {}
    provider_calls = 0
    for name, (requests, render_reports) in _scenarios().items():
        durations_ms: list[float] = []
        peak_bytes = 0
        tracemalloc.start()
        for _ in range(iterations):
            tracemalloc.reset_peak()
            started = time.perf_counter()
            responses = [engine.analyze(request) for request in requests]
            if render_reports:
                for response in responses:
                    render_report(response)
            durations_ms.append((time.perf_counter() - started) * 1000)
            _, peak = tracemalloc.get_traced_memory()
            peak_bytes = max(peak_bytes, peak)
            if any(
                response.metadata.source_count != len(request.evidence_sources)
                for request, response in zip(requests, responses, strict=True)
            ):
                raise RuntimeError(f"Benchmark scenario {name} lost evidence sources")
        tracemalloc.stop()
        fixture_bytes = sum(
            len(request.model_dump_json().encode("utf-8")) for request in requests
        )
        scenarios[name] = {
            "fixture_bytes": fixture_bytes,
            "requests_per_iteration": len(requests),
            "reports_rendered_per_iteration": len(requests) if render_reports else 0,
            "iterations": iterations,
            "median_runtime_ms": statistics.median(durations_ms),
            "p95_runtime_ms": _percentile_95(durations_ms),
            "peak_traced_python_allocations_bytes": peak_bytes,
        }
    return {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "provider_calls": provider_calls,
        "scenarios": scenarios,
        "interpretation": (
            "Synthetic offline normalization time only; not live Lighthouse, "
            "PageSpeed, CrUX, or website request latency."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark offline performance evidence normalization."
    )
    parser.add_argument("--iterations", type=int, default=20)
    args = parser.parse_args()
    if args.iterations < 1 or args.iterations > 100:
        parser.error("--iterations must be between 1 and 100")
    result = run_benchmark(args.iterations)
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
