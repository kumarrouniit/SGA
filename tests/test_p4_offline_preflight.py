"""Synthetic controls for the manual Phase 4 preflight. No historical payloads."""

import runpy
import socket
import subprocess
import sys
from pathlib import Path

import p3_evaluation as p3
import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts/verification/offline_p3_preflight.py"
)
verify = runpy.run_path(str(SCRIPT))["verify"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(p3, "history", list)

    def deny(*args, **kwargs):
        pytest.fail("unexpected network access")

    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)


def test_history_dependency(monkeypatch):
    reads = []
    monkeypatch.setattr(p3, "history", lambda: reads.append("history") or [])
    checks = verify(p3)
    assert reads
    assert len(set(checks)) == 9


@pytest.mark.parametrize(
    ("guard", "probe"),
    [
        ("intake", "duplicate_population"),
        ("intake", "unsupported_origin"),
        ("intake", "missing_authorization"),
        ("seal_submission", "missing_reviewer_identity"),
        ("seal_submission", "missing_reviewer_qualification"),
        ("seal_submission", "incomplete_judgments"),
        ("read_lock", "tampered_lock"),
    ],
)
@pytest.mark.parametrize("wrong_reason", [False, True])
def test_rejection_is_specific(monkeypatch, guard, probe, wrong_reason):
    original = getattr(p3, guard)

    def weakened(*args):
        try:
            return original(*args)
        except ValueError:
            if guard == "intake":
                _, _, _, origin, auth, cases, _ = args
                target = {
                    "duplicate_population": len(cases) == 2
                    and origin == "synthetic"
                    and bool(auth),
                    "unsupported_origin": origin == "live"
                    and bool(auth)
                    and len(cases) == 1,
                    "missing_authorization": origin == "synthetic"
                    and not auth
                    and len(cases) == 1,
                }[probe]
            elif guard == "seal_submission":
                _, _, _, identity, qualification, grades = args
                target = {
                    "missing_reviewer_identity": not identity
                    and qualification
                    and grades,
                    "missing_reviewer_qualification": identity
                    and not qualification
                    and grades,
                    "incomplete_judgments": identity and qualification and not grades,
                }[probe]
            else:
                target = True
            if not target:
                raise
            if wrong_reason:
                raise ValueError("unrelated validation failure") from None
            return None

    monkeypatch.setattr(p3, guard, weakened)
    reason = "unexpected rejection" if wrong_reason else "accepted invalid input"
    with pytest.raises(RuntimeError, match=f"reject_{probe}: {reason}"):
        verify(p3)


def test_optimized_wrong_intake_fails():
    code = """
import runpy, sys
from types import SimpleNamespace
verify = runpy.run_path(sys.argv[1])["verify"]
fake = SimpleNamespace(intake=lambda *a: None, read_lock=lambda _: dict(origin="wrong", properties=1))
try:
    verify(fake)
except RuntimeError as exc:
    if str(exc) == "invalid synthetic intake":
        sys.exit(0)
sys.exit(1)
"""
    subprocess.run(
        [sys.executable, "-I", "-B", "-O", "-c", code, str(SCRIPT)],
        check=True,
        timeout=20,
    )
