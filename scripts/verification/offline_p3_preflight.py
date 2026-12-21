#!/usr/bin/env python3
"""Synthetic-only smoke test for existing SGA P3 coordinator utilities.

No network, no site crawling, no client data. Tempfile records only.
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
    checks = []
    with tempfile.TemporaryDirectory(prefix="sga-p4-gate-synthetic-") as td:
        folder = Path(td)
        lock = mod.intake(
            folder,
            "gate001",
            1,
            "synthetic",
            "SYNTHETIC-ONLY-NO-PROPERTY-AUTH",
            [case],
            [],
        )
        payload = mod.read_lock(lock)
        assert payload["origin"] == "synthetic" and payload["properties"] == 1
        checks.append("synthetic_intake_and_sha_lock")
        try:
            mod.intake(
                folder, "duplicate", 1, "synthetic", "SYNTHETIC", [case, case], []
            )
        except ValueError:
            checks.append("reject_duplicate_population")
        else:
            raise AssertionError("duplicate case accepted")
        try:
            mod.intake(folder, "unauthorized", 1, "live", "", [case], [])
        except ValueError:
            checks.append("reject_unsupported_origin")
        else:
            raise AssertionError("unapproved origin accepted")
        try:
            mod.seal_submission(folder, lock, "A", "", "", [])
        except ValueError:
            checks.append("reject_missing_reviewer_metadata")
        else:
            raise AssertionError("missing reviewer metadata accepted")
        path, _pin = lock
        path.write_bytes(path.read_bytes() + b" ")
        try:
            mod.read_lock(lock)
        except ValueError:
            checks.append("reject_tampered_lock")
        else:
            raise AssertionError("tampered lock accepted")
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


if __name__ == "__main__":
    main()
