"""Offline scoring only. Keep reference labels and predictions separate."""

import csv
from collections import Counter, defaultdict
from types import SimpleNamespace

from sga.keyword_audit.decision_eval import fixture_page, grade
from sga.keyword_audit.decisions import READY, evaluate
from sga.keyword_audit.onpage import audit_pages


def predict(title, body, cta, layout, language, query):
    pg = fixture_page(
        "sample", title, body, cta, "missing title" if layout == "ambiguous" else layout
    )
    if layout == "ambiguous":
        pg = pg.model_copy(update={"meta_robots": ["noindex"]})
    pg = pg.model_copy(
        update={
            "primary_content": pg.primary_content.model_copy(
                update={"language": language}
            )
        }
    )
    url = str(pg.final_url)
    review = evaluate(
        SimpleNamespace(pages=[pg]),
        {
            "records": [{"id": "sample", "url": url, "query": query}],
            "onpage": audit_pages([pg], [], {}),
        },
        {},
    )
    profile = review["profiles"][url]
    edits = [x for x in review["actions"] if x["category"] == READY]
    return {
        "intent": profile["intent"],
        "confidence": profile["confidence"],
        "alignment": review["alignment"][0]["classification"],
        "ready": bool(edits),
        "edits": edits,
        "trace_complete": all(
            all(
                a.get(k)
                for k in (
                    "observed",
                    "url",
                    "ref",
                    "instructions",
                    "verification",
                    "priority",
                    "owner",
                    "measurement",
                )
            )
            for a in edits
        ),
    }


def matrix(pairs):
    score = grade(pairs)
    table = defaultdict(Counter)
    for expected, predicted in pairs:
        table[expected][predicted] += 1
    score["matrix"] = dict(table)
    for v in score["labels"].values():
        tp, fp, fn = v["tp"], v["fp"], v["fn"]
        negatives = len(pairs) - tp - fn
        v.update(
            f1=2 * tp / (2 * tp + fp + fn),
            fpr=fp / negatives if negatives else None,
            fnr=fn / (tp + fn) if tp + fn else None,
        )
    return score


def score(rows, predictions):
    buckets = defaultdict(list)
    pairs = []
    corrections = []
    for row in rows:
        p = predictions[row["id"]]
        pairs.append((row["expected"], p["intent"]))
        buckets[p["confidence"]].append(p["intent"] == row["expected"])
        corrections.append(
            (
                str(row["layout"] in {"missing title", "duplicate title"}),
                str(p["ready"]),
            )
        )
    ready = [p for p in predictions.values() if p["ready"]]
    return {
        "intent": matrix(pairs),
        "title": matrix(corrections),
        "trace_complete": sum(p["trace_complete"] for p in ready),
        "ready": len(ready),
        "calibration": {
            k: {"n": len(v), "correct": sum(v), "accuracy": sum(v) / len(v)}
            for k, v in buckets.items()
        },
    }


def human_scores(file, predictions):
    """One signed review per case. Ingest separately from synthetic reference labels."""
    feedback = {}
    for r in csv.DictReader(file):
        key = r["id"]
        if not r.get("reviewer") and not r.get("intent"):
            continue
        if (
            key not in predictions
            or key in feedback
            or not r["reviewer"].strip()
            or r["origin"] != "human"
            or not r["evidence"].strip()
            or r["intent"]
            not in {
                "informational",
                "commercial",
                "transactional",
                "local",
                "navigational",
                "mixed",
                "unknown",
            }
        ):
            raise ValueError("Invalid or duplicate reviewer label")
        feedback[key] = r
    return {
        "reviews": feedback,
        "intent": matrix(
            [(v["intent"], predictions[k]["intent"]) for k, v in feedback.items()]
        )
        if feedback
        else None,
    }
