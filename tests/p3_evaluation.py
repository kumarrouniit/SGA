"""Study coordinator. Predictions and judgments are separate inputs."""

import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1] / "docs/architecture/SGA_SEO_V1_P3"
PIN = {
    "blind-evidence": "d6bb1d7839418ad8f9f9af108655287b65a8a0374566c05effafeeb0fa2ad562",
    "synthetic-checks": "f05f123c8e98aa3fd3e99ff09dcdea8d72beda60421c8f16c3a34f21f599478b",
    "predictions": "3a8b5b07bb539d2755547abd7ceba2ca71913198146b99d3d15a31241937df5d",
}
WEIGHTS = {"critical": 10, "major": 3, "minor": 1}


def digest(data):
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def locked(name):
    raw = (ROOT / (name + ".json")).read_bytes()
    if sha256(raw).hexdigest() != PIN[name]:
        raise ValueError("frozen artifact changed")
    return json.loads(raw)


def normalize(host, value):
    u = urlsplit(urljoin("https://" + host + "/", value))
    if u.scheme not in ("https", "http") or u.username is not None or not u.hostname:
        raise ValueError("unsafe URL")
    port = u.port or (443 if u.scheme == "https" else 80)

    def decode(m):
        ch = chr(int(m[1], 16))
        return ch if re.fullmatch("[A-Za-z0-9._~-]", ch) else m[0].upper()

    return (
        u.scheme,
        u.hostname.lower().rstrip("."),
        port,
        re.sub("%([0-9a-fA-F]{2})", decode, u.path or "/"),
        u.query,
    )


def fingerprints(case):
    host = case["host"].lower().rstrip(".")
    pages = []
    urls = set()
    for page in case["pages"]:
        u = normalize(host, page["url"])
        if u[1] != host:
            raise ValueError("unapproved property")
        urls.add(u)
        targets = []
        for href in page["canonical"]:
            dest = normalize(host, urljoin("https://" + host + page["url"], href))
            targets.append((dest[1] if dest[1] != host else "", *dest[3:]))
        pages.append(
            (
                u[3:],
                page.get("status", 200),
                sorted(targets),
                sorted(s.lower().strip() for s in page.get("meta", [])),
            )
        )
    if not pages or len(pages) > 10:
        raise ValueError("page budget")
    content = sorted(pages, key=repr)
    records = [digest(row) for row in content]
    return urls, set(records), digest(content)


def screen(cases, history):
    hosts, ids, urls, records, shapes = set(), set(), set(), set(), set()
    for group in (history, cases):
        for case in group:
            host = case["host"].lower().rstrip(".")
            u, r, s = fingerprints(case)
            if group is cases and (
                host in hosts
                or case["id"] in ids
                or urls & u
                or records & r
                or s in shapes
            ):
                raise ValueError("population overlap")
            hosts.add(host)
            ids.add(case["id"])
            urls.update(u)
            records.update(r)
            shapes.add(s)
    return {
        "properties": len(cases),
        "evidence_digest": digest(cases),
        "history_digest": digest(history),
    }


def history():
    tests = Path(__file__).parent
    population = []
    for case in json.loads((tests / "seo_holdout.json").read_text()):
        population.append(
            {
                "id": case["id"],
                "host": case["host"],
                "pages": [
                    {
                        "url": p,
                        "status": s,
                        "meta": [m] if m else [],
                        "canonical": t if isinstance(t, list) else [t],
                    }
                    for p, s, m, t in case["pages"]
                ],
            }
        )
    for i, (_, status, canonical, meta, _, _) in enumerate(
        json.loads((tests / "investigation_holdout.json").read_text())
    ):
        population.append(
            {
                "id": f"prior{i}",
                "host": "guavatrees.com",
                "pages": [
                    {
                        "url": "/store/",
                        "status": status,
                        "canonical": [canonical],
                        "meta": meta,
                    }
                ],
            }
        )
    for path in (
        "/",
        "/hub",
        "/archive",
        "/alpha",
        "/beta",
        "/gamma",
        "/gone",
        "/low",
        "/folder/ok",
        "/b",
        "/lost",
    ):
        population.append(
            {
                "id": "dev" + path,
                "host": "guavatrees.com",
                "pages": [{"url": path, "canonical": [path]}],
            }
        )
    return population


def freeze(folder, name, data, prior=None):
    """Create a new record. Corrections must hash-link a preserved parent."""
    if not re.fullmatch("[a-zA-Z0-9_-]+", name):
        raise ValueError("unsafe record")
    parent = None
    if prior:
        path, expected = prior
        parent = sha256(path.read_bytes()).hexdigest()
        if parent != expected:
            raise ValueError("parent drift")
    path = folder / (name + ".json")
    with path.open("x") as stream:
        json.dump(
            {"version": 1, "parent": parent, "data": data}, stream, sort_keys=True
        )
    return path, sha256(path.read_bytes()).hexdigest()


def indexed(rows):
    result = {item["id"]: item for item in rows}
    if len(result) != len(rows):
        raise ValueError("duplicate case")
    return result


def ratio(n, d):
    return {"n": n, "d": d, "rate": n / d if d else None}


