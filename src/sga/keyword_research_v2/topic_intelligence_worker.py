"""Linux systemd isolation, directly or through a local Lima VM, for M10.3."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import ModuleType
from typing import Literal

_resource: ModuleType | None
try:
    import resource as _resource
except ImportError:
    _resource = None

from pydantic import Field

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.keyword_research_v2.topic_intelligence_schemas import (
    MAX_M103_RESPONSE_BYTES,
    KeywordResearchV23Response,
)
from sga.schemas import StrictModel

WORKER_MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
WORKER_WALL_CLOCK_LIMIT_SECONDS = 30.0
MAX_WORKER_INPUT_BYTES = 64 * 1024 * 1024
MAX_WORKER_ERROR_BYTES = 64 * 1024
_WORKER_MODULE = "sga.keyword_research_v2.topic_intelligence_worker"
_SYSTEMD_PROPERTIES = {
    "MemoryMax": "1G",
    "MemorySwapMax": "0",
    "RuntimeMaxSec": "30s",
    "TimeoutStopSec": "1s",
    "KillMode": "control-group",
    "SendSIGKILL": "yes",
}
_SYSTEMD_SHOW_PROPERTIES = (
    "LoadState",
    "ActiveState",
    "Result",
    "ExecMainStatus",
    "MemoryMax",
    "MemorySwapMax",
    "RuntimeMaxUSec",
    "TimeoutStopUSec",
    "KillMode",
    "SendSIGKILL",
)

WorkerErrorCode = Literal[
    "unsupported_platform",
    "resource_enforcement_unavailable",
    "oversized_input",
    "oversized_output",
    "worker_timeout",
    "worker_cancelled",
    "worker_memory_limit",
    "worker_exit",
    "worker_failed",
    "concurrent_job",
    "worker_cleanup_failed",
    "resource_limit_exceeded",
]


class WorkerErrorDetails(StrictModel):
    code: WorkerErrorCode
    message: str = Field(min_length=1, max_length=300)
    resource: str | None = Field(default=None, max_length=80)
    limit: int | None = Field(default=None, ge=0)
    observed: int | None = Field(default=None, ge=0)


class KeywordResearchWorkerError(RuntimeError):
    def __init__(self, details: WorkerErrorDetails) -> None:
        self.details = details
        super().__init__(details.model_dump_json())


class _SystemdUserManager:
    def __init__(self) -> None:
        self.prefix: list[str] = []
        self.systemctl = ["systemctl", "--user", "--no-pager"]

    def probe(self) -> None:
        if platform.system() != "Linux":
            raise _worker_error(
                "unsupported_platform",
                "Isolated workers require Linux and a user systemd manager.",
            )
        if _resource is None or not hasattr(_resource, "RLIMIT_AS"):
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The worker address-space limit is unavailable.",
            )
        try:
            result = subprocess.run(
                [*self.systemctl, "show-environment"],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The user systemd manager is unavailable.",
            ) from exc
        if result.returncode != 0:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The user systemd manager is unavailable.",
            )

    def prepare(self, input_path: Path, output_path: Path) -> list[str]:
        return _worker_command(input_path, output_path)

    def read_response(self, output_path: Path) -> KeywordResearchV23Response:
        return _read_worker_response(output_path)

    def start(self, unit: str, command: list[str]) -> None:
        arguments = [
            *self.prefix,
            "systemd-run",
            "--user",
            "--no-pager",
            f"--unit={unit}",
            "--service-type=oneshot",
            "--no-block",
            *[
                f"--property={key}={value}"
                for key, value in _SYSTEMD_PROPERTIES.items()
            ],
            "--property=RemainAfterExit=yes",
            "--",
            *command,
        ]
        try:
            result = subprocess.run(
                arguments,
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "The transient systemd worker service could not be started safely.",
            ) from exc
        if result.returncode != 0:
            raise _worker_error(
                "resource_enforcement_unavailable",
                "Systemd rejected the required worker service controls.",
            )

    def show(self, unit: str) -> dict[str, str]:
        try:
            result = subprocess.run(
                [
                    *self.systemctl,
                    "show",
                    unit,
                    *[f"--property={prop}" for prop in _SYSTEMD_SHOW_PROPERTIES],
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _worker_error(
                "worker_failed",
                "Could not inspect the transient systemd worker service.",
            ) from exc
        if result.returncode != 0:
            raise _worker_error(
                "worker_failed",
                "Could not inspect the transient systemd worker service.",
            )
        return dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )

    def stop(self, unit: str) -> None:
        try:
            result = subprocess.run(
                [*self.systemctl, "stop", unit],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _worker_error(
                "worker_cleanup_failed",
                "The systemd worker service could not be stopped.",
            ) from exc
        if result.returncode != 0:
            raise _worker_error(
                "worker_cleanup_failed",
                "The systemd worker service could not be stopped.",
            )

    def cleanup(self, unit: str) -> None:
        if self.show(unit).get("LoadState") == "not-found":
            return

        try:
            self.stop(unit)
        except KeywordResearchWorkerError:
            # A transient unit can disappear between show() and stop().
            if self.show(unit).get("LoadState") == "not-found":
                return
            raise

        # systemd may unload a transient unit immediately after stopping it.
        if self.show(unit).get("LoadState") == "not-found":
            return

        try:
            result = subprocess.run(
                [*self.systemctl, "reset-failed", unit],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if self.show(unit).get("LoadState") == "not-found":
                return
            raise _worker_error(
                "worker_cleanup_failed",
                "The transient systemd worker unit could not be cleaned up.",
            ) from exc

        if result.returncode != 0:
            # Treat reset-failed's "not loaded" race as success only when
            # systemd confirms that the unit has actually disappeared.
            if self.show(unit).get("LoadState") == "not-found":
                return
            raise _worker_error(
                "worker_cleanup_failed",
                "The transient systemd worker unit could not be cleaned up.",
            )

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.show(unit).get("LoadState") == "not-found":
                return
            time.sleep(0.02)
        raise _worker_error(
            "worker_cleanup_failed",
            "The transient systemd worker unit remained loaded after cleanup.",
        )


class IsolatedKeywordResearchSupervisor:
    """Runs one M10.3 job at a time as a resource-limited user service."""

    def __init__(
        self,
        *,
        timeout_seconds: float = WORKER_WALL_CLOCK_LIMIT_SECONDS,
        lima_instance: str | None = None,
        lima_executable: str = "/usr/local/bin/limactl",
        lima_python: str | None = None,
    ) -> None:
        if not 0 < timeout_seconds <= WORKER_WALL_CLOCK_LIMIT_SECONDS:
            raise ValueError("worker timeout must be between 0 and 30 seconds")
        self.timeout_seconds = timeout_seconds
        self._job_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._active_unit: str | None = None
        self._starting = False
        self._shutting_down = False
        self._cancel_requested = threading.Event()
        if lima_instance:
            from sga.keyword_research_v2.lima_worker import LimaSystemdManager

            self._manager = LimaSystemdManager(
                lima_instance, lima_executable, lima_python
            )
        else:
            self._manager = _SystemdUserManager()

    def cancel_active(self) -> bool:
        with self._state_lock:
            unit = self._active_unit
            if unit is None or self._shutting_down:
                return False
            self._cancel_requested.set()
            starting = self._starting
        if not starting:
            self._manager.stop(unit)
        return True

    def analyze(
        self,
        request: KeywordResearchV2Request,
        *,
        m5: KeywordAuditResponse | None = None,
        m6: AdvancedContentAuditResponse | None = None,
        m7: CompetitorAuditResponse | None = None,
        m7_request: CompetitorAuditRequest | None = None,
    ) -> KeywordResearchV23Response:
        if not self._job_lock.acquire(blocking=False):
            raise _worker_error(
                "concurrent_job",
                "This supervisor already has an active M10.3 worker.",
                limit=1,
                observed=2,
            )

        unit: str | None = None
        failure: BaseException | None = None
        cleanup_error: KeywordResearchWorkerError | None = None
        self._cancel_requested.clear()
        started_at = time.monotonic()
        try:
            self._manager.probe()
            payload = _encode_worker_input(
                request, m5=m5, m6=m6, m7=m7, m7_request=m7_request
            )
            with tempfile.TemporaryDirectory(prefix="sga-m103-") as directory:
                input_path = Path(directory) / "input.json"
                output_path = Path(directory) / "output.json"
                input_path.write_bytes(payload)
                unit = f"sga-m103-{uuid.uuid4().hex}.service"
                try:
                    with self._state_lock:
                        self._active_unit = unit
                        self._starting = True
                    try:
                        self._manager.start(
                            unit, self._manager.prepare(input_path, output_path)
                        )
                    finally:
                        with self._state_lock:
                            self._starting = False
                    if self._cancel_requested.is_set():
                        self._manager.stop(unit)
                    deadline = started_at + self.timeout_seconds
                    service = self._wait_for_service(unit, deadline)
                    if service.get("Result") == "oom-kill":
                        raise _worker_error(
                            "worker_memory_limit",
                            "Systemd terminated the worker after its memory limit.",
                            limit=WORKER_MEMORY_LIMIT_BYTES,
                        )
                    if service.get("Result") == "timeout":
                        raise _worker_error(
                            "worker_timeout",
                            "Systemd terminated the worker after its runtime limit.",
                            limit=int(self.timeout_seconds),
                        )
                    if self._cancel_requested.is_set():
                        raise _worker_error(
                            "worker_cancelled",
                            "The isolated M10.3 job was cancelled by its supervisor.",
                        )
                    if service.get("ActiveState") not in {"active", "failed"}:
                        raise _worker_error(
                            "worker_failed",
                            "The systemd worker service ended in an unexpected state.",
                        )
                    if service.get("Result") != "success":
                        raise _worker_error(
                            "worker_exit",
                            "The isolated M10.3 worker exited unexpectedly.",
                            observed=_integer_or_none(service.get("ExecMainStatus")),
                        )
                    result = self._manager.read_response(output_path)
                    if time.monotonic() - started_at > self.timeout_seconds:
                        raise _worker_error(
                            "worker_timeout",
                            "The M10.3 job exceeded its deadline during response transfer.",
                            limit=int(self.timeout_seconds),
                            observed=int(time.monotonic() - started_at),
                        )
                finally:
                    with self._state_lock:
                        self._shutting_down = True
                    self._manager.cleanup(unit)
                    unit = None
                return result
        except (
            KeywordResearchWorkerError,
            KeyboardInterrupt,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            failure = exc
        finally:
            if unit is not None:
                try:
                    self._manager.cleanup(unit)
                except KeywordResearchWorkerError as exc:
                    cleanup_error = exc
            with self._state_lock:
                self._active_unit = None
                self._starting = False
                self._shutting_down = False
                self._cancel_requested.clear()
            self._job_lock.release()

        if cleanup_error is not None:
            if failure is not None:
                raise cleanup_error from failure
            raise cleanup_error
        if failure is None:
            raise _worker_error("worker_failed", "The worker ended without a result.")
        if isinstance(failure, KeywordResearchWorkerError):
            raise failure
        if isinstance(failure, KeyboardInterrupt):
            raise _worker_error(
                "worker_cancelled",
                "The isolated M10.3 job was cancelled by its caller.",
            ) from failure
        if isinstance(failure, Exception):
            raise _worker_error(
                "worker_failed",
                "The isolated M10.3 worker failed unexpectedly.",
            ) from failure
        raise failure

    def _wait_for_service(self, unit: str, deadline: float) -> dict[str, str]:
        verified_controls = False
        while True:
            service = self._manager.show(unit)
            if service.get("LoadState") == "not-found":
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _worker_error(
                        "worker_failed",
                        "Systemd did not load the transient worker service.",
                    )
                time.sleep(min(0.05, remaining))
                continue
            if not verified_controls:
                _validate_service_controls(service)
                verified_controls = True
            if service.get("ActiveState") in {"active", "inactive", "failed"}:
                return service
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._manager.stop(unit)
                final = self._manager.show(unit)
                if final.get("Result") == "oom-kill":
                    return final
                if self._cancel_requested.is_set():
                    raise _worker_error(
                        "worker_cancelled",
                        "The isolated M10.3 job was cancelled by its supervisor.",
                    )
                raise _worker_error(
                    "worker_timeout",
                    "The isolated M10.3 job exceeded its wall-clock deadline.",
                    limit=int(self.timeout_seconds),
                    observed=int(self.timeout_seconds),
                )
            time.sleep(min(0.05, remaining))


def analyze_keyword_research_v23_isolated(
    request: KeywordResearchV2Request,
    *,
    supervisor: IsolatedKeywordResearchSupervisor,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV23Response:
    return supervisor.analyze(request, m5=m5, m6=m6, m7=m7, m7_request=m7_request)


def _encode_worker_input(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7: CompetitorAuditResponse | None,
    m7_request: CompetitorAuditRequest | None,
) -> bytes:
    payload = {
        "request": request.model_dump(mode="json"),
        "m5": m5.model_dump(mode="json") if m5 is not None else None,
        "m6": m6.model_dump(mode="json") if m6 is not None else None,
        "m7": m7.model_dump(mode="json") if m7 is not None else None,
        "m7_request": m7_request.model_dump(mode="json")
        if m7_request is not None
        else None,
    }
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"))
    encoded = bytearray()
    for chunk in encoder.iterencode(payload):
        chunk_bytes = chunk.encode("utf-8")
        observed = len(encoded) + len(chunk_bytes)
        if observed > MAX_WORKER_INPUT_BYTES:
            raise _worker_error(
                "oversized_input",
                "Serialized M10.3 worker input exceeds its transport bound.",
                limit=MAX_WORKER_INPUT_BYTES,
                observed=observed,
            )
        encoded.extend(chunk_bytes)
    return bytes(encoded)


def _worker_command(
    input_path: Path, output_path: Path, executable: str | None = None
) -> list[str]:
    output_limit = MAX_M103_RESPONSE_BYTES + MAX_WORKER_ERROR_BYTES
    bootstrap = (
        "import resource,sys;"
        f"resource.setrlimit(resource.RLIMIT_AS,({WORKER_MEMORY_LIMIT_BYTES},"
        f"{WORKER_MEMORY_LIMIT_BYTES}));"
        f"resource.setrlimit(resource.RLIMIT_FSIZE,({output_limit},{output_limit}));"
        "resource.setrlimit(resource.RLIMIT_CORE,(0,0));"
        f"from {_WORKER_MODULE} import _worker_main;"
        f"raise SystemExit(_worker_main({str(input_path)!r},{str(output_path)!r}))"
    )
    return [executable or sys.executable, "-c", bootstrap]


def _worker_main(input_path: str, output_path: str) -> int:
    try:
        payload_bytes = Path(input_path).read_bytes()
        if len(payload_bytes) > MAX_WORKER_INPUT_BYTES:
            raise ValueError("oversized worker input")
        payload = json.loads(payload_bytes)
        request = KeywordResearchV2Request.model_validate(payload["request"])
        m5 = (
            KeywordAuditResponse.model_validate(payload["m5"])
            if payload.get("m5") is not None
            else None
        )
        m6 = (
            AdvancedContentAuditResponse.model_validate(payload["m6"])
            if payload.get("m6") is not None
            else None
        )
        m7 = (
            CompetitorAuditResponse.model_validate(payload["m7"])
            if payload.get("m7") is not None
            else None
        )
        m7_request = (
            CompetitorAuditRequest.model_validate(payload["m7_request"])
            if payload.get("m7_request") is not None
            else None
        )
        from sga.keyword_research_v2.topic_intelligence import (
            analyze_keyword_research_v23,
        )

        response = analyze_keyword_research_v23(
            request, m5=m5, m6=m6, m7=m7, m7_request=m7_request
        )
        envelope = {"ok": True, "response": response.model_dump(mode="json")}
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        from sga.keyword_research_v2.topic_intelligence_schemas import (
            KeywordResearchResourceLimitError,
        )

        if isinstance(exc, KeywordResearchResourceLimitError):
            envelope = {
                "ok": False,
                "error": {
                    "code": "resource_limit_exceeded",
                    "message": "An M10.3 output resource budget was exceeded.",
                    "resource": exc.details.resource,
                    "limit": exc.details.limit,
                    "observed": exc.details.observed,
                },
            }
        else:
            envelope = {
                "ok": False,
                "error": {
                    "code": "worker_failed",
                    "message": "The isolated M10.3 worker could not complete the job.",
                },
            }
    encoded = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    if len(encoded) > MAX_M103_RESPONSE_BYTES + MAX_WORKER_ERROR_BYTES:
        encoded = json.dumps(
            {
                "ok": False,
                "error": {
                    "code": "worker_failed",
                    "message": "The isolated worker response exceeded its bound.",
                },
            },
            separators=(",", ":"),
        ).encode()
    Path(output_path).write_bytes(encoded)
    return 0


def _read_worker_response(output_path: Path) -> KeywordResearchV23Response:
    try:
        size = output_path.stat().st_size if output_path.exists() else 0
        max_size = MAX_M103_RESPONSE_BYTES + MAX_WORKER_ERROR_BYTES
        if size > max_size:
            raise _worker_error(
                "oversized_output",
                "The isolated worker output exceeded its transport bound.",
                limit=max_size,
                observed=size,
            )
        if size == 0:
            raise _worker_error(
                "worker_failed", "The worker exited without a response."
            )
        output = output_path.read_bytes()
        envelope = json.loads(output)
        if not isinstance(envelope, dict):
            raise TypeError("malformed response envelope")
        if envelope.get("ok") is not True:
            error = envelope.get("error")
            if isinstance(error, dict):
                raise KeywordResearchWorkerError(
                    WorkerErrorDetails.model_validate(error)
                )
            raise ValueError("malformed worker error")
        return KeywordResearchV23Response.model_validate(envelope["response"])
    except KeywordResearchWorkerError:
        raise
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise _worker_error(
            "worker_failed",
            "The isolated M10.3 worker returned malformed output.",
        ) from exc


def _validate_service_controls(service: dict[str, str]) -> None:
    expected = {
        "MemoryMax": str(WORKER_MEMORY_LIMIT_BYTES),
        "MemorySwapMax": "0",
        "RuntimeMaxUSec": "30s",
        "TimeoutStopUSec": "1s",
        "KillMode": "control-group",
        "SendSIGKILL": "yes",
    }
    if any(service.get(key) != value for key, value in expected.items()):
        raise _worker_error(
            "resource_enforcement_unavailable",
            "The systemd worker service does not have every required resource control.",
        )


def _integer_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _worker_error(
    code: WorkerErrorCode,
    message: str,
    *,
    resource: str | None = None,
    limit: int | None = None,
    observed: int | None = None,
) -> KeywordResearchWorkerError:
    return KeywordResearchWorkerError(
        WorkerErrorDetails(
            code=code,
            message=message,
            resource=resource,
            limit=limit,
            observed=observed,
        )
    )
