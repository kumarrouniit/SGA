"""Risk is the maximum impact of any changed surface, including both sides of moves."""

import ast
import hashlib
import json
import re

from runner import BASE, ROOT, fingerprint, require
from security import git

LEVELS = ("MINOR", "MODERATE", "MAJOR", "CRITICAL")
JOBS = ("static", "unit", "security", "seo-regression", "postgresql")
SENSITIVE = re.compile(
    r"auth|credential|secret|permission|session|budget|billing|financial|resource|ledger|interface|accounting|token|payment|provider|publish|outreach|deploy|production|boundary|control_models|execution|config|\.env|middleware|\.github|gitleaks|security|handoff|settings|search_console|integration\.py|/api\.py|/main\.py|/llm/|\.lock$|lock\.json|\.tools/|\.git|pyproject|pytest\.ini|conftest|^cqa/|^\.python|docker|\.sh$|\.ya?ml$|\.toml$"
)
MAJOR = re.compile(
    r"orchestration|orchestrator|agents?/|persistence|database|migrations?|workflow|evidence|verific|claim|recovery|concurren|schema|fixture|crawler|specialists|process_coordination|engine\.py|/registry|/history|^scripts/|^tests/"
)
MINOR_CODE = {
    "src/sga/web/dashboard.css",
    "src/sga/web/index.html",
    "src/sga/dashboard.py",
}
SANDBOX_DEFAULTS = {
    "dataforseo_paid_requests_enabled": False,
    "crawler_enabled": False,
    "auth_cookie_secure": True,
    "auth_allow_insecure_dev": False,
}


def impact(path):
    p = path.lower()
    if SENSITIVE.search(p) or p.startswith((".", "infra/")):
        return 3
    if p.startswith("docs/") and not p.endswith((".md", ".rst", ".txt")):
        return 3
    if MAJOR.search(p) or re.search(
        r"/(shared|common|core|utils|errors|observability|report_storage|automatic_sources)(/|\.py)",
        p,
    ):
        return 2
    if (p.startswith("docs/") or p == "readme.md") and p.endswith(
        (".md", ".rst", ".txt")
    ):
        return 0

    if p in MINOR_CODE:
        return 0
    if p.startswith("src/sga/") and p.endswith(".py") and not p.endswith("__init__.py"):
        return 1
    return 2


def classify(paths):
    return LEVELS[max((impact(p) for p in paths), default=3)]


def changes(base):
    if base:
        require(bool(re.fullmatch("[0-9a-f]{40}", base)), "invalid comparison SHA")
        return set(
            git("diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--")
            .decode()
            .split("\0")
        ) - {""}
    return set(
        (
            git("diff", "--no-renames", "--name-only", "-z", "HEAD", "--")
            + git("ls-files", "--others", "--exclude-standard", "-z")
        )
        .decode()
        .split("\0")
    ) - {""}


def required(level):
    require(level in LEVELS, "unknown level")
    # Full discovery also runs on small changes to keep baseline skip enforcement universal.
    return set(JOBS if level in ("MAJOR", "CRITICAL") else JOBS[:-1])


def pg_policy(level):
    return "required" if "postgresql" in required(level) else "skip-allowed"


def aggregate(level, results, permission=None):
    if set(results) != set(JOBS) or permission != pg_policy(level):
        return "BLOCKED"
    for job, state in results.items():
        if state == "skipped" and job == "postgresql" and permission == "skip-allowed":
            continue
        if state != "success":
            return "BLOCKED"
    return "PASS"


def validate_needs(level, needs):
    require(
        isinstance(needs, dict) and set(needs) == {"classify", *JOBS},
        "incomplete job population",
    )
    classifier = needs["classify"]
    require(
        isinstance(classifier, dict)
        and classifier.get("result") == "success"
        and classifier.get("outputs")
        == {"level": level, "postgresql": pg_policy(level)},
        "classifier evidence mismatch",
    )
    require(all(isinstance(needs[k], dict) for k in JOBS), "malformed jobs")
    states = {k: needs[k].get("result") for k in JOBS}
    require(
        aggregate(level, states, classifier["outputs"]["postgresql"]) == "PASS",
        "required checks missing or failed",
    )
    for k, state in states.items():
        proof = needs[k].get("outputs", {})
        require(
            proof == ({"validated": k + "-" + level} if state == "success" else {}),
            "missing validation evidence",
        )
    return states


def config_guard(source):
    tree = ast.parse(source)
    classes = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings"
    ]
    require(len(classes) == 1, "settings class")
    fields = {
        n.target.id: n.value
        for n in classes[0].body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    }
    for key, value in SANDBOX_DEFAULTS.items():
        actual = fields.get(key)
        require(
            isinstance(actual, ast.Constant) and actual.value is value,
            "sensitive default drift",
        )


def inventory(root=ROOT, base=BASE):
    missing = []
    changed = []
    for name, expected in base["snapshot"].items():
        p = root / name
        if not p.is_file() or p.resolve() != p:
            missing.append(name)
        elif fingerprint(p) != expected:
            changed.append(name)
    benchmarks = [
        name
        for name, sha in base["benchmarks"].items()
        if not (root / name).is_file() or fingerprint(root / name) != sha
    ]
    return {"missing": missing, "changed": changed, "benchmarks_changed": benchmarks}


def assertions(source):
    tree = ast.parse(source)
    return hashlib.sha256(
        json.dumps(
            [ast.dump(n) for n in ast.walk(tree) if isinstance(n, ast.Assert)]
        ).encode()
    ).hexdigest()


def review_delta(base):
    if not base:
        base = git("rev-parse", "HEAD").decode().strip()
    paths = (
        changes(base)
        if base != git("rev-parse", "HEAD").decode().strip()
        else changes(None)
    )
    assertion_changes = []
    for p in sorted(paths):
        if p.startswith("tests/") and p.endswith(".py"):
            before = git("ls-tree", "--name-only", base, "--", p)
            if (
                before
                and (ROOT / p).exists()
                and assertions(git("show", base + ":" + p))
                != assertions((ROOT / p).read_bytes())
            ):
                assertion_changes.append(p)
    renamed = git(
        "diff", "--name-status", "--find-renames", "-z", base, "--", "tests/"
    ).split(b"\0")
    return {
        "assertion_files": assertion_changes,
        "rename_candidates": sum(bool(re.fullmatch(b"R[0-9]+", n)) for n in renamed),
    }
