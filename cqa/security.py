"""Local-only scan summaries. Never print matched text or credentials."""

import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from runner import ROOT, require

KNOWN = "docs/STRUCTURED_DATA_INTELLIGENCE.md"
PROSE = "9a60df9fabdb1e7c617f545077f9053c67b0691ba614d4f22f471854f356ccaa"


def git(*args):
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=ROOT, capture_output=True, check=True
    ).stdout


def classify_match(hit, content=None):
    name = hit["File"]
    rev = hit.get("Commit", "")
    if (
        name == "cqa/baseline.json"
        and hit["RuleID"] == "generic-api-key"
        and hit["StartLine"] == hit["EndLine"]
        and hit["StartLine"] in (414, 10684, 10686, 10687, 10688, 10747)
    ):
        if rev and not re.fullmatch("[a-f0-9]{40}", rev):
            return "review"
        if content is None:
            content = (
                git("show", rev + ":" + name) if rev else (ROOT / name).read_bytes()
            )
        if (
            hashlib.sha256(content).hexdigest()
            == "f9c550798c2f22ebfd157ec56974cca234f52470d38653374848fa5eb3a14b9b"
        ):
            return "verified checksum"
    if (
        name == KNOWN
        and hit["RuleID"] == "generic-api-key"
        and hit["StartLine"] == hit["EndLine"] == 176
    ):
        if rev and not re.fullmatch("[a-f0-9]{40}", rev):
            return "review"
        if content is None:
            content = (
                git("show", rev + ":" + name) if rev else (ROOT / name).read_bytes()
            )
        if hashlib.sha256(content.splitlines()[175]).hexdigest() == PROSE:
            return "reviewed prose"
    return "review"


def safe_path(name):
    require(
        isinstance(name, str)
        and name
        and not name.startswith("/")
        and "\\" not in name
        and all(part not in ("", ".", "..", ".git") for part in name.split("/"))
        and name.isprintable(),
        "unsafe scan path",
    )
    return name


def unique_keys(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def validate_scan(result, files, marker):
    require(result.returncode == 13, "scanner failure or missing control")
    hits = json.loads(result.stdout, object_pairs_hook=unique_keys)
    require(isinstance(hits, list) and hits, "malformed findings")
    lines = result.stderr.decode().splitlines()
    require(
        len(lines) == 2
        and re.fullmatch(r".* INF scanned ~[1-9]\d* bytes .*", lines[0])
        and lines[1].endswith(" WRN leaks found: " + str(len(hits))),
        "incomplete scan or scanner diagnostics",
    )
    classes = []
    seen = set()
    for hit in hits:
        require(isinstance(hit, dict), "invalid finding")
        file = hit.get("File")
        rule = hit.get("RuleID")
        line = hit.get("StartLine")
        end = hit.get("EndLine")
        require(
            isinstance(file, str)
            and file in files
            and isinstance(rule, str)
            and rule
            and type(line) is int
            and type(end) is int
            and 0 < line <= end
            and hit.get("Commit") == ""
            and hit.get("Fingerprint") == f"{file}:{rule}:{line}",
            "invalid scanner evidence",
        )
        require(hit["Fingerprint"] not in seen, "duplicate finding")
        seen.add(hit["Fingerprint"])
        if file == marker:
            require(rule == "github-pat" and line == end == 1, "unexpected control")
            continue
        classes.append(
            classify_match({**hit, "File": files[file]}, Path(file).read_bytes())
        )
    require(marker + ":github-pat:1" in seen, "missing scanner control")
    return {
        "reviewed_prose": classes.count("reviewed prose"),
        "verified_checksum": classes.count("verified checksum"),
        "needs_review": classes.count("review"),
        "inputs": len(files) - 1,
    }


def scan(tree, files):
    marker = str(tree / "probe.txt")
    require(files and marker not in files, "empty scan")
    Path(marker).write_bytes(
        b'github_token = "ghp_' + b"0123456789abcdefAB" * 2 + b'"\n'
    )
    files[marker] = "probe.txt"
    result = subprocess.run(
        [
            "gitleaks",
            "dir",
            str(tree),
            "--no-banner",
            "--no-color",
            "--redact=100",
            "--report-format=json",
            "--report-path=-",
            "--exit-code=13",
            "--ignore-gitleaks-allow",
            "--gitleaks-ignore-path",
            str(tree.parent),
        ],
        cwd=tree.parent,
        env={"HOME": str(tree.parent), "PATH": os.environ["PATH"]},
        capture_output=True,
        check=False,
        timeout=600,
    )
    return validate_scan(result, files, marker)


def put(tree, files, prefix, name, data):
    dest = tree / prefix / safe_path(name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as f:
        f.write(data)
    files[str(dest)] = name


def refs():
    rows = git("log", "--all", "HEAD", "--format=%H%x20%T").decode().splitlines()
    require(
        rows and len(rows) == int(git("rev-list", "--count", "--all", "HEAD")),
        "incomplete commit enumeration",
    )
    return dict(row.split() for row in rows)


def reachable():
    ids = git("rev-list", "--objects", "--no-object-names", "--all", "HEAD")
    lines = (
        subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "cat-file",
                "--batch-check=%(objectname) %(objecttype)",
            ],
            input=ids,
            cwd=ROOT,
            capture_output=True,
            check=True,
            timeout=120,
        )
        .stdout.decode()
        .splitlines()
    )
    objects = dict(line.split() for line in lines)
    require(
        objects
        and set(objects) == set(ids.decode().splitlines())
        and set(objects.values()) <= {"blob", "tree", "commit", "tag"},
        "incomplete reachable objects",
    )
    return objects


