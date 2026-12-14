import json
import subprocess
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.keyword_research_v2.topic_intelligence import analyze_keyword_research_v23
from sga.keyword_research_v2.topic_intelligence_worker import (
    _SYSTEMD_PROPERTIES,
    IsolatedKeywordResearchSupervisor,
    KeywordResearchWorkerError,
    WorkerErrorDetails,
    _encode_worker_input,
    _read_worker_response,
    _SystemdUserManager,
    _validate_service_controls,
    _worker_main,
)

_VALID_CONTROLS = {
    "ActiveState": "active",
    "Result": "success",
    "ExecMainStatus": "0",
    "MemoryMax": "1073741824",
    "MemorySwapMax": "0",
    "RuntimeMaxUSec": "30s",
    "TimeoutStopUSec": "1s",
    "KillMode": "control-group",
    "SendSIGKILL": "yes",
}


def _enable_mock_systemd(monkeypatch) -> None:
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.platform.system",
        lambda: "Linux",
    )


class _FakeManager:
    def __init__(self, states=None) -> None:
        self.states = list(states or [_VALID_CONTROLS.copy()])
        self.started = []
        self.stopped = []
        self.cleaned = []
        self.block: threading.Event | None = None
        self.start_block = False
        self.start_entered = threading.Event()
        self.start_release = threading.Event()
        self.start_error: KeywordResearchWorkerError | None = None
        self.show_entered = threading.Event()

    def probe(self) -> None:
        return

    def prepare(self, input_path, output_path):
        from sga.keyword_research_v2.topic_intelligence_worker import _worker_command

        return _worker_command(input_path, output_path)

    def read_response(self, output_path):
        from sga.keyword_research_v2.topic_intelligence_worker import (
            _read_worker_response,
        )

        return _read_worker_response(output_path)

    def start(self, unit, command) -> None:
        if self.start_error is not None:
            raise self.start_error
        if self.cleaned:
            self.states[:] = [_VALID_CONTROLS.copy()]
        self.started.append((unit, command))
        if self.start_block:
            self.start_entered.set()
            self.start_release.wait(timeout=2)

    def show(self, unit):
        self.show_entered.set()
        if self.block is not None:
            self.block.wait(timeout=2)
        if len(self.states) > 1:
            return self.states.pop(0)
        return self.states[0]

    def stop(self, unit) -> None:
        self.stopped.append(unit)
        self.states[:] = [
            {
                **_VALID_CONTROLS,
                "ActiveState": "inactive",
                "Result": "success",
                "ExecMainStatus": "0",
            }
        ]
        if self.block is not None:
            self.block.set()

    def cleanup(self, unit) -> None:
        self.cleaned.append(unit)
        self.stop(unit)


def _empty_request() -> KeywordResearchV2Request:
    return KeywordResearchV2Request(
        audit_id="isolated-worker-test",
        audited_at=datetime(2026, 10, 23, tzinfo=UTC),
        canonical_property_url="https://guavatrees.com/",
        authorized_target_pages=[],
    )


def test_supervisor_fails_closed_without_linux_systemd(monkeypatch) -> None:
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.platform.system",
        lambda: "Darwin",
    )

    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())

    assert error.value.details.code == "unsupported_platform"


def test_worker_input_transport_rejects_oversized_payload(monkeypatch) -> None:
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.MAX_WORKER_INPUT_BYTES",
        1,
    )

    with pytest.raises(KeywordResearchWorkerError) as error:
        _encode_worker_input(
            _empty_request(),
            m5=None,
            m6=None,
            m7=None,
            m7_request=None,
        )

    assert error.value.details.code == "oversized_input"
    assert error.value.details.limit == 1


def test_worker_returns_structured_error_for_malformed_input(tmp_path) -> None:
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "output.json"
    input_path.write_text("{not-json", encoding="utf-8")

    assert _worker_main(str(input_path), str(output_path)) == 0
    envelope = json.loads(output_path.read_text(encoding="utf-8"))

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "worker_failed"


def test_systemd_launch_command_contains_every_required_control(monkeypatch) -> None:
    captured = []

    class _Result:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.platform.system",
        lambda: "Linux",
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.subprocess.run",
        lambda args, **kwargs: captured.append(args) or _Result(),
    )
    manager = _SystemdUserManager()
    manager.start("sga-m103-test.service", ["python", "-c", "pass"])

    command = captured[0]
    for prop, value in _SYSTEMD_PROPERTIES.items():
        assert f"--property={prop}={value}" in command
    assert "--no-block" in command
    assert "--service-type=oneshot" in command
    assert "--property=RemainAfterExit=yes" in command


