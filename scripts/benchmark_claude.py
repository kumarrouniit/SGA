import json
import math
import os
import platform
import statistics
import sys
import time
import tracemalloc

from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from sga.api import create_app
from sga.config import Settings
from sga.llm.budget import AuditBudget
from sga.llm.schemas import (
    ClaudeCompletion,
    ClaudeTelemetry,
    ClaudeUsage,
    RoutingDecision,
)

ITERATIONS = 25
WARMUP_ITERATIONS = 3


class MockClaudeClient:
    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
        budget: AuditBudget | None = None,
    ) -> ClaudeCompletion:
        _ = system, user, response_schema, budget
        payload = {
            "summary": "Only supplied evidence was reviewed.",
            "findings": [
                {
                    "code": "content_review",
                    "title": "Review supplied content",
                    "description": "Only supplied evidence was reviewed.",
                    "severity": "info",
                    "evidence_refs": ["http_status"],
                    "confidence": 0.5,
                }
            ],
            "recommendations": [
                {
                    "action": "Review the evidence with its owner.",
                    "rationale": "No additional evidence was supplied.",
                    "evidence_refs": ["http_status"],
                }
            ],
            "confidence": 0.5,
            "limitations": ["This benchmark uses a mock Claude response."],
        }
        return ClaudeCompletion(
            text=json.dumps(payload),
            telemetry=ClaudeTelemetry(
                model_id=decision.model_id,
                effort=decision.effort,
                task_category=decision.task_category,
                latency_ms=0,
                usage=ClaudeUsage(input_tokens=256, output_tokens=96),
                estimated_cost_usd=0.0001,
                retry_count=0,
                validation_succeeded=True,
            ),
        )


def _request(client: TestClient) -> float:
    started = time.perf_counter()
    response = client.post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services/tree-care",
            "http_status": 200,
            "page_title": "Tree Care Services",
            "headings": ["Tree pruning", "Tree health"],
        },
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    if response.status_code != 200:
        raise RuntimeError(f"Mocked audit returned HTTP {response.status_code}")
    return elapsed_ms


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percentile * len(ordered)) - 1))
    return ordered[index]


def main() -> None:
    settings = Settings(anthropic_api_key=SecretStr("benchmark-only"))
    app = create_app(settings, MockClaudeClient())
    with TestClient(app) as client:
        for _ in range(WARMUP_ITERATIONS):
            _request(client)
        tracemalloc.start()
        durations = [_request(client) for _ in range(ITERATIONS)]
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

    try:
        total_memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        total_memory = None

    result: dict[str, int | float | str | None] = {
        "benchmark": "mocked_claude_seo_api",
        "iterations": ITERATIONS,
        "warmup_iterations": WARMUP_ITERATIONS,
        "provider_requests": 0,
        "median_latency_ms": round(statistics.median(durations), 3),
        "p95_latency_ms": round(_percentile(durations, 0.95), 3),
        "peak_traced_python_allocations_bytes": peak_bytes,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor_reported_by_python": platform.processor() or None,
        "logical_cpu_count": os.cpu_count(),
        "system_memory_bytes_if_reported": total_memory,
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