def history(tree, commits, reachable_objects=None):
    objects = {oid: ("commit", {"commit.txt"}) for oid in commits}
    roots = set(commits.values())
    if reachable_objects is not None:
        roots.update(
            git(
                "for-each-ref",
                "--format=%(if:equals=tree)%(objecttype)%(then)%(objectname)%(end)",
            )
            .decode()
            .split()
        )
    for root in roots:
        rows = git("ls-tree", "-rz", root)
        require(not rows or rows.endswith(b"\0"), "truncated tree")
        for row in rows.split(b"\0")[:-1]:
            header, name = row.split(b"\t", 1)
            _, kind, oid = header.decode().split()
            require(kind == "blob", "unsupported tree entry")
            objects.setdefault(oid, ("blob", set()))[1].add(safe_path(name.decode()))
    if reachable_objects is not None:
        for oid, kind in reachable_objects.items():
            if kind == "tag":
                objects[oid] = ("tag", {"tag.txt"})
        require(
            {k: v[0] for k, v in objects.items()}
            == {k: v for k, v in reachable_objects.items() if v != "tree"},
            "reachable history mismatch",
        )
    stream = io.BytesIO(
        subprocess.run(
            ["git", "--no-optional-locks", "cat-file", "--batch"],
            cwd=ROOT,
            input="".join(oid + "\n" for oid in objects).encode(),
            capture_output=True,
            check=True,
            timeout=180,
        ).stdout
    )
    files = {}
    for oid, (kind, names) in objects.items():
        actual, typ, size = stream.readline().decode().split()
        data = stream.read(int(size))
        require(
            actual == oid
            and kind == typ
            and len(data) == int(size)
            and stream.read(1) == b"\n",
            "incomplete object",
        )
        for name in names:
            put(tree, files, oid, name, data)
    require(not stream.read() and len(files) > len(commits), "incomplete history")
    return scan(tree, files) | {
        "commits": len(commits),
        "trees": len(roots),
        "blobs": sum(kind == "blob" for kind, names in objects.values()),
    }


def candidate():
    rows = git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    require(rows.endswith(b"\0"), "incomplete candidate")
    result = {}
    for name in rows.decode().split("\0")[:-1]:
        src = ROOT / safe_path(name)
        require(
            src.resolve() == src and src.is_file() and name not in result,
            "unsafe or missing candidate",
        )
        result[name] = hashlib.sha256(src.read_bytes()).digest()
    require(
        result
        and set(git("ls-files", "--cached", "-z").decode().split("\0")[:-1])
        <= result.keys(),
        "missing tracked files",
    )
    return result


def secrets():
    require(
        git("rev-parse", "--is-shallow-repository").strip() == b"false",
        "shallow history",
    )
    commits = refs()
    reachable_objects = reachable()
    proposed = candidate()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        files = {}
        for name, digest in proposed.items():
            data = (ROOT / name).read_bytes()
            require(hashlib.sha256(data).digest() == digest, "candidate changed")
            put(root / "dir", files, "source", name, data)
        current = scan(root / "dir", files)
        past = history(root / "history", commits, reachable_objects)
        require(
            commits == refs()
            and proposed == candidate()
            and reachable_objects == reachable(),
            "scan inputs changed",
        )
        return {"git": past, "dir": current}


def confidential_inventory():
    """Candidate paths only. No blob contents leave this process."""
    current = set(git("ls-files", "-z").decode().split("\0"))
    history = set(git("log", "--all", "--format=", "--name-only").decode().splitlines())
    paths = {}
    for name in sorted(history | current):
        if not name.startswith("docs/") or name.startswith("docs/architecture/"):
            continue
        low = name.lower()
        if low.endswith((".jpg", ".jpeg", ".png", ".gz", ".zip", ".pdf")):
            reason = "visual or compressed material, restricted pending review"
        elif re.search(
            r"guavatrees|tambola|competitor.*20\d\d|audit.*\.csv|retest", low
        ):
            reason = "potential site-specific analysis and recommendations"
        elif low.endswith(".json") or re.search(
            r"deployment.*20\d\d|report.*20\d\d", low
        ):
            reason = "potential operational or reporting metadata"
        else:
            continue
        paths[name] = {
            "sensitivity": reason,
            "current": name in current,
            "history": name in history,
        }
    return paths