def test_systemd_manager_unavailable_fails_closed(monkeypatch) -> None:
    class _Result:
        returncode = 1
        stdout = ""
        stderr = "no user manager"

    _enable_mock_systemd(monkeypatch)
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.subprocess.run",
        lambda *_args, **_kwargs: _Result(),
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        _SystemdUserManager().probe()
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_systemd_probe_timeout_fails_closed(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)

    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("systemctl", 3)

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.subprocess.run", timeout
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        _SystemdUserManager().probe()
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_systemd_service_control_verification_fails_closed() -> None:
    invalid = {**_VALID_CONTROLS, "MemoryMax": "max"}
    with pytest.raises(KeywordResearchWorkerError) as error:
        _validate_service_controls(invalid)
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_cleanup_accepts_transient_unit_unloaded_after_stop(monkeypatch) -> None:
    manager = _SystemdUserManager()
    states = iter([{"LoadState": "loaded"}, {"LoadState": "not-found"}])
    monkeypatch.setattr(manager, "show", lambda _unit: next(states))
    monkeypatch.setattr(manager, "stop", lambda _unit: None)

    def unexpected_reset(*_args, **_kwargs):
        pytest.fail("reset-failed should not run after the unit is unloaded")

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.subprocess.run",
        unexpected_reset,
    )

    manager.cleanup("sga-cleanup-race.service")


def test_cleanup_accepts_unit_unloaded_during_reset_failed(monkeypatch) -> None:
    class Result:
        returncode = 1
        stdout = ""
        stderr = "Unit not loaded"

    manager = _SystemdUserManager()
    states = iter(
        [
            {"LoadState": "loaded"},
            {"LoadState": "loaded"},
            {"LoadState": "not-found"},
        ]
    )
    monkeypatch.setattr(manager, "show", lambda _unit: next(states))
    monkeypatch.setattr(manager, "stop", lambda _unit: None)
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.subprocess.run",
        lambda *_args, **_kwargs: Result(),
    )

    manager.cleanup("sga-cleanup-reset-race.service")


def test_successful_systemd_worker_returns_valid_deterministic_response(
    monkeypatch,
) -> None:
    _enable_mock_systemd(monkeypatch)
    request = _empty_request()
    expected = analyze_keyword_research_v23(request)
    manager = _FakeManager()
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._read_worker_response",
        lambda _path: expected,
    )
    first = IsolatedKeywordResearchSupervisor().analyze(request)
    second = IsolatedKeywordResearchSupervisor().analyze(request)

    assert first == expected == second
    assert len(manager.started) == 2
    assert manager.started[0][0] != manager.started[1][0]
    assert len(manager.cleaned) == 2


def test_supervisor_timeout_stops_and_cleans_service(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(states=[{**_VALID_CONTROLS, "ActiveState": "activating"}])
    real_sleep = time.sleep
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.time.sleep",
        lambda _delay: real_sleep(0.02),
    )

    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor(timeout_seconds=0.01).analyze(
            _empty_request()
        )

    assert error.value.details.code == "worker_timeout"
    assert manager.stopped
    assert manager.cleaned == [manager.stopped[-1]]


def test_systemd_runtime_timeout_result_maps_to_worker_timeout(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(states=[{**_VALID_CONTROLS, "Result": "timeout"}])
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())
    assert error.value.details.code == "worker_timeout"
    assert manager.cleaned


def test_unexpected_worker_exit_is_structured_and_cleaned(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(
        states=[
            {
                **_VALID_CONTROLS,
                "Result": "exit-code",
                "ExecMainStatus": "7",
            }
        ]
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())
    assert error.value.details.code == "worker_exit"
    assert error.value.details.observed == 7
    assert manager.cleaned


def test_systemd_oom_result_maps_to_memory_limit(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(states=[{**_VALID_CONTROLS, "Result": "oom-kill"}])
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )

    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())

    assert error.value.details.code == "worker_memory_limit"
    assert manager.cleaned


