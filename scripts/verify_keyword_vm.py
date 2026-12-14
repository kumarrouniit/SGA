"""Verify populated keyword research and actual cgroup enforcement in the configured VM."""

import json
import time
import uuid
from pathlib import Path

from sga.config import get_settings
from sga.keyword_research_v2.saved_report import research_from_report
from sga.keyword_research_v2.topic_intelligence_worker import (
    IsolatedKeywordResearchSupervisor,
    KeywordResearchWorkerError,
    _validate_service_controls,
)


def main():
    settings = get_settings()

    def supervisor(timeout=30):
        return IsolatedKeywordResearchSupervisor(
            timeout_seconds=timeout,
            lima_instance=settings.keyword_worker_lima_instance,
            lima_executable=settings.keyword_worker_lima_executable,
            lima_python=settings.keyword_worker_lima_python,
        )

    worker = supervisor()
    evidence = json.loads(
        Path("docs/SPECIALIST_DASHBOARD_E2E_2026-11-02.json").read_text()
    )["live_audit"]
    submission = research_from_report(uuid.uuid4(), evidence)
    payload = submission.contract()
    result = worker.analyze(payload.request, m5=payload.m5, m6=payload.m6)
    assert result.foundation.source_response.keyword_topic_candidates
    assert worker._manager.directory is None
    checks = {"populated_research": "passed", "private_temp_cleanup": "passed"}
    print("Populated keyword research passed", flush=True)
    manager = worker._manager
    controls = {}
    for kind, program in (
        ("memory", "x=bytearray(1500*1024*1024);import time;time.sleep(60)"),
        ("deadline", "import time;time.sleep(60)"),
    ):
        unit = "sga-m103-verify-" + uuid.uuid4().hex + ".service"
        try:
            manager.start(unit, [manager.python, "-I", "-c", program])
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                state = manager.show(unit)
                _validate_service_controls(state)
                if state["ActiveState"] in {"active", "failed", "inactive"}:
                    break
                time.sleep(0.2)
            controls[kind] = state
            expected = "oom-kill" if kind == "memory" else "timeout"
            assert state.get("Result") == expected, state
            checks[kind + "_enforced"] = "passed"
            print(kind + " enforcement passed", flush=True)
        finally:
            manager.cleanup(unit)
    # Short caller deadline must also stop the cgroup and clean temporary data.
    short = supervisor(0.01)
    try:
        short.analyze(payload.request, m5=payload.m5, m6=payload.m6)
    except KeywordResearchWorkerError as exc:
        assert exc.details.code == "worker_timeout", exc.details
    else:
        raise AssertionError("Expected deadline failure")
    assert short._manager.directory is None
    checks["host_deadline_and_cleanup"] = "passed"
    checks.update(verify_cancellation(settings))
    output = {
        "checks": checks,
        "controls": controls,
        "candidate_count": len(
            result.foundation.source_response.keyword_topic_candidates
        ),
        "cluster_count": len(result.foundation.keyword_clusters),
        "mapping_count": len(result.foundation.page_mappings),
    }
    Path("docs/KEYWORD_VM_VERIFICATION_2026-11-02.json").write_text(
        json.dumps(output, indent=2) + "\n"
    )
    print(json.dumps(output, indent=2))


def verify_cancellation(settings):
    """Use a real long-running service to exercise supervisor cancellation."""
    import threading
    from datetime import UTC, datetime

    from sga.keyword_research_v2.schemas import KeywordResearchV2Request

    worker = IsolatedKeywordResearchSupervisor(
        lima_instance=settings.keyword_worker_lima_instance,
        lima_executable=settings.keyword_worker_lima_executable,
        lima_python=settings.keyword_worker_lima_python,
    )
    prepare = worker._manager.prepare

    def sleeping_worker(input_path, output_path):
        prepare(input_path, output_path)
        return [worker._manager.python, "-I", "-c", "import time;time.sleep(60)"]

    worker._manager.prepare = sleeping_worker
    outcomes = []

    def run():
        try:
            worker.analyze(
                KeywordResearchV2Request(
                    audit_id="cancel-verification",
                    audited_at=datetime.now(UTC),
                    canonical_property_url="https://guavatrees.com/",
                )
            )
        except KeywordResearchWorkerError as exc:
            outcomes.append(exc.details.code)

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with worker._state_lock:
            started = worker._active_unit is not None and not worker._starting
        if started:
            break
        time.sleep(0.05)
    assert started
    assert worker.cancel_active()
    thread.join(timeout=10)
    assert not thread.is_alive() and outcomes == ["worker_cancelled"], outcomes
    assert worker._manager.directory is None
    unavailable = IsolatedKeywordResearchSupervisor(
        lima_instance="sga-unavailable-verification",
        lima_executable=settings.keyword_worker_lima_executable,
        lima_python=settings.keyword_worker_lima_python,
    )
    try:
        unavailable._manager.probe()
    except KeywordResearchWorkerError as exc:
        assert exc.details.code == "resource_enforcement_unavailable"
    else:
        raise AssertionError("Unavailable VM must fail closed")
    return {"cancellation_and_cleanup": "passed", "missing_vm_fails_closed": "passed"}


if __name__ == "__main__":
    main()
