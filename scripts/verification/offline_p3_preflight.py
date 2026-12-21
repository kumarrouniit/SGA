#!/usr/bin/env python3
"""Synthetic-only smoke test for existing SGA P3 coordinator utilities.

Trusted checkout only. intake reads historical fixtures via history for screening.
No crawling or new property evidence. Generated records use temporary storage.
This is NOT a substitute for full local CQA, authorization review, or human assessment.
"""

import importlib.util
import json
import sys
import tempfile
from pathlib import Path


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -B offline_p3_preflight.py /path/to/SGA")
    repo = Path(sys.argv[1]).expanduser().resolve()
    module_path = repo / "tests" / "p3_evaluation.py"
    if not module_path.is_file():
        raise SystemExit("SGA tests/p3_evaluation.py not found")
    spec = importlib.util.spec_from_file_location("p3_evaluation_readonly", module_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    checks = verify(mod)
    print(
        json.dumps(
            {
                "mode": "synthetic-only",
                "checks": checks,
                "passed": len(checks),
                "failed": 0,
                "real_evidence": False,
            },
            indent=2,
        )
    )


def verify(mod):
    """Exercise one invalid input at a time against a valid synthetic control."""
    checks = []

    def rejected(name, reason, function, *args):
        try:
            function(*args)
        except ValueError as exc:
            if exc.args != (reason,):
                raise RuntimeError(f"{name}: unexpected rejection") from None
        else:
            raise RuntimeError(f"{name}: accepted invalid input")
        checks.append(name)

    case = {
        "id": "gate001_synthetic_case_001",
        "host": "gate001-synthetic-test.invalid",
        "pages": [
            {
                "url": "/gate001-readiness",
                "status": 200,
                "meta": [],
                "canonical": ["/gate001-readiness"],
            }
        ],
    }
    auth = "SYNTHETIC-ONLY-NO-PROPERTY-AUTH"
    grade = {
        "id": case["id"],
        "severity": "info",
        "priority": 4,
        "critical": False,
        "unsupported": False,
        "abstain": False,
        "state": "technically indexable",
        "canonical": "self",
        "evidence": ["pages[0]"],
        "rationale": "Synthetic self-canonical response for schema verification only.",
    }
    with tempfile.TemporaryDirectory(prefix="sga-p4-gate-synthetic-") as td:
        folder = Path(td)
        lock = mod.intake(folder, "gate001", 1, "synthetic", auth, [case], [])
        payload = mod.read_lock(lock)
        if payload["origin"] != "synthetic" or payload["properties"] != 1:
            raise RuntimeError("invalid synthetic intake")
        checks.append("synthetic_intake_and_sha_lock")

        rejected(
            "reject_duplicate_population",
            "population overlap",
            mod.intake,
            folder,
            "duplicate",
            1,
            "synthetic",
            auth,
            [case, case],
            [],
        )
        rejected(
            "reject_unsupported_origin",
            "provenance",
            mod.intake,
            folder,
            "origin",
            1,
            "live",
            auth,
            [case],
            [],
        )
        rejected(
            "reject_missing_authorization",
            "provenance",
            mod.intake,
            folder,
            "authorization",
            1,
            "synthetic",
            "",
            [case],
            [],
        )

        reviewer, qualification = "synthetic-reviewer", "synthetic-qualification"
        submission = mod.seal_submission(
            folder, lock, "A", reviewer, qualification, [grade]
        )
        if mod.read_lock(submission)["grades"] != [grade]:
            raise RuntimeError("invalid synthetic judgment")
        checks.append("synthetic_judgment_control")
        rejected(
            "reject_missing_reviewer_identity",
            "reviewer metadata",
            mod.seal_submission,
            folder,
            lock,
            "B",
            "",
            qualification,
            [grade],
        )
        rejected(
            "reject_missing_reviewer_qualification",
            "reviewer metadata",
            mod.seal_submission,
            folder,
            lock,
            "B",
            reviewer,
            "",
            [grade],
        )
        rejected(
            "reject_incomplete_judgments",
            "incomplete judgments",
            mod.seal_submission,
            folder,
            lock,
            "B",
            reviewer,
            qualification,
            [],
        )

        path, _pin = lock
        path.write_bytes(path.read_bytes() + b" ")
        rejected("reject_tampered_lock", "freeze violation", mod.read_lock, lock)
    return checks


if __name__ == "__main__":
    main()