def score():
    cases = locked("blind-evidence")
    checks = indexed(locked("synthetic-checks"))
    predictions = indexed(locked("predictions"))
    if checks.keys() != predictions.keys() or checks.keys() != indexed(cases).keys():
        raise ValueError("identity mismatch")
    counts = Counter()
    errors = []
    table = []
    for key, ref in checks.items():
        prediction = predictions[key]
        row = prediction["findings"][0]
        actual = {
            "state": row["indexability"],
            "type": row["target"].split(" / ")[0].split(" via ")[0],
            "partial": prediction["coverage"] == "partial",
        }
        table.append({"id": key, "expected": ref, "actual": actual})
        for k, v in actual.items():
            counts[k] += ref[k] == v
            if ref[k] != v:
                errors.append(
                    {
                        "id": key,
                        "field": k,
                        "grade": "critical"
                        if k == "partial"
                        and not v
                        or k == "state"
                        and v == "technically indexable"
                        else "major",
                    }
                )
        counts["needed"] += ref["partial"]
        counts["withheld"] += ref["partial"] and actual["partial"]
        counts["excess"] += actual["partial"] and not ref["partial"]
    return {
        "screen": screen(cases, history()),
        "population": "synthetic v1",
        "metrics": {
            k: ratio(counts[k], len(cases)) for k in ("state", "type", "partial")
        }
        | {
            "appropriate_withholding": ratio(counts["withheld"], counts["needed"]),
            "excess_abstention": ratio(counts["excess"], len(cases) - counts["needed"]),
        },
        "errors": errors,
        "severity_points": sum(WEIGHTS[x["grade"]] for x in errors),
        "cases": table,
        "professional": "NOT VERIFIED",
        "professional_metrics": agreement([], []),
    }


def agreement(left, right):
    a, b = indexed(left), indexed(right)
    if a.keys() != b.keys():
        raise ValueError("missing decisions")
    n = len(a)
    metrics = {"exact": ratio(sum(a[k] == b[k] for k in a), n)}
    for field in ("severity", "priority", "critical", "unsupported", "abstain"):
        metrics[field + "_disagreements"] = ratio(
            sum(a[k][field] != b[k][field] for k in a), n
        )
    return metrics


def intake(
    folder, dataset_id, version, origin, authorization, cases, prior_populations
):
    """Coordinator-only intake. Approval and redaction must be checked externally."""
    if (
        origin not in ("synthetic", "authorized_deidentified")
        or not authorization.strip()
        or type(version) is not int
        or version < 1
        or not cases
    ):
        raise ValueError("provenance")
    inventory = screen(cases, [*history(), *prior_populations])
    return freeze(
        folder,
        f"{dataset_id}-v{version}",
        {
            **inventory,
            "id": dataset_id,
            "version": version,
            "origin": origin,
            "authorization_record": authorization,
            "cases": cases,
        },
    )


def read_lock(lock):
    path, pin = lock
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("freeze violation")
    return json.loads(raw)["data"]


def seal_submission(folder, dataset, slot, reviewer, credentials_ref, grades):
    if slot not in ("A", "B") or not reviewer.strip() or not credentials_ref.strip():
        raise ValueError("reviewer metadata")
    inventory = read_lock(dataset)
    if indexed(grades).keys() != indexed(inventory["cases"]).keys():
        raise ValueError("incomplete judgments")
    for g in grades:
        if (
            g["severity"] not in ("high", "medium", "info")
            or type(g["priority"]) is not int
            or g["priority"] not in range(5)
            or any(
                type(g[k]) is not bool for k in ("critical", "unsupported", "abstain")
            )
            or not g["evidence"]
            or not g["rationale"].strip()
            or not g["state"]
            or not g["canonical"]
        ):
            raise ValueError("incomplete grade")
    return freeze(
        folder,
        "reference-" + slot,
        {
            "dataset": dataset[1],
            "reviewer": reviewer,
            "qualification": credentials_ref,
            "grades": grades,
        },
    )


def compare_locked(dataset, first, second):
    panel = [read_lock(first), read_lock(second)]
    if len({p["reviewer"].strip().casefold() for p in panel}) != 2 or any(
        p["dataset"] != dataset[1] for p in panel
    ):
        raise ValueError("review independence or population")
    ids = indexed(read_lock(dataset)["cases"])
    keys = (
        "id",
        "severity",
        "priority",
        "critical",
        "unsupported",
        "abstain",
        "state",
        "canonical",
    )
    a, b = ([{k: r[k] for k in keys} for r in p["grades"]] for p in panel)
    left, right = indexed(a), indexed(b)
    if left.keys() != ids.keys() or right.keys() != ids.keys():
        raise ValueError("coverage")
    result = agreement(a, b)
    result["disagreements_by_severity"] = dict(
        Counter(
            v["severity"]
            for k, v in left.items()
            if v["severity"] != right[k]["severity"]
        )
    )
    result["requires_adjudication"] = [
        k
        for k in ids
        if left[k] != right[k] or left[k]["critical"] or right[k]["critical"]
    ]
    return result


def seal_adjudication(folder, dataset, first, second, adjudicator, rulings):
    comparison = compare_locked(dataset, first, second)
    if not adjudicator.strip() or adjudicator.strip().casefold() in {
        read_lock(v)["reviewer"].strip().casefold() for v in (first, second)
    }:
        raise ValueError("adjudicator independence")
    if set(comparison["requires_adjudication"]) != set(indexed(rulings)) or any(
        not v["reason"].strip() or not v["evidence"] or not v["decision"]
        for v in rulings
    ):
        raise ValueError("unresolved cases")
    return freeze(
        folder,
        "adjudication",
        {
            "dataset": dataset[1],
            "references": [first[1], second[1]],
            "adjudicator": adjudicator,
            "rulings": rulings,
            "comparison": comparison,
        },
    )
