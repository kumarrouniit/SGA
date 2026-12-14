"""Repeatable, offline evaluation with labels isolated from classifier input."""

import csv
from collections import Counter
from datetime import UTC, datetime
from types import SimpleNamespace

from sga.keyword_audit.strategy import build_strategy, normalize


def evaluate(folder):
    predictions = []
    for file in ["intent_reference.tsv", "intent_context.tsv", "intent_challenge.tsv"]:
        with (folder / file).open(encoding="utf-8") as f:
            for case in csv.DictReader(f, delimiter="\t"):
                query = case["query"]
                row = {
                    "day": "2026-01-01",
                    "query": query,
                    "page_url": "https://example.org/",
                    "clicks": 0,
                    "impressions": 1,
                    "average_position": 10,
                }
                brief = {}
                if "title_a" in case:
                    brief = {
                        "snapshots": [
                            {
                                "source": "fixture",
                                "date": "2026-01-01T00:00:00Z",
                                "query": query,
                                "market": "fixture",
                                "device": "mobile",
                                "language": "und",
                                "features": [case["features"]],
                                "results": [
                                    {
                                        "url": f"https://{key}.example.org/",
                                        "title": case["title_" + key],
                                    }
                                    for key in "abc"
                                ],
                            }
                        ]
                    }
                result = build_strategy(
                    {"search_console_history": {"rows": [row]}},
                    row["page_url"],
                    brief=brief,
                )
                signal = result["query_intents"][normalize(query)]
                if brief:
                    signal = signal["markets"][0]
                predictions.append(
                    {
                        "fixture": file,
                        "query": query,
                        "label": case["intent"],
                        "predicted": signal["intent"],
                        "confidence": signal["confidence"],
                    }
                )
    n = len(predictions)
    known = [p for p in predictions if p["predicted"] != "unknown"]
    correct = sum(p["predicted"] == p["label"] for p in known)
    metrics = {}
    for label in sorted({p["label"] for p in predictions}):
        actual = sum(p["label"] == label for p in predictions)
        predicted = sum(p["predicted"] == label for p in predictions)
        tp = sum(p["label"] == p["predicted"] == label for p in predictions)
        metrics[label] = {
            "support": actual,
            "predicted": predicted,
            "precision": tp / predicted if predicted else None,
            "recall": tp / actual,
        }
    bins = {}
    for level, total in Counter(p["confidence"] for p in predictions).items():
        hits = sum(
            p["predicted"] == p["label"]
            for p in predictions
            if p["confidence"] == level
        )
        bins[level] = {"n": total, "correct": hits, "observed_accuracy": hits / total}
    return {
        "n": n,
        "accuracy": sum(p["label"] == p["predicted"] for p in predictions) / n,
        "decided_accuracy": correct / len(known) if known else None,
        "incorrect_non_abstention_rate": (len(known) - correct) / n,
        "insufficient_rate": 1 - len(known) / n,
        "metrics": metrics,
        "calibration": bins,
        "predictions": predictions,
        "url_cases": evaluate_pairs(),
    }


def evaluate_pairs():
    cases = []
    body = " ".join(f"material{i}" for i in range(30))
    for case in [
        "overlap",
        "stable",
        "different task",
        "distinct body",
        "falling exposure",
        "separate devices",
        "insufficient days",
        "no decline",
        "missing body",
        "no common dates",
    ]:
        pages = []
        rows = []
        for i, name in enumerate(["a", "b"]):
            url = "https://example.org/" + name
            title = (
                "How to repair boots" if i and case == "different task" else "Buy boots"
            )
            text = (
                ""
                if case == "missing body"
                else body.replace("material", "other")
                if i and case == "distinct body"
                else body
            )
            pages.append(
                SimpleNamespace(
                    final_url=url,
                    page_title=title,
                    main_text=text,
                    http_status=200,
                    heading_elements=[],
                    headings=[],
                    fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
            for day in range(1, 4 if case == "insufficient days" else 15):
                rows.append(
                    {
                        "query": "buy boots",
                        "page_url": url,
                        "country": "usa",
                        "device": "DESKTOP"
                        if i and case == "separate devices"
                        else "MOBILE",
                        "day": f"2026-01-{day + (14 if i and case == 'no common dates' else 0):02}",
                        "impressions": 4
                        if day > 7 and case == "falling exposure"
                        else 20,
                        "clicks": 3 if day <= 7 or case == "no decline" else 1,
                        "average_position": 4
                        if i == (0 if case == "stable" else day % 2)
                        else 8,
                    }
                )
        report = build_strategy(
            {"search_console_history": {"rows": rows}},
            "https://example.org/",
            SimpleNamespace(pages=pages),
        )
        cases.append(
            {
                "name": case,
                "expected_review": case == "overlap",
                "flag": any(r["potential_dilution"] for r in report["relationships"]),
                "confirmed_harm": any(
                    r["confirmed_harm"] for r in report["relationships"]
                ),
            }
        )
    return cases
