"""Private test execution, with environment and population checks."""

import collections
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "cqa/baseline.json").read_text())
HISTORICAL = "orchestration_persistence orchestration_execution offline_graph verification_ledger hardening_dag revision_chains replacement_closure supersession orchestration_interface boundary_h1 database_postgres"
PG_GROUPS = [
    HISTORICAL.split(),
    ["investigation"],
    ["investigation_recovery"],
    ["p3_process"],
]
FAST = [
    "api",
    "auth",
    "crawler",
    "technical_audit",
    "claim_reliability",
    "orchestration_registry",
    "p3_decisions",
]
THREATS = [
    "auth",
    "auth_cache_middleware",
    "orchestration_controls",
    "orchestration_planning_security",
    "investigation_calibration",
    "p3_decisions",
]


class CheckFailed(ValueError):
    """Only constant or controlled diagnostics may cross the reporting boundary."""


def require(condition, reason):
    if not condition:
        raise CheckFailed(reason)


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized(s, root):
    s = s.replace(str(root), "TESTROOT").replace(str(Path.home()), "/Users/LOCAL_USER")
    s = re.sub(
        r"(?i)guav[a-zA-ZÀ-ÿ]*trees|playtambola|xn--guavtrees-9za", "fixture-site", s
    )
    s = re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+", "fixture@example.invalid", s)
    s = re.sub(r"://[^/\s<>@]+@", "://fixture@", s)
    return re.sub(r'postgresql://[^"\s<>]*', "DB_FIXTURE", s, flags=re.IGNORECASE)


def read_xml(path, root):
    result = {}
    for case in ET.parse(path).iter("testcase"):
        name = normalized(case.get("classname") + "::" + case.get("name"), root)
        key = hashlib.sha256(name.encode()).hexdigest()
        require(key not in result, "duplicate identity")
        result[key] = next(
            (k for k in ("failure", "error", "skipped") if case.find(k) is not None),
            "passed",
        )
    require(result, "no tests executed")
    return result


def compare(expected, actual, partial=False):
    missing = set() if partial else expected.keys() - actual.keys()
    skipped = {
        k for k, v in actual.items() if v == "skipped" and expected.get(k) != "skipped"
    }
    changed = {k for k in actual.keys() & expected.keys() if actual[k] != expected[k]}
    bad = {k for k, v in actual.items() if v not in ("passed", "skipped")}
    return {
        "status": "FAIL"
        if missing or changed or skipped or bad or not actual
        else "PASS",
        "missing": sorted(missing),
        "unexpected_skips": sorted(skipped),
        "changed": sorted(changed),
        "new": sorted(actual.keys() - expected.keys()),
        "failed": sorted(bad),
        "counts": dict(collections.Counter(actual.values())),
        "not_executed": len(expected.keys() - actual.keys()),
        "identities": actual,
    }


def expected(pg=False):
    table = {r[0]: r[2 if pg else 1] for r in BASE["rows"] if not pg or r[2]}
    require(len(table) == (185 if pg else 1701), "baseline incomplete")
    return table


def clean_env(root):
    return {
        "HOME": str(root / "home"),
        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        "TMPDIR": str(root / "tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(str(root / "repo" / s) for s in ("src", "tests")),
        "SGA_COORDINATION_LOCK_FILE": str(root / "isolated.lock"),
    }


def copy_inputs(root):
    for directory in ("home", "socket", "repo", "tmp", "results"):
        (root / directory).mkdir(mode=0o700)
    files = set(BASE["files"])
    for name in ("tests", "src", "migrations", "scripts"):
        for p in (ROOT / name).rglob("*"):
            if p.is_file() and p.suffix in (
                ".py",
                ".json",
                ".tsv",
                ".toml",
                ".txt",
                ".html",
                ".css",
                ".js",
                ".csv",
            ):
                files.add(str(p.relative_to(ROOT)))
    for name in files:
        p = ROOT / name
        require(
            not Path(name).is_absolute()
            and ".." not in Path(name).parts
            and p.resolve() == p
            and p.name != ".env"
            and p.is_file(),
            "invalid or missing input",
        )
        dest = root / "repo" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)


