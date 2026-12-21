"""Combine verified offline and disposable reports by identity, never by adding totals."""

import argparse
import collections
import json
from pathlib import Path

from runner import BASE, compare, expected, require


def reconcile(offline, postgres):
    for name, report, pg in (
        ("seo-regression", offline, False),
        ("postgresql", postgres, True),
    ):
        require(report["status"] == "PASS" and report["job"] == name, "incomplete job")
        require(
            compare(expected(pg), report["identities"])["status"] == "PASS",
            "population drift",
        )
    for field in ("commit", "lock", "run", "level", "baseline"):
        require(offline[field] and offline[field] == postgres[field], "unrelated runs")
    require(postgres["database"]["collision_checks"] == 5, "missing collision evidence")
    a, b = offline["identities"], postgres["identities"]
    require(b.keys() <= a.keys(), "database-only discovery mismatch")
    result = a | b
    diff = compare({r[0]: r[3] for r in BASE["rows"]}, result)
    require(diff["status"] == "PASS", "reconciled identity mismatch")
    return {
        "status": "PASS",
        "commit": offline["commit"],
        "unique": len(result),
        "counts": dict(collections.Counter(result.values())),
        "new": len(diff["new"]),
        "resolved": sum(a[k] == "skipped" for k in b),
        "overlap_passed": sum(a[k] == "passed" for k in b),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    print(
        json.dumps(
            reconcile(
                *(
                    json.loads((directory / (name + ".json")).read_text())
                    for name in ("seo-regression", "postgresql")
                )
            )
        )
    )
