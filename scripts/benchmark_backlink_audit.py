import platform
import statistics
import time
import tracemalloc
from datetime import UTC, datetime

from pydantic import AnyHttpUrl, TypeAdapter

from sga.backlink_audit.engine import BacklinkIntelligenceEngine
from sga.backlink_audit.schemas import BacklinkAuditRequest, BacklinkEvidence

PAGES = 2_000
ITERATIONS = 25
AUDITED_AT = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
OBSERVED_AT = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
IMPORTED_AT = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def make_request() -> BacklinkAuditRequest:
    records = [
        BacklinkEvidence(
            source_page_url=HTTP_URL_ADAPTER.validate_python(
                f"https://news.publisher-{index % 100}.com/article/{index}"
            ),
            destination_url=HTTP_URL_ADAPTER.validate_python(
                f"https://guavatrees.com/services/{index % 10}"
            ),
            anchor_text=("Guava Trees" if index % 3 == 0 else "tree care resources"),
            rel_attributes=(["nofollow"] if index % 5 == 0 else []),
            observation_timestamp=OBSERVED_AT,
            provider_name="synthetic-benchmark",
            data_origin="provider_export",
            import_timestamp=IMPORTED_AT,
        )
        for index in range(PAGES)
    ]
    return BacklinkAuditRequest(audited_at=AUDITED_AT, observations=records)


def percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, int(0.95 * len(ordered) + 0.999999) - 1)]


def main() -> None:
    engine = BacklinkIntelligenceEngine()
    request = make_request()
    durations: list[float] = []
    peak_bytes = 0
    for _ in range(ITERATIONS):
        tracemalloc.start()
        started = time.perf_counter()
        engine.analyze(request)
        durations.append((time.perf_counter() - started) * 1000)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_bytes = max(peak_bytes, peak)
    print(f"Python: {platform.python_version()}")
    print(f"Platform: {platform.platform()}")
    print(f"Processor: {platform.processor() or 'not reported'}")
    print(
        f"Dataset: {PAGES} backlink records, 10 destinations, 100 registrable domains"
    )
    print(f"Iterations: {ITERATIONS}")
    print(f"Median: {statistics.median(durations):.2f} ms")
    print(f"P95: {percentile_95(durations):.2f} ms")
    print(f"Peak traced allocations: {peak_bytes:,} bytes")
    print(
        "Limitations: synthetic in-memory provider evidence; traced Python allocations only; "
        "single-machine uncontrolled run; no before/after or live-site claim."
    )


if __name__ == "__main__":
    main()
