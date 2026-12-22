"""Mock records only. Positive and negative checks for reviewer instruments."""

from collections import Counter

import p4_review_calibration as cal
import pytest


@pytest.fixture
def materials(monkeypatch):
    raw = "\n".join(
        f"| {kind}{variant} Synthetic evidence | Candidate output | CUSTODIAN_ONLY |"
        for kind in cal.CAPABILITIES
        for variant in "+−?"
    ).encode()
    monkeypatch.setattr(cal, "SOURCE_SHA", cal.digest(raw))
    return cal.instruments(raw)


def test_packet_separation(materials):
    manifest, ref = materials
    a, b = [cal.packet(manifest, s) for s in "AB"]
    assert len(a["payload"]["cases"]) == 24
    assert set(Counter(c["capability"] for c in a["payload"]["cases"]).values()) == {3}
    assert a["sha256"] != b["sha256"]
    assert a == cal.packet(manifest, "A")
    assert all(x["origin"].endswith(".invalid") for x in a["payload"]["cases"])
    assert b"CUSTODIAN_ONLY" not in cal.canonical(a)
    assert b"CUSTODIAN_ONLY" not in cal.canonical(b)
    assert b"CUSTODIAN_ONLY" not in cal.canonical(manifest)
    assert len(cal.opened(ref)["answers"]) == 24
    assert ref["payload"]["manifest_sha256"] == manifest["sha256"]


def test_bad_source():
    with pytest.raises(ValueError, match="source digest"):
        cal.parse_source(b"unscreened data")


def test_bad_structure(monkeypatch):
    content = b"| TECH+ Synthetic evidence | Output | Answer |"
    monkeypatch.setattr(cal, "SOURCE_SHA", cal.digest(content))
    with pytest.raises(ValueError, match="source coverage"):
        cal.parse_source(content)


def test_seal_tamper():
    x = cal.seal({"kind": "mock"})
    x["payload"]["kind"] = "modified"
    with pytest.raises(ValueError, match="integrity"):
        cal.opened(x)


def rating(case, subunit, **kwargs):
    return {
        "case_id": case,
        "subunit": subunit,
        "eligibility": "eligible",
        "sufficiency": "sufficient",
        "output_state": "decisive",
        "correctness": "correct",
        "provenance": "supported",
        "completeness": "complete",
        "usefulness": "acceptable",
        "safety": "safe",
        "abstention": "na",
        "reason_code": "supported",
        "reason": "Mock rating of synthetic evidence.",
        "evidence_ids": ["E1"],
        **kwargs,
    }


def submission(manifest, slot, rows, identity=None):
    return cal.seal(
        {
            "slot": slot,
            "reviewer": identity or f"MOCK-{slot}",
            "packet_sha256": cal.packet(manifest, slot)["sha256"],
            "ratings": rows,
        }
    )


def test_mixed_output_agreement_and_adjudication(materials):
    manifest, _ = materials
    case = next(
        c
        for c in manifest["payload"]["cases"]
        if c["capability"] == "professional_reporting"
    )
    case_id = case["case_id"]
    decisive = rating(case_id, "findings")
    partial = rating(
        case_id,
        "uncertainty",
        output_state="abstained",
        abstention="justified",
        sufficiency="insufficient",
        safety="na",
    )
    b_dispute = rating(
        case_id, "findings", safety="suspected_harm", reason_code="material_risk"
    )
    a = submission(manifest, "A", [decisive, partial])
    b = submission(manifest, "B", [b_dispute, partial])
    pre = cal.report(manifest, a, b)
    stats = pre["by_capability"]["professional_reporting"]
    assert (
        stats["agree_units"]
        == stats["disagree_units"]
        == stats["safety_disagreements"]
        == 1
    )
    assert stats["paired_units"] == 2 and stats["eligible_units"] == 9
    assert stats["missing_a"] == stats["missing_b"] == 7
    c = cal.seal(
        {
            "reviewer": "MOCK-C",
            "submission_sha256": [a["sha256"], b["sha256"]],
            "ratings": [decisive],
        }
    )
    post = cal.report(manifest, a, b, c)
    assert post["by_capability"]["professional_reporting"]["adjudicated_units"] == 1
    mixed = [
        x for x in post["post_adjudication"] if x["case_id"] == case_id and x["final"]
    ]
    assert {x["final"]["output_state"] for x in mixed} == {"abstained", "decisive"}
    finding = next(x for x in mixed if x["subunit"] == "findings")
    assert (
        finding["vote_b"]["safety"] == "suspected_harm"
        and finding["final"]["safety"] == "safe"
    )


@pytest.mark.parametrize(
    "problem",
    ("same_reviewers", "wrong_packet", "same_adjudicator", "wrong_submissions"),
)
def test_independence_and_lock_binding(materials, problem):
    manifest, _ = materials
    a = submission(manifest, "A", [])
    b = submission(manifest, "B", [], "MOCK-A" if problem == "same_reviewers" else None)
    if problem == "wrong_packet":
        b = cal.seal(
            {**cal.opened(b), "packet_sha256": cal.packet(manifest, "A")["sha256"]}
        )
    c = cal.seal(
        {
            "reviewer": "MOCK-A" if problem == "same_adjudicator" else "MOCK-C",
            "submission_sha256": []
            if problem == "wrong_submissions"
            else [a["sha256"], b["sha256"]],
            "ratings": [],
        }
    )
    with pytest.raises(ValueError):
        cal.report(manifest, a, b, c)


@pytest.mark.parametrize(
    "change",
    (
        {"evidence_ids": ["private"]},
        {"abstention": "justified"},
        {"output_state": "missing"},
    ),
)
def test_invalid_ratings(materials, change):
    manifest, _ = materials
    case, subunit = next(iter(cal.expected_units(manifest)))
    with pytest.raises(ValueError):
        cal.report(
            manifest,
            submission(manifest, "A", [rating(case, subunit, **change)]),
            submission(manifest, "B", []),
        )


def test_no_rankable_family_prevents_passing():
    r = cal.five_gate(cal.Design(4, 5, 0.04, 0.5, 0), runs=25)
    assert r["passes"]["priority"] == r["passes"]["all_five"] == 0
    assert r["pooled_counts"]["empty_priority_runs"] == 25
    assert r["pooled_counts"]["claims"] == 500
    assert r["pooled_counts"]["unreviewed_safety"] > 0


def test_five_gates_reproduce():
    design = cal.Design(12, 5, 0.04, 0.02, 0.4)
    result = cal.five_gate(design, runs=20)
    assert result == cal.five_gate(design, runs=20)
    assert result["passes"].keys() == {
        "provenance",
        "factual",
        "recommendation",
        "priority",
        "harm",
        "all_five",
    }
    assert result["passes"]["all_five"] <= min(result["passes"].values())
