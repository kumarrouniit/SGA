import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from sga.api import create_app
from sga.config import Settings
from sga.process_coordination import single_worker_operation


def test_worker_configuration_rejects_multiple_workers() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"worker_count": 2})


def test_web_concurrency_environment_rejects_multiple_workers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    settings = Settings(coordination_lock_file=tmp_path / "service.lock")

    with (
        pytest.raises(RuntimeError, match="requires one worker"),
        single_worker_operation(settings),
    ):
        pytest.fail("multi-worker configuration must not start")


def test_web_concurrency_environment_must_be_numeric_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEB_CONCURRENCY", "invalid")
    settings = Settings(coordination_lock_file=tmp_path / "service.lock")

    with (
        pytest.raises(RuntimeError, match="must be the integer 1"),
        single_worker_operation(settings),
    ):
        pytest.fail("invalid worker configuration must not start")


def test_process_lock_excludes_second_worker_and_releases_on_shutdown(
    tmp_path: Path,
) -> None:
    settings = Settings(coordination_lock_file=tmp_path / "service.lock")
    child_code = f"""
from pathlib import Path
from sga.config import Settings
from sga.process_coordination import single_worker_operation
settings = Settings(coordination_lock_file=Path({str(settings.coordination_lock_file)!r}))
with single_worker_operation(settings):
    print("acquired")
"""
    with single_worker_operation(settings):
        competing_worker = subprocess.run(
            [sys.executable, "-c", child_code],
            capture_output=True,
            check=False,
            text=True,
        )
        assert competing_worker.returncode != 0
        assert "Another service worker holds the coordination lock" in (
            competing_worker.stderr
        )

    acquired_after_shutdown = subprocess.run(
        [sys.executable, "-c", child_code],
        capture_output=True,
        check=False,
        text=True,
    )
    assert acquired_after_shutdown.returncode == 0
    assert acquired_after_shutdown.stdout.strip() == "acquired"


def test_api_lifespan_holds_and_releases_worker_lock(tmp_path: Path) -> None:
    settings = Settings(coordination_lock_file=tmp_path / "service.lock")
    first_app = create_app(settings)

    with (
        TestClient(first_app),
        pytest.raises(RuntimeError, match="Another service worker"),
        TestClient(create_app(settings)),
    ):
        pytest.fail("second app worker must not start")

    with TestClient(create_app(settings)):
        pass


def test_coordination_lock_does_not_follow_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "target.lock"
    target.write_text("", encoding="utf-8")
    lock_path = tmp_path / "service.lock"
    lock_path.symlink_to(target)

    with (
        pytest.raises(OSError),
        single_worker_operation(Settings(coordination_lock_file=lock_path)),
    ):
        pytest.fail("lock path symlink must be rejected")