def test_cancellation_stops_service_and_reports_cancelled(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(states=[{**_VALID_CONTROLS, "ActiveState": "activating"}])
    manager.block = threading.Event()
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    supervisor = IsolatedKeywordResearchSupervisor()
    outcome = []

    def run() -> None:
        try:
            supervisor.analyze(_empty_request())
        except KeywordResearchWorkerError as exc:
            outcome.append(exc.details.code)

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 2
    while not manager.show_entered.is_set() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert supervisor.cancel_active(), outcome
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert outcome == ["worker_cancelled"]
    assert manager.stopped
    assert manager.cleaned
    assert supervisor.cancel_active() is False


def test_cancellation_during_startup_is_honored_after_unit_creation(
    monkeypatch,
) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager()
    manager.start_block = True
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    supervisor = IsolatedKeywordResearchSupervisor()
    outcome = []
    thread = threading.Thread(
        target=lambda: _capture_worker_error(outcome, supervisor, _empty_request())
    )
    thread.start()
    assert manager.start_entered.wait(timeout=2)
    assert supervisor.cancel_active()
    assert manager.stopped == []
    manager.start_release.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert outcome == ["worker_cancelled"]
    assert manager.stopped
    assert manager.cleaned


def test_concurrent_job_is_rejected_and_supervisor_recovers(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager(states=[{**_VALID_CONTROLS, "ActiveState": "activating"}])
    manager.block = threading.Event()
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    supervisor = IsolatedKeywordResearchSupervisor(timeout_seconds=0.5)
    outcome = []
    thread = threading.Thread(
        target=lambda: _capture_worker_error(outcome, supervisor, _empty_request())
    )
    thread.start()
    deadline = time.monotonic() + 2
    while not manager.show_entered.is_set() and time.monotonic() < deadline:
        time.sleep(0.005)
    with pytest.raises(KeywordResearchWorkerError) as error:
        supervisor.analyze(_empty_request())
    assert error.value.details.code == "concurrent_job", (
        error.value.details.model_dump(),
        outcome,
    )
    assert supervisor.cancel_active()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert outcome == ["worker_cancelled"]
    expected = analyze_keyword_research_v23(_empty_request())
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._read_worker_response",
        lambda _path: expected,
    )
    assert supervisor.analyze(_empty_request()) == expected


def test_start_failure_still_cleans_unit_and_temp_directory(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager()
    temp_paths = []
    real_temp_dir = tempfile.TemporaryDirectory

    class _TrackingTempDir:
        def __init__(self, *args, **kwargs) -> None:
            self._inner = real_temp_dir(*args, **kwargs)
            self.name = self._inner.name

        def __enter__(self):
            path = self._inner.__enter__()
            temp_paths.append(Path(path))
            return path

        def __exit__(self, *args):
            return self._inner.__exit__(*args)

    manager.start_error = KeywordResearchWorkerError(
        WorkerErrorDetails(
            code="resource_enforcement_unavailable",
            message="required systemd control unavailable",
        )
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.tempfile.TemporaryDirectory",
        _TrackingTempDir,
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())

    assert error.value.details.code == "resource_enforcement_unavailable"
    assert manager.cleaned
    assert temp_paths and all(not path.exists() for path in temp_paths)


def test_malformed_worker_output_still_cleans_service(monkeypatch) -> None:
    _enable_mock_systemd(monkeypatch)
    manager = _FakeManager()
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        lambda: manager,
    )

    def malformed_output(_path):
        raise KeywordResearchWorkerError(
            WorkerErrorDetails(code="worker_failed", message="malformed response")
        )

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._read_worker_response",
        malformed_output,
    )
    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())
    assert error.value.details.code == "worker_failed"
    assert manager.cleaned


def _capture_worker_error(outcome, supervisor, request) -> None:
    try:
        supervisor.analyze(request)
    except KeywordResearchWorkerError as exc:
        outcome.append(exc.details.code)


def test_missing_systemd_manager_fails_closed(monkeypatch) -> None:
    class _UnavailableManager:
        def probe(self):
            raise KeywordResearchWorkerError(
                WorkerErrorDetails(
                    code="resource_enforcement_unavailable", message="offline"
                )
            )

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker._SystemdUserManager",
        _UnavailableManager,
    )

    with pytest.raises(KeywordResearchWorkerError) as error:
        IsolatedKeywordResearchSupervisor().analyze(_empty_request())
    assert error.value.details.code == "resource_enforcement_unavailable"


def test_malformed_and_oversized_worker_outputs_are_rejected(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "out.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(KeywordResearchWorkerError) as malformed:
        _read_worker_response(path)
    assert malformed.value.details.code == "worker_failed"

    path.write_bytes(b"x" * 11)
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.MAX_M103_RESPONSE_BYTES",
        10,
    )
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.MAX_WORKER_ERROR_BYTES",
        0,
    )
    with pytest.raises(KeywordResearchWorkerError) as oversized:
        _read_worker_response(path)
    assert oversized.value.details.code == "oversized_output"
