"""Synthetic SGA-003C.1 labels. Only observed fields are passed into evaluate."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sga.keyword_audit.decision_eval import fixture_page
from sga.keyword_audit.decisions import READY, evaluate
from sga.keyword_audit.onpage import audit_pages

DATA = Path(__file__).parent / "fixtures/alignment_v1.json"
DIGEST = "32c663a6f41cd4036cba1a0c77cf2c3fa73e6c66d2e58d5b4d80c9404af342dc"


def predict(query, page, entities):
    pg = fixture_page(
        "sample", page["title"], page["body"], page["cta"], extra=page["extra"]
    )
    if page["incomplete"]:
        pg.primary_content.incomplete = True
    record = {
        "query": query,
        "id": "K1",
        "url": str(pg.final_url),
        "entities": entities,
        "gsc_total": {"impressions": 60},
    }
    review = evaluate(
        SimpleNamespace(pages=[pg]),
        {"records": [record], "onpage": audit_pages([pg], [], {})},
        {},
    )
    m = review["alignment"][0]
    return (m, [a for a in review["actions"] if a["ref"] == "K1"])


def scores(split=None):
    rows = []
    for case in json.loads(DATA.read_text())["cases"]:
        if split and case["split"] != split:
            continue
        m, actions = predict(case["query"], case["page"], case["entities"])
        rows.append(
            {
                "id": case["id"],
                "split": case["split"],
                "expected": case["expected"],
                "predicted": m["classification"],
                "reason": m["reason"],
                "intent": m["query_task"],
                "primary": m["primary"],
                "expected_intent": case["expected_intent"],
                "actions": [a["category"] for a in actions],
            }
        )
    return rows


if __name__ == "__main__":
    print(json.dumps(scores()))


@pytest.mark.parametrize("split,size", [("development", 40), ("frozen", 120)])
def test_alignment_acceptance(split, size):
    assert hashlib.sha256(DATA.read_bytes()).hexdigest() == DIGEST
    rows = scores(split)
    assert len(rows) == size
    assert all(r["expected_intent"] == r["intent"] for r in rows)
    assert sum(r["expected"] == r["predicted"] for r in rows) / size >= 0.85
    for label, target in [("Strong alignment", 0.95), ("Intent mismatch", 0.90)]:
        actual = [r for r in rows if r["expected"] == label]
        chosen = [r for r in rows if r["predicted"] == label]
        assert len(actual) >= size // 5
        assert len(chosen) >= len(actual) / 2
        assert sum(r["expected"] == label for r in chosen) / len(chosen) >= target
    assert all(READY not in r["actions"] for r in rows)


@pytest.mark.parametrize(
    "body,cta,extra,expected",
    [
        (
            "Buy a canvas tent for $75. In stock with next-day delivery.",
            "Buy now",
            "",
            "Strong alignment",
        ),
        (
            "Buy a canvas tent for $75. In stock with next-day delivery.",
            "Buy gift cards",
            "",
            "Partial alignment",
        ),
        ("Buy a canvas tent for $75. Sold out.", "Buy now", "", "Intent mismatch"),
        (
            "Buy a canvas tent for $75. In stock but also marked sold out.",
            "Buy now",
            "",
            "Partial alignment",
        ),
        (
            "Buy a canvas tent for $75. In stock with delivery.",
            "Buy now",
            '<script type="application/ld+json">{"@type":"Product","name":"canvas tent","availability":"OutOfStock"}</script>',
            "Partial alignment",
        ),
        (
            "Buy a canvas tent for $75. In stock with delivery.",
            "",
            "<form><button>Buy now</button></form>",
            "Partial alignment",
        ),
        (
            "Buy a canvas tent for $75. In stock with delivery.",
            "",
            "<aside>Buy now</aside>",
            "Partial alignment",
        ),
    ],
)
def test_transaction_evidence(body, cta, extra, expected):
    m, actions = predict(
        "buy canvas tent",
        {
            "title": "Buy canvas tent",
            "body": body,
            "cta": cta,
            "extra": extra,
            "incomplete": False,
        },
        [],
    )
    assert m["classification"] == expected
    assert m["fit"]["completion_verified"] is False
    if expected == "Strong alignment":
        assert m["fit"]["answer_refs"] and m["fit"]["control_refs"]
    if expected == "Intent mismatch":
        assert m["fit"]["contradiction_refs"]
        assert actions and all(a["observed"]["passages"] for a in actions)
    assert all(a["category"] != READY for a in actions)


def test_independent_title_defect_survives_strong_alignment():
    pg = fixture_page(
        "sample",
        "Buy canvas tent",
        "Buy a canvas tent for $75. In stock with delivery.",
        "Buy now",
        "missing title",
    )
    record = {"id": "K1", "query": "buy canvas tent", "url": str(pg.final_url)}
    result = evaluate(
        SimpleNamespace(pages=[pg]),
        {"records": [record], "onpage": audit_pages([pg], [], {})},
        {},
    )
    assert result["alignment"][0]["classification"] == "Strong alignment"
    assert any(
        a["category"] == READY and a["issue"] == "title" and a["ref"] != "K1"
        for a in result["actions"]
    )