@contextlib.contextmanager
def cluster(root, env):
    require(
        root.parent == Path("/private/tmp")
        and root.name.startswith("SGA005G-H-")
        and root.stat().st_mode & 0o077 == 0
        and root.resolve() == root,
        "unsafe postgres root",
    )
    socket = str(root / "socket")
    data = str(root / "data")

    def run(*args):
        return subprocess.run(
            args,
            env={
                **env,
                "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
            },
            cwd=root,
            capture_output=True,
            check=True,
            timeout=120,
            text=True,
        ).stdout

    require(" 17." in run("initdb", "--version"), "PostgreSQL 17 required")
    run(
        "initdb",
        "-D",
        data,
        "-U",
        "synthetic",
        "--auth-local=trust",
        "--auth-host=reject",
        "--no-locale",
        "-E",
        "UTF8",
    )
    try:
        run(
            "pg_ctl",
            "-D",
            data,
            "-l",
            str(root / "server.log"),
            "-o",
            f"-h '' -k {socket} -p 59591",
            "-w",
            "start",
        )
        run("createdb", "-h", socket, "-p", "59591", "-U", "synthetic", "sga_test_g")
        env.update(
            PGHOST=socket,
            PGPORT="59591",
            PGDATABASE="sga_test_g",
            PGUSER="synthetic",
            SGA_G_PRIVATE="1",
            SGA_TEST_DATABASE_DISPOSABLE="1",
            SGA_TEST_DATABASE_URL=f"postgresql+psycopg://synthetic@/sga_test_g?host={socket}&port=59591",
        )
        yield run
    finally:
        if (root / "data/postmaster.pid").exists():
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


def database_evidence(root, run):
    def query(sql):
        return run("psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c", sql).strip()

    require(
        query("select version_num from alembic_version") == "0010_verification",
        "migration drift",
    )
    records = query("""select n,offt,count(distinct workflow),count(*) filter(where kind like 'api_init_%')
    from (values (2301),(2100),(2302),(716),(1320)) v(n) cross join (values (0),(1000000)) o(offt)
    left join sg_event on tenant=lpad(to_hex(n+200000+offt),32,'0')::uuid group by n,offt""")
    require(
        set(records.splitlines())
        == {
            f"{n}|{offset}|{size}|{size if offset else 0}"
            for n, size in [(2301, 1), (2100, 1), (2302, 1), (716, 1), (1320, 2)]
            for offset in (0, 1000000)
        },
        "namespace collision",
    )
    samples = json.loads((root / "results/p3profile.json").read_text())
    chain = json.loads((root / "results/h1_chain.json").read_text())["trace"][-1]
    require(
        len(samples) == 5
        and all(s["transitions"] <= 128 for s in samples)
        and chain[2] <= 128,
        "missing profile or budget overrun",
    )
    return {
        "migration": "0010_verification",
        "collision_checks": 5,
        "chain_sql": chain[4],
        "chain_transitions": chain[2],
        "serial": [[s["seconds"], s["sql"], s["transitions"]] for s in samples],
        "serial_sql_delta": [s["sql"] - 698 for s in samples],
        "chain_sql_delta": chain[4] - 9413,
        "baseline_sql": [698, 9413],
        "baseline_transitions": [13, 121],
    }


def execute(group, report, extra=()):
    pg = group == "postgresql"
    old = os.umask(0o077)
    root = Path(
        tempfile.mkdtemp(prefix="SGA005G-H-CQA-", dir="/private/tmp" if pg else None)
    ).resolve()
    try:
        copy_inputs(root)
        env = clean_env(root)
        groups = (
            PG_GROUPS
            if pg
            else [FAST if group == "unit" else THREATS if group == "threats" else []]
        )
        actual = {}
        report["batches"] = []
        with cluster(root, env) if pg else contextlib.nullcontext() as run:
            for i, modules in enumerate(groups):
                paths = ["tests/test_" + m + ".py" for m in modules]
                if group == "unit":
                    paths = sorted(set(paths) | set(extra))
                if group == "unit":
                    discovery = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "pytest",
                            "--collect-only",
                            "-q",
                            "-p",
                            "no:cacheprovider",
                        ],
                        env=env,
                        cwd=root / "repo",
                        capture_output=True,
                        timeout=600,
                        check=False,
                    )
                    require(discovery.returncode == 0, "test discovery failed")
                    discovered = sum(
                        line.startswith(b"tests/") and b"::" in line
                        for line in discovery.stdout.splitlines()
                    )
                    report["discovered"] = discovered
                    require(
                        discovered >= len(expected()), "historical collection shrank"
                    )
                xml = root / "results" / f"cqa-{i}.xml"
                started = time.monotonic()
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "-q",
                        "--tb=no",
                        "-p",
                        "no:cacheprovider",
                        *paths,
                        "--junitxml=" + str(xml),
                    ],
                    env=env,
                    cwd=root / "repo",
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5400,
                    check=False,
                )
                batch = read_xml(xml, root)
                require(not actual.keys() & batch.keys(), "duplicate batches")
                actual.update(batch)
                report["batches"].append(
                    {
                        "modules": modules or ["all"],
                        "count": len(batch),
                        "seconds": round(time.monotonic() - started, 3),
                        "exit": result.returncode,
                    }
                )
                report.update(
                    compare(expected(pg), actual, group in ("unit", "threats"))
                )
                require(result.returncode == 0, "pytest failed")
            require(report["status"] == "PASS", "unapproved identity drift")
            if pg:
                report["database"] = database_evidence(root, run)
    finally:
        os.umask(old)
        if not (root / "data/postmaster.pid").exists():
            shutil.rmtree(root)
