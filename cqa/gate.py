"""Run one CQA check, retaining private structured evidence even on failure."""

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from policy import (
    JOBS,
    changes,
    classify,
    config_guard,
    inventory,
    pg_policy,
    required,
    review_delta,
    validate_needs,
)
from runner import BASE, ROOT, CheckFailed, execute, fingerprint, require
from security import git, secrets, unique_keys


def call(*cmd, cwd=ROOT):
    result = subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, timeout=600)
    require(result.returncode == 0, "check failed: " + Path(cmd[0]).name + " " + cmd[1])
    return result.stdout


def workflow_guard(raw):
    import yaml

    try:
        w = yaml.load(raw, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        raise CheckFailed("malformed workflow YAML") from None
    require(
        w["permissions"] == {"contents": "read"}
        and w["on"]
        == {
            "pull_request": {"branches": ["main"]},
            "push": {"branches": ["codex/cqa-001"]},
            "workflow_dispatch": "",
        },
        "unsafe workflow",
    )
    jobs = w["jobs"]
    require(set(jobs) == set(JOBS) | {"classify", "gate"}, "missing job")
    require(
        set(jobs["gate"]["needs"]) == set(jobs) - {"gate"}
        and jobs["gate"]["if"] == "${{ always() }}"
        and jobs["postgresql"]["if"]
        == "needs.classify.outputs.postgresql != 'skip-allowed'"
        and jobs["classify"]["outputs"]
        == {
            "level": "${{ steps.risk.outputs.level }}",
            "postgresql": "${{ steps.risk.outputs.postgresql }}",
        }
        and jobs["gate"]["env"] == {"CQA_NEEDS": "${{ toJSON(needs) }}"},
        "gate dependencies",
    )
    for key, j in jobs.items():
        if key in JOBS:
            require(
                j["needs"] == "classify"
                and j["outputs"]
                == {"validated": "${{ steps.risk.outputs.validated }}"},
                "missing job evidence",
            )
            require(
                ("--audit" in j["steps"][-1]["run"]) == (key == "security"),
                "dependency audit policy",
            )
        require(
            j["name"] == "cqa-" + key
            and j["runs-on"] in ("ubuntu-24.04", "macos-15")
            and not {"permissions", "continue-on-error", "environment"} & j.keys(),
            "unsafe job",
        )
        for step in j["steps"]:
            require(
                "continue-on-error" not in step and "${{" not in step.get("run", ""),
                "unsafe step",
            )
            if "uses" in step:
                require(
                    step["uses"] in ("actions/checkout@v7", "actions/setup-python@v7"),
                    "unknown action",
                )
                if "checkout" in step["uses"]:
                    require(
                        step["with"]
                        == {"persist-credentials": "false", "fetch-depth": "0"},
                        "checkout policy",
                    )
        require("cqa/gate.py " + key + " " in j["steps"][-1]["run"], "missing check")
    require(
        "secrets." not in raw.lower() and "|| true" not in raw,
        "unsafe workflow content",
    )


def static(d, base):
    d["delta"] = review_delta(base)
    if base and git("ls-tree", base, "--", "cqa/baseline.json"):
        import hashlib

        old = hashlib.sha256(git("show", base + ":cqa/baseline.json")).hexdigest()
        new = fingerprint(ROOT / "cqa/baseline.json")
        if old != new:
            record = json.loads((ROOT / "cqa/baseline-review.json").read_text())
            require(
                record["previous"] == old
                and record["next"] == new
                and record["reason"].strip()
                and record["affected"],
                "baseline migration review required",
            )
    config_guard((ROOT / "src/sga/config.py").read_bytes())
    workflow_guard((ROOT / ".github/workflows/cqa.yml").read_text())
    targets = ["src", "tests", "scripts", "migrations", "cqa"]
    for t in targets:
        for p in (ROOT / t).rglob("*.py"):
            compile(p.read_bytes(), str(p), "exec")
    ruff = str(Path(sys.executable).parent / "ruff")
    call(ruff, "check", "--no-cache", *targets)
    debt = [
        p
        for p, v in BASE["format_debt"].items()
        if (ROOT / p).is_file() and fingerprint(ROOT / p) == v
    ]
    d["format_exceptions"] = len(debt)
    call(
        ruff,
        "format",
        "--check",
        "--no-cache",
        *[f"--exclude={p}" for p in debt],
        *targets,
    )
    call("uv", "lock", "--offline", "--no-cache", "--check")
    call("uv", "pip", "check", "--offline", "--no-cache", "--python", sys.executable)
    call(sys.executable, "-B", "cqa/checks.py")
    d["controls"] = "PASS"


def audit_result(python, npm, installed):
    import re

    def normalize(name):
        return re.sub("[-_.]+", "-", name).lower()

    py = json.loads(python, object_pairs_hook=unique_keys)
    js = json.loads(npm, object_pairs_hook=unique_keys)
    require(
        isinstance(py, dict)
        and isinstance(js, dict)
        and "error" not in py
        and "error" not in js,
        "audit error",
    )
    deps = py.get("dependencies")
    require(
        isinstance(deps, list)
        and deps
        and all(
            isinstance(pkg, dict)
            and pkg.get("vulns") == []
            and "skip_reason" not in pkg
            and isinstance(pkg.get("name"), str)
            and isinstance(pkg.get("version"), str)
            for pkg in deps
        ),
        "incomplete python advisory results",
    )
    require(
        {(normalize(pkg["name"]), pkg["version"]) for pkg in deps}
        == {(normalize(n), v) for n, v in installed},
        "incomplete dependency coverage",
    )
    meta = js.get("metadata", {})
    require(
        js.get("auditReportVersion") == 2
        and js.get("vulnerabilities") == {}
        and meta["vulnerabilities"]["total"] == 0
        and meta["dependencies"]["total"] > 0,
        "invalid npm advisory results",
    )


def audit():
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_bytes(
            call(
                "uv",
                "export",
                "--frozen",
                "--no-emit-project",
                "--format",
                "requirements.txt",
            )
        )
        python = call(
            "uvx",
            "--from",
            "pip-audit==2.10.0",
            "pip-audit",
            "--format=json",
            "--strict",
            "--disable-pip",
            "--require-hashes",
            "-r",
            str(req),
            cwd=tmp,
        )
        npm = call(
            "npm",
            "audit",
            "--json",
            "--ignore-scripts",
            "--package-lock-only",
            cwd=ROOT / ".tools/lighthouse",
        )

        from importlib.metadata import distributions

        audit_result(
            python,
            npm,
            [(pkg.name, pkg.version) for pkg in distributions() if pkg.name != "sga"],
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=[*JOBS, "classify", "gate"])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--audit", action="store_true")
    a = parser.parse_args()
    os.umask(0o077)
    a.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    start = time.monotonic()
    job = a.job
    base = os.getenv("CQA_BASE") or None
    if base == "0" * 40:
        base = None
    d = {
        "job": job,
        "commit": git("rev-parse", "HEAD").decode().strip(),
        "branch": os.getenv("GITHUB_REF_NAME")
        or git("branch", "--show-current").decode().strip(),
        "run": os.getenv("GITHUB_RUN_ID", "local"),
        "python": platform.python_version(),
        "lock": fingerprint(ROOT / "uv.lock"),
        "baseline": fingerprint(ROOT / "cqa/baseline.json"),
        "status": "FAIL",
        "security": "NOT EXECUTED",
        "postgresql": "NOT EXECUTED",
        "benchmark": "NOT EXECUTED",
    }
    import hashlib

    d["branch"] = "sha256-" + hashlib.sha256(d["branch"].encode()).hexdigest()
    if not d["run"].isdigit():
        d["run"] = "local"
    try:
        level = (
            "CRITICAL"
            if os.getenv("GITHUB_ACTIONS") and not base
            else classify(changes(base))
        )
        d.update(level=level, selected=sorted(required(level)))
        if job == "gate":
            needs = json.loads(os.environ["CQA_NEEDS"])
            states = validate_needs(level, needs)
            d["jobs"] = states
            d["benchmark"] = "PASS"
            d["security"] = "PASS"
            d["postgresql"] = (
                "PASS" if states.get("postgresql") == "success" else "NOT EXECUTED"
            )
        elif job == "classify":
            if os.getenv("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                    print("level=" + level, file=f)
                    print("postgresql=" + pg_policy(level), file=f)
        else:
            d["inventory"] = inventory()
            d["benchmark"] = "FAIL" if d["inventory"]["benchmarks_changed"] else "PASS"
            if job == "static":
                static(d, base)
            require(not any(d["inventory"].values()), "protected input drift")
            if job == "security":
                config_guard((ROOT / "src/sga/config.py").read_bytes())
                execute("threats", d)
                d["scan"] = secrets()
                d["audit"] = "NOT EXECUTED"
                if a.audit:
                    d["audit"] = "FAIL"
                    audit()
                    d["audit"] = "PASS"
                require(
                    not any(x["needs_review"] for x in d["scan"].values()),
                    "unreviewed scanner findings",
                )
                require(a.audit, "dependency audit pending")
                d["security"] = "PASS"
            elif job != "static":
                execute(job, d)
                if job == "postgresql":
                    d["postgresql"] = "PASS"
        if job in JOBS and os.getenv("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                print("validated=" + job + "-" + level, file=f)
        d["status"] = "PASS"
    except (
        ValueError,
        TypeError,
        RuntimeError,
        OSError,
        KeyError,
        subprocess.SubprocessError,
    ) as e:
        d["error"] = str(e) if isinstance(e, CheckFailed) else type(e).__name__
        d["status"] = "BLOCKED" if d["error"] == "dependency audit pending" else "FAIL"
        if job in ("security", "postgresql"):
            d[job] = d["status"]
    if job in ("unit", "security", "postgresql", "seo-regression"):
        d.setdefault("not_executed", 185 if job == "postgresql" else 1701)
        counts = d.setdefault("counts", {})
        for key in ("passed", "failure", "error", "skipped"):
            counts.setdefault(key, 0)
    d["seconds"] = round(time.monotonic() - start, 3)

    summary = {
        k: v
        for k, v in d.items()
        if k
        not in (
            "identities",
            "branch",
            "inventory",
            "delta",
            "missing",
            "changed",
            "unexpected_skips",
            "failed",
            "new",
        )
    }
    for k in ("missing", "changed", "unexpected_skips", "failed", "new"):
        summary[k] = len(d.get(k, []))
    if "delta" in d:
        summary["assertion_files_changed"] = len(d["delta"]["assertion_files"])
        summary["rename_candidates"] = d["delta"]["rename_candidates"]
    if "inventory" in d:
        summary["inventory_drift"] = {k: len(v) for k, v in d["inventory"].items()}
    for key in ("inventory", "delta"):
        d.pop(key, None)
    with (a.out / (job + ".json")).open("x") as f:
        json.dump(summary | d, f, sort_keys=True)
    message = (
        "### cqa-"
        + job
        + " "
        + d["status"]
        + "\n\n```json\n"
        + json.dumps(summary, indent=2)
        + "\n```\n"
    )
    (a.out / (job + ".md")).write_text(message)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(message)
    print(job, d["status"], d.get("counts"), d.get("error", ""))
    return int(d["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
