"""SGA-003B. Synthetic labels authored before tuning, not human SEO judgments.

The original three TSVs are development regressions. The frozen TSV contains
eight examples per class across sectors and languages. Only query text goes
to the classifier. This is a developer-authored sample, not a blind holdout.
"""

import csv
import hashlib
from pathlib import Path

import pytest

from sga.keyword_audit.engine import _infer_intent
from sga.keyword_audit.evaluation import evaluate
from sga.keyword_audit.intent import interpret, normalize
from sga.keyword_audit.purpose import query_task
from sga.keyword_audit.strategy import classify

FIXTURES = Path(__file__).parent / "fixtures"
HASHES = {
    "intent_reference.tsv": "af0f4b3d5e31e9b39e9addd2fd0315531db18216cebf00a0480955ae44ad8b3b",
    "intent_context.tsv": "73a894298d393e4d7aaa942a036461f2c69e1167bb01f72ee8887f88dcbb2151",
    "intent_challenge.tsv": "f78dea3f444513f1f2aa7b69119057c3c1468338dcb06e53e76fb6b14b458c4b",
    "intent_frozen.tsv": "ebf220dc18ffa520cdd4a516e68a8079bbb889437d8a027e1c7188685eb728fd",
    "seo_semantic_holdout.json": "91ff7460d487ec90b115bb245f084beb9a2c7874c1f728a02141e38667c27983",
}


def test_benchmark_integrity_and_acceptance():
    for name, digest in HASHES.items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest
    rows = evaluate(FIXTURES)["predictions"]
    for fixture, minimum in [("reference", 48), ("context", 12), ("challenge", 10)]:
        cases = [r for r in rows if r["fixture"] == f"intent_{fixture}.tsv"]
        assert sum(r["label"] == r["predicted"] for r in cases) >= minimum
    assert len(rows) == 80
    assert sum(r["label"] == r["predicted"] for r in rows) >= 72
    with (FIXTURES / "intent_frozen.tsv").open(encoding="utf-8") as f:
        frozen = list(csv.DictReader(f, delimiter="\t"))
    queries = {normalize(r["query"]) for r in frozen}
    assert len(queries) == len(frozen) == 56
    assert not queries.intersection(normalize(r["query"]) for r in rows)
    pairs = [(r["intent"], classify(r["query"], [])[0]) for r in frozen]
    decided = [(a, b) for a, b in pairs if b != "unknown"]
    assert sum(a == b for a, b in pairs) / len(pairs) >= 0.85
    assert decided and sum(a == b for a, b in decided) / len(decided) >= 0.90


@pytest.mark.parametrize(
    "query,label",
    [
        ("How to exchange an online purchase", "informational"),
        ("Book restoration tutorial", "informational"),
        ("Why did my download fail?", "informational"),
        ("Which headset should we buy?", "commercial"),
        ("Compare desks but do not buy", "commercial"),
        ("Get a courier immediately", "transactional"),
        ("Sign up for music lessons", "transactional"),
        ("Emergency locksmith Glasgow", "local"),
        ("late night dentist Bristol", "local"),
        ("Book an emergency dentist in York", "mixed"),
        ("Book a hotel and compare prices", "mixed"),
        ("Silverpine member dashboard", "navigational"),
        ("Support", "unknown"),
        ("Book", "unknown"),
        ("not looking to purchase", "unknown"),
        ("data dashboard", "unknown"),
        ("bookcase", "unknown"),
        ("por qué", "unknown"),
        ("por qué falla la batería", "informational"),
        ("what is", "unknown"),
        ("how to", "unknown"),
        ("Wie funktioniert der Motor", "informational"),
        ("Plombier à Lille", "local"),
    ],
)
def test_consistent_query_task(query, label):
    result = interpret(query)
    assert result.primary == classify(query, [])[0] == query_task(query) == label
    assert result.rationale
    assert bool(result.abstention) == (label == "unknown")
    assert bool(result.evidence) == (label != "unknown")
    projected = {"commercial": "commercial_investigation", "local": "unknown"}.get(
        label, label
    )
    assert _infer_intent(query, [], set())[0] == projected


def test_modifiers_and_evidence_precedence():
    research = interpret("Which laptop should I buy?")
    assert research.secondary == ("transactional",)
    assert "consideration" in research.modifiers
    assert "location" in interpret("compare clinics nearby").modifiers
    assert interpret("Orchid", ["Orchid"]).primary == "navigational"
    assert interpret("Orchid reviews", ["Orchid"]).primary == "commercial"
    assert interpret("return my order").secondary == ()
    assert query_task("support", "navigational") == "unknown"
    assert _infer_intent("compare prices", [], {"transactional"}) == (
        "transactional",
        "high",
    )
    assert _infer_intent(
        "store", [], {"commercial_investigation", "transactional"}
    ) == ("mixed", "high")
