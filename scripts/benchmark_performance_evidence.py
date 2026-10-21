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
from sga.performance.schemas import (
    DeviceStrategy,
    EvidenceCompleteness,
    PerformanceAuditRequest,
    PerformanceEvidenceSource,
)

BENCH_URL = "https://guavatrees.com/performance-benchmark"


def _lighthouse_result(
    *, partial: bool = False, padding_bytes: int = 0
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
    return {
        "requestedUrl": BENCH_URL,
        "finalUrl": BENCH_URL,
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
) -> PerformanceEvidenceSource:
    completeness: EvidenceCompleteness = "partial" if partial else "complete"
    return PerformanceEvidenceSource.model_validate(
        {
            "source_type": "lighthouse_json",
            "source_id": f"benchmark-{index}",
            "requested_url": BENCH_URL,
            "audited_url": BENCH_URL,
            "device_strategy": device,
            "captured_at": datetime(2026, 10, 1, tzinfo=UTC),
            "source_version": "benchmark-fixture-v1",
            "completeness": completeness,
            "raw_evidence": _lighthouse_result(
                partial=partial,
                padding_bytes=padding_bytes,
            ),
        }
    )


def _scenarios() -> dict[str, PerformanceAuditRequest]:
    five = [_source(index) for index in range(5)]
    ten = [_source(index) for index in range(10)]
    mixed = [
        _source(0, device="mobile"),
        _source(1, device="desktop"),
    ]
    return {
        "one_report": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            evidence_sources=[_source(0)],
        ),
        "five_reports": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            evidence_sources=five,
        ),
        "ten_reports": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            evidence_sources=ten,
        ),
        "partial_and_missing": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            evidence_sources=[_source(0, partial=True)],
        ),
        "large_bounded_input": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            evidence_sources=[_source(0, padding_bytes=200_000)],
        ),
        "mixed_mobile_desktop": PerformanceAuditRequest(
            requested_url=BENCH_URL,
            device_strategies=["mobile", "desktop"],
            evidence_sources=mixed,
        ),
    }


def _percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[ceil(0.95 * len(ordered)) - 1]


def run_benchmark(iterations: int) -> dict[str, object]:
    engine = PerformanceEvidenceEngine()
    scenarios: dict[str, object] = {}
    provider_calls = 0
    for name, request in _scenarios().items():
        durations_ms: list[float] = []
        peak_bytes = 0
        tracemalloc.start()
        for _ in range(iterations):
            tracemalloc.reset_peak()
            started = time.perf_counter()
            response = engine.analyze(request)
            durations_ms.append((time.perf_counter() - started) * 1000)
            _, peak = tracemalloc.get_traced_memory()
            peak_bytes = max(peak_bytes, peak)
            if response.metadata.source_count != len(request.evidence_sources):
                raise RuntimeError(f"Benchmark scenario {name} lost evidence sources")
        tracemalloc.stop()
        serialized = request.model_dump_json().encode("utf-8")
        scenarios[name] = {
            "fixture_bytes": len(serialized),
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
