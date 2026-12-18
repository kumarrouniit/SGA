"""Offline scoring. No analyst imports and no reference generation."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

HASHES = {
    "holdout": "fb395c9c2bd8de9f715235673e26c6fa464fd5de76d5905a769bae2c398e23df",
    "reference": "3fc046ca6e5d5529e477beed88d36b7a673c7886925088bd10fd13e68e4c4750",
}
FIELDS = ("state", "canonical", "severity", "priority", "abstain", "refs")


def frozen(name):
    raw = Path(__file__).with_name("seo_" + name + ".json").read_bytes()
    if sha256(raw).hexdigest() != HASHES[name]:
        raise ValueError("frozen population changed")
    return json.loads(raw)


def distinct(*groups):
    ids, hosts, content = set(), set(), set()
    for group in groups:
        for item in group:
            host = item["host"].casefold().rstrip(".")
            key = json.dumps(
                {k: v for k, v in item.items() if k not in {"host", "id"}},
                sort_keys=True,
            )
            if item["id"] in ids or host in hosts or key in content:
                raise ValueError("population overlap")
            ids.add(item["id"])
            hosts.add(host)
            content.add(key)


def indexed(items):
    result = {}
    for item in items:
        if item["id"] in result or set(item) != {"id", *FIELDS}:
            raise ValueError("duplicate or incomplete judgment")
        if (
            item["state"]
            not in {"eligible", "restricted", "excluded", "insufficient", "conflicting"}
            or item["canonical"]
            not in {"self", "cross", "cycle", "chain", "conflict", "unobserved"}
            or item["severity"] not in {"info", "medium", "high"}
            or type(item["priority"]) is not int
            or item["priority"] not in range(4)
            or type(item["abstain"]) is not bool
            or not isinstance(item["refs"], list)
            or not item["refs"]
            or len(set(item["refs"])) != len(item["refs"])
        ):
            raise ValueError("invalid judgment")
        result[item["id"]] = dict(item, refs=sorted(item["refs"]))
    return result


def adjudicate(first, second, decisions):
    """Accept two locked label batches and explicit, reasoned tie breaks."""
    a, b = indexed(first), indexed(second)
    if a.keys() != b.keys() or a.keys() != {item["id"] for item in frozen("holdout")}:
        raise ValueError("incomplete review")
    disagreements = {key for key in a if a[key] != b[key]}
    if set(decisions) != disagreements:
        raise ValueError("pending or extraneous adjudication")
    for key, value in decisions.items():
        if not value["rationale"].strip() or value["judgment"]["id"] != key:
            raise ValueError("unattributed decision")
        a.update(indexed([value["judgment"]]))
    return list(a.values())


def ratio(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d else None}


def score(expected, actual):
    gold, pred = indexed(expected), indexed(actual)
    if gold.keys() != pred.keys():
        raise ValueError("coverage mismatch")
    matrices = defaultdict(lambda: defaultdict(Counter))
    count = Counter()
    errors = []
    for key, g in gold.items():
        p = pred[key]
        for field in ("state", "canonical", "priority", "severity", "abstain"):
            matrices[field][str(g[field])][str(p[field])] += 1
        for token in ("eligible", "excluded"):
            yes = g["state"] == token
            made = p["state"] == token
            count[
                "tp" if made and yes else "fp" if made else "fn" if yes else "tn"
            ] += 1
        for field in FIELDS:
            equal = g[field] == p[field]
            count[field] += equal
            if not equal:
                critical = (
                    field == "refs"
                    or (field == "state" and p[field] in ("eligible", "excluded"))
                    or (field == "abstain" and g[field])
                    or (field == "priority" and 1 in (g[field], p[field]))
                )
                errors.append(
                    {
                        "id": key,
                        "field": field,
                        "grade": "critical" if critical else "minor",
                    }
                )
        count["eligible_review"] += bool(g["priority"]) == bool(p["priority"])
        count["review"] += bool(g["priority"])
        count["agreed"] += bool(g["priority"]) and g["priority"] == p["priority"]
        count["needed"] += g["abstain"]
        count["withheld"] += g["abstain"] and p["abstain"]
        for field in ("state", "canonical"):
            count["unsupported"] += p[field] != g[field] or not set(g["refs"]) <= set(
                p["refs"]
            )
    n = len(gold)
    tp, fp, fn, tn = (count[x] for x in ("tp", "fp", "fn", "tn"))
    metrics = {
        "claim_precision": ratio(tp, tp + fp),
        "claim_recall": ratio(tp, tp + fn),
        "false_positive_rate": ratio(fp, fp + tn),
        "false_negative_rate": ratio(fn, fn + tp),
        "unsupported_labels": ratio(count["unsupported"], 2 * n),
        "attribution": ratio(count["refs"], n),
        "indexability": ratio(count["state"], n),
        "canonical": ratio(count["canonical"], n),
        "severity_errors": ratio(n - count["severity"], n),
        "review_eligibility": ratio(count["eligible_review"], n),
        "priority_agreement": ratio(count["agreed"], count["review"]),
        "appropriate_abstention": ratio(count["withheld"], count["needed"]),
    }
    return {
        "metrics": metrics,
        "binary": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "matrices": matrices,
        "errors": errors,
        "cases": [{"reference": g, "observed": pred[key]} for key, g in gold.items()],
    }
