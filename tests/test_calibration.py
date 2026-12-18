"""Synthetic offline evaluations. Predictions receive observed fields only."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sga.keyword_audit.decision_eval import fixture_page
from sga.keyword_audit.decisions import (
    CONTENT,
    DEFECT,
    EXPERIMENT,
    NONE,
    READY,
    UNKNOWN,
    evaluate,
)
from sga.keyword_audit.onpage import audit_pages
from sga.keyword_audit.validation import check_claim
from sga.technical_audit.indexability import audit_indexability

HASHES = {
    "alignment_v2": "f6373aed2809d8c769f049af40057beaeca8bb19fba7a2e4671ab5fe9406021d",
    "recommendations_v1": "26e5b82224f58259dde0df4f631b703641114d6ce4d688e7190efbd33870ab40",
}
LEGACY = {
    READY: "technical defect",
    DEFECT: "technical defect",
    CONTENT: "optimization",
    EXPERIMENT: "experiment",
    NONE: "no action",
    UNKNOWN: "insufficient",
}


def run_page(obs):
    p = obs["page"]
    pg = fixture_page(
        "sample",
        p["title"],
        p["body"],
        p.get("cta", ""),
        p.get("structure", "healthy"),
        extra=p.get("extra", ""),
    )
    pg.primary_content.language = "en"
    pg.primary_content.incomplete |= p.get("incomplete", False)
    pg.metadata_declarations_available = p.get("metadata", True)
    u = str(pg.final_url)
    mode = p.get("canonical", "html")
    pg.canonical_declarations = {
        "relative": ["./"],
        "cross": ["/alternate/"],
        "invalid": ["javascript:invalid"],
        "multiple": [u, "/other/"],
        "repeat": [u, u],
        "missing": [],
        "header": [],
    }.get(mode, [u])
    pg.canonical_url = None
    pg.canonical_link_headers = (
        ['<./>; rel="canonical"']
        if mode in {"both", "header"}
        else ["</other/>; rel=canonical"]
        if mode == "conflict"
        else []
    )
    pg.indexability_declarations_complete = mode != "incomplete"
    crawl = SimpleNamespace(pages=[pg], failures=[])
    plan = {
        "records": [],
        "onpage": audit_pages([pg], [], {}),
        "brief": {"business_context": obs.get("owner", {})},
    }
    if "query" in obs:
        q = obs["query"]
        plan["records"].append(
            {
                "id": "K1",
                "url": u,
                "query": q,
                "entities": obs.get("entities", []),
                "gsc_total": {"impressions": 60} if obs.get("gsc") else None,
            }
        )
        market = obs.get("market")
        if market:
            labels = (
                ["commercial", "informational"]
                if market == "conflict"
                else ["informational"]
                if market == "foreign"
                else [market]
            )
            plan["query_intents"] = {
                q.casefold(): {
                    "markets": [
                        {
                            "ref": f"S{i + 1}",
                            "market": "GB",
                            "device": "mobile",
                            "confidence": "medium",
                            "language": "fr" if market == "foreign" else "en",
                            "intent": label,
                        }
                        for i, label in enumerate(labels)
                    ]
                }
            }
    return evaluate(crawl, plan, {}), crawl


def predict(obs):
    if "claim" in obs:
        claim = obs["claim"]
        src = {
            "ref": "R1",
            "url": "https://example.org/",
            "excerpt": claim,
            "type": "public main copy",
            "timestamp": "2026-01-01",
        }
        check = check_claim(claim, [src], "result observation", src["url"])
        return {
            "category": "insufficient"
            if check["validation"] != "Supported"
            else "no action",
            "confirmed": False,
            "ready": check["actionable"],
            "trace": True,
        }
    review, _ = run_page(obs)
    actions = review["actions"]
    categories = [
        a.get("decision", {}).get("kind", LEGACY.get(a["category"], "review"))
        for a in actions
    ]
    category = next(
        (
            k
            for k in [
                "technical defect",
                "content defect",
                "restriction",
                "availability",
                "optimization",
                "experiment",
                "insufficient",
                "review",
            ]
            if k in categories
        ),
        "no action",
    )
    return {
        "category": category,
        "confirmed": any(
            a.get("decision", {}).get("confirmed", a["category"] in (READY, DEFECT))
            for a in actions
        ),
        "ready": any(a["category"] == READY for a in actions),
        "trace": all(
            all(
                a.get(k)
                for k in (
                    "url",
                    "observed",
                    "ref",
                    "instructions",
                    "verification",
                    "measurement",
                    "dependencies",
                    "exception",
                    "benefit",
                    "timestamp",
                )
            )
            and a.get("decision", {}).get("no_intervention")
            and a["decision"]["references"]
            for a in actions
            if a["category"] != NONE
        ),
        "alignment": review["alignment"][0]["classification"]
        if review["alignment"]
        else None,
        "issues": [a["issue"] for a in actions],
    }


def scores(name, split=None):
    path = Path(__file__).parent / "fixtures" / (name + ".json")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[name]
    data = json.loads(path.read_text())
    return [
        {**case, "result": predict(case["observed"])}
        for case in data["cases"]
        if not split or case["split"] == split
    ]


@pytest.mark.parametrize(
    "mode",
    [
        "html",
        "header",
        "both",
        "relative",
        "repeat",
        "cross",
        "conflict",
        "invalid",
        "multiple",
        "missing",
        "incomplete",
    ],
)
def test_canonical_agreement(mode):
    review, crawl = run_page(
        {
            "page": {
                "title": "Solar guide",
                "body": "Learn solar design principles.",
                "canonical": mode,
            }
        }
    )
    technical, _ = audit_indexability(crawl, [])
    found = [a for a in review["actions"] if a["issue"] == "canonical"]
    assert bool(found) == (
        mode in {"conflict", "invalid", "multiple", "missing", "incomplete"}
    )
    assert not any(a["category"] == READY for a in found)
    assert ("CANONICAL_CONFLICT" in technical["counts"]) == (
        mode in {"multiple", "conflict"}
    )


if __name__ == "__main__":
    print(json.dumps({k: scores(k) for k in HASHES}))


@pytest.mark.parametrize("name", HASHES)
@pytest.mark.parametrize("split", ["development", "frozen"])
def test_benchmark(name, split):
    rows = scores(name, split)
    rules = json.loads(
        (Path(__file__).parent / "fixtures" / (name + ".json")).read_text()
    )["targets"]
    field = "alignment" if name == "alignment_v2" else "category"
    pairs = [(c["expected"], c["result"][field]) for c in rows]
    assert len({json.dumps(c["observed"], sort_keys=True) for c in rows}) == len(rows)
    assert sum(x == y for x, y in pairs) / len(rows) >= rules["accuracy"]
    f1 = []
    for label in {x for x, _ in pairs}:
        support = sum(x == label for x, _ in pairs)
        called = sum(y == label for _, y in pairs)
        hits = sum(x == y == label for x, y in pairs)
        f1.append(2 * hits / (support + called))
        if label in {"Strong alignment", "Intent mismatch"}:
            assert called >= support / 2
            assert (
                hits / called
                >= rules[
                    "strong_precision"
                    if label == "Strong alignment"
                    else "mismatch_precision"
                ]
            )
    assert sum(f1) / len(f1) >= rules["macro_f1"]
    if field == "category":
        for key, threshold in [
            ("ready", "ready_precision"),
            ("confirmed", "defect_precision"),
        ]:
            positives = [r for r in rows if r["result"][key]]
            assert (
                positives
                and sum(r[key] for r in positives) / len(positives) >= rules[threshold]
            )
        assert (
            sum(r["ready"] and r["result"]["ready"] for r in rows)
            / sum(r["ready"] for r in rows)
            >= rules["ready_recall"]
        )
        assert all(r["result"]["trace"] for r in rows if r["result"]["ready"])
        assert not any(
            r["critical"] and (r["result"]["ready"] or r["result"]["confirmed"])
            for r in rows
        )


@pytest.mark.parametrize(
    "claim",
    [
        "New headings drive more purchases",
        "This redesign will increase revenue",
        "Our edits guarantee rankings",
    ],
)
def test_quoted_causality_is_not_a_verified_outcome(claim):
    src = {
        "type": "public main copy",
        "ref": "P1",
        "url": "https://example.org/",
        "timestamp": "2026-01-01",
        "excerpt": claim,
    }
    for kind in ["result observation", "public statement"]:
        row = check_claim(claim, [src], kind, src["url"])
        assert row["validation"] == "Unsupported"
        assert row["evidence_status"] == "unverified causal claim"
        assert not row["actionable"]


def test_business_context_does_not_certify_completion():
    obs = {
        "query": "buy printing paper",
        "page": {
            "title": "Buy printing paper",
            "body": "Buy printing paper. Temporarily unavailable.",
            "cta": "Buy now",
        },
        "owner": {"business_model": "Wholesale"},
    }
    review, _ = run_page(obs)
    action = next(a for a in review["actions"] if a["ref"] == "K1")
    assert action["decision"]["kind"] == "availability"
    assert not action["decision"]["implementation_ready"]
    assert action["decision"]["owner_context"] == obs["owner"]
    assert not review["alignment"][0]["fit"]["completion_verified"]


def test_no_price_without_terms_or_numerical_answer():
    page = {
        "title": "Hosting plans",
        "body": "Compare hosting plans with a custom quote. Contact us.",
    }
    review, _ = run_page({"page": page, "query": "hosting prices", "gsc": True})
    assert review["alignment"][0]["classification"] != "Strong alignment"


def test_missing_title_independent_of_safe_wording():
    review, _ = run_page(
        {
            "page": {
                "title": "User guide",
                "body": "The current edition is under revision.",
                "structure": "missing title",
            }
        }
    )
    title = next(a for a in review["actions"] if a["issue"] == "title")
    assert title["decision"]["confirmed"]
    assert not title["decision"]["implementation_ready"]
