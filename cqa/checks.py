"""CQA control tests, deliberately separate from the application population."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gate import audit_result, workflow_guard
from policy import (
    JOBS,
    aggregate,
    assertions,
    classify,
    config_guard,
    inventory,
    pg_policy,
    required,
    validate_needs,
)
from runner import ROOT, clean_env, compare, expected, fingerprint, read_xml
from security import candidate, classify_match, history, safe_path, scan, validate_scan


class Controls(unittest.TestCase):
    def test_docs(self):
        self.assertEqual(classify(["docs/help.md"]), "MINOR")
        for path in (
            "docs/tool.py",
            "pytest.ini",
            ".github/workflows/cqa.yml",
            "uv.lock",
        ):
            self.assertEqual(classify(["docs/help.md", path]), "CRITICAL")

    def test_ui(self):
        self.assertIn("unit", required(classify(["src/sga/dashboard.py"])))

    def test_analytical(self):
        level = classify(["src/sga/technical_audit/indexability.py"])
        self.assertEqual(level, "MODERATE")
        self.assertIn("seo-regression", required(level))

    def test_sensitive(self):
        self.assertEqual(classify(["src/sga/orchestration/planner.py"]), "MAJOR")
        self.assertEqual(
            classify(["docs/help.md", "src/sga/auth/router.py"]), "CRITICAL"
        )
        self.assertTrue({"security", "postgresql"} <= required("CRITICAL"))

    def test_broken(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "tmp").mkdir()
            (root / "test_bad.py").write_text("def test_bad():\n    assert 1 == 2\n")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "no:cacheprovider",
                    "--junitxml=result.xml",
                ],
                cwd=t,
                env=clean_env(root),
                capture_output=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(result.returncode, 1)
            report = compare({}, read_xml(root / "result.xml", root))
            self.assertEqual(report["status"], "FAIL")
            self.assertEqual(report["counts"], {"failure": 1})
            self.assertEqual(
                aggregate(
                    "MINOR",
                    {**dict.fromkeys(required("MINOR"), "success"), "unit": "failure"},
                ),
                "BLOCKED",
            )

    def test_population(self):
        self.assertEqual(
            compare({"old": "passed"}, {"new": "passed"})["missing"], ["old"]
        )
        self.assertEqual(compare({}, {"new": "passed"})["status"], "PASS")
        self.assertEqual(compare({"a": "passed"}, {"a": "skipped"})["status"], "FAIL")
        self.assertNotEqual(assertions("assert x"), assertions("assert y"))

    def test_frozen(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t).resolve()
            p = root / "fixture"
            p.write_text("original")
            base = {"snapshot": {}, "benchmarks": {"fixture": fingerprint(p)}}
            p.write_text("changed")
            self.assertEqual(inventory(root, base)["benchmarks_changed"], ["fixture"])

    def test_config(self):
        cfg = (ROOT / "src/sga/config.py").read_text()
        config_guard(cfg)
        with self.assertRaises(ValueError):
            config_guard(cfg.replace("crawler_enabled", "unknown"))
        raw = (ROOT / ".github/workflows/cqa.yml").read_text()
        workflow_guard(raw)
        for changed in ("pull_request_target", "self-hosted", "write"):
            with self.assertRaises(ValueError):
                workflow_guard(
                    raw.replace(
                        {
                            "pull_request_target": "pull_request",
                            "self-hosted": "ubuntu-24.04",
                            "write": "read",
                        }[changed],
                        changed,
                    )
                )

    def test_pg(self):
        original = expected(True)
        actual = original.copy()
        actual.popitem()
        self.assertEqual(compare(original, actual)["status"], "FAIL")

    def test_required(self):
        for level in ("MINOR", "MODERATE", "MAJOR", "CRITICAL"):
            states = dict.fromkeys(JOBS, "success")
            permission = pg_policy(level)
            self.assertEqual(aggregate(level, states, permission), "PASS")
            for job in JOBS:
                for bad in ("failure", "cancelled", "unknown", "skipped", None):
                    trial = states.copy()
                    if bad is None:
                        del trial[job]
                    else:
                        trial[job] = bad
                    allowed = (
                        job == "postgresql"
                        and level in ("MINOR", "MODERATE")
                        and bad == "skipped"
                    )
                    self.assertEqual(
                        aggregate(level, trial, permission),
                        "PASS" if allowed else "BLOCKED",
                    )
                    self.assertEqual(aggregate(level, trial), "BLOCKED")
            needs = {
                job: {"result": "success", "outputs": {"validated": job + "-" + level}}
                for job in JOBS
            }
            needs["classify"] = {
                "result": "success",
                "outputs": {"level": level, "postgresql": permission},
            }
            validate_needs(level, needs)
            needs["postgresql"] = {"result": "skipped", "outputs": {}}
            if level in ("MINOR", "MODERATE"):
                validate_needs(level, needs)
            else:
                with self.assertRaises(ValueError):
                    validate_needs(level, needs)
            del needs["classify"]["outputs"]["postgresql"]
            with self.assertRaises(ValueError):
                validate_needs(level, needs)

    def test_gate_evidence(self):
        import json
        import os

        for condition in (
            "complete",
            "cancelled",
            "missing",
            "skipped",
            "failed",
            "no-proof",
        ):
            needs = {
                name: {
                    "result": "success",
                    "outputs": {"validated": name + "-CRITICAL"},
                }
                for name in required("CRITICAL")
            }
            needs["classify"] = {
                "result": "success",
                "outputs": {"level": "CRITICAL", "postgresql": "required"},
            }
            if condition == "cancelled":
                needs["unit"]["result"] = "cancelled"
            if condition == "missing":
                del needs["postgresql"]
            if condition == "skipped":
                needs["security"]["result"] = "skipped"
            if condition == "failed":
                needs["unit"]["result"] = "failure"
            if condition == "no-proof":
                needs["seo-regression"]["outputs"] = {}
            with tempfile.TemporaryDirectory() as t:
                env = {
                    "PATH": os.environ["PATH"],
                    "HOME": t,
                    "GITHUB_ACTIONS": "true",
                    "CQA_NEEDS": json.dumps(needs),
                }
                result = subprocess.run(
                    [sys.executable, "-B", "cqa/gate.py", "gate", "--out", t],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    check=False,
                    timeout=30,
                )
                self.assertEqual(result.returncode, int(condition != "complete"))
                self.assertEqual(
                    json.loads((Path(t) / "gate.json").read_text())["status"],
                    "PASS" if condition == "complete" else "FAIL",
                )

    def test_isolation(self):
        with patch.dict(
            "os.environ",
            {
                "DATABASE_URL": "fake",
                "ANTHROPIC_API_KEY": "fake",
                "GITHUB_TOKEN": "fake",
            },
        ):
            self.assertFalse(
                {"DATABASE_URL", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "PGHOST"}
                & clean_env(ROOT).keys()
            )

    def test_scan_contract(self):
        marker = "/test/probe.txt"
        hit = {
            "File": marker,
            "RuleID": "github-pat",
            "StartLine": 1,
            "EndLine": 1,
            "Commit": "",
            "Fingerprint": marker + ":github-pat:1",
        }

        def check(
            body,
            code=13,
            log=b"12:00PM INF scanned ~42 bytes in 1ms\n12:00PM WRN leaks found: 1",
        ):
            return validate_scan(
                subprocess.CompletedProcess([], code, body, log),
                {marker: "probe.txt"},
                marker,
            )

        ok = json.dumps([hit]).encode()
        check(ok)
        for body in (
            b"[",
            b"null",
            b"{}",
            b"[]",
            b"[false]",
            b'[{"a":0,"a":1}]',
            json.dumps([{**hit, "File": "/unexpected"}]).encode(),
            json.dumps([{**hit, "Fingerprint": "wrong"}]).encode(),
            json.dumps([{**hit, "StartLine": True}]).encode(),
        ):
            with self.assertRaises(ValueError):
                check(body)
        for code in (0, 1, 127):
            with self.assertRaises(ValueError):
                check(ok, code)
        for log in (b"", b"ERR truncated", b"INF scanned ~1 bytes"):
            with self.assertRaises(ValueError):
                check(ok, 13, log)

    def test_paths_and_exceptions(self):
        for name in (
            "/absolute",
            "../x",
            "a/../b",
            ".git/config",
            "src//app",
            "a\\b",
            "",
        ):
            with self.assertRaises(ValueError):
                safe_path(name)
        for name, line in (
            ("cqa/baseline.json", 414),
            ("docs/STRUCTURED_DATA_INTELLIGENCE.md", 176),
        ):
            hit = {
                "File": name,
                "RuleID": "generic-api-key",
                "StartLine": line,
                "EndLine": line,
            }
            self.assertNotEqual(classify_match(hit), "review")
            self.assertEqual(classify_match(hit, b"altered\n" * 200), "review")
            self.assertEqual(classify_match({**hit, "File": "/tmp/" + name}), "review")

    def test_missing_scanner(self):
        with (
            tempfile.TemporaryDirectory() as t,
            patch("security.subprocess.run", side_effect=FileNotFoundError),
            self.assertRaises(FileNotFoundError),
        ):
            scan(Path(t), {"file": "file"})

    def test_truncation(self):
        with (
            patch("security.git", return_value=b"src/x"),
            self.assertRaises(ValueError),
        ):
            candidate()
        with (
            patch("security.git", return_value=b"truncated"),
            self.assertRaises(ValueError),
        ):
            history(ROOT, {"commit": "tree"})

    def test_advisories(self):
        py = json.dumps(
            {"dependencies": [{"name": "fixture", "version": "1", "vulns": []}]}
        )
        npm = json.dumps(
            {
                "auditReportVersion": 2,
                "vulnerabilities": {},
                "metadata": {
                    "vulnerabilities": {"total": 0},
                    "dependencies": {"total": 1},
                },
            }
        )
        packages = [("fixture", "1")]
        audit_result(py, npm, packages)
        for case in (
            ("{}", npm, packages),
            (py, "{}", packages),
            (py, npm, []),
            (py.replace("[]", "[1]"), npm, packages),
        ):
            with self.assertRaises(ValueError):
                audit_result(*case)

    def test_unaccounted_blob(self):
        with (
            patch("security.git", return_value=b""),
            self.assertRaisesRegex(ValueError, "reachable history mismatch"),
        ):
            history(ROOT, {"commit": "tree"}, {"commit": "commit", "missing": "blob"})

    def test_unreviewed(self):
        self.assertEqual(classify_match({"File": "unknown"}), "review")


if __name__ == "__main__":
    unittest.main()
