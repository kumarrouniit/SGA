"""Independent synthetic ledger examples and negative custody fixtures."""

from copy import deepcopy
from dataclasses import replace

import p4_ivr as ivr
import p4_review_calibration as cal
import pytest


@pytest.fixture
def custody(monkeypatch):
    raw = "\n".join(
        f"| {kind}{variant} Synthetic input | Candidate output | Synthetic label |"
        for kind in cal.CAPABILITIES
        for variant in "+−?"
    ).encode()
    monkeypatch.setattr(cal, "SOURCE_SHA", cal.digest(raw))
    manifest, _ = cal.instruments(raw)
    units = list(cal.expected_units(manifest))
    # A hand-declared assertion ledger. No model execution or reference answer reads.
    claims = [
        {
            "occurrence": f"c{i}",
            "canonical": "fact",
            "factual": True,
            "case_id": case,
            "subunit": subunit,
        }
        for i, (case, subunit) in enumerate(units[:2])
    ]
    actions = [
        {
            "occurrence": f"r{i}",
            "canonical": f"action-{i}",
            "case_id": case,
            "subunit": subunit,
        }
        for i, (case, subunit) in enumerate(units[2:8])
    ]
    ids = [a["canonical"] for a in actions]
    source = {
        "kind": "independent synthetic source ledger",
        "manifest_sha256": manifest["sha256"],
        "claim_occurrences": claims,
        "recommendation_occurrences": actions,
        "ranking_references": [
            {
                "property": "mock-family",
                "groups": [[x] for x in ids],
                "context": True,
                "ranking": ids,
            }
        ],
    }
    # Copy the known-good fixture, then mutate either custody channel independently.
    inventory = {
        "kind": "synthetic denominator inventory",
        "manifest_sha256": manifest["sha256"],
        "claims": deepcopy(claims),
        "recommendations": deepcopy(actions),
        "priorities": deepcopy(source["ranking_references"]),
    }
    return manifest, source, inventory


def check(custody):
    manifest, source, inventory = custody
    a, b = cal.seal(source), cal.seal(inventory)
    pins = ivr.CustodyPins(manifest["sha256"], a["sha256"], b["sha256"])
    return ivr.reconcile(manifest, a, b, pins)


def test_exact_independent_declaration(custody):
    a = check(custody)
    assert a.state == ivr.State.COMPLETE and not a.issues
    assert a.machine() == check(custody).machine()
    assert ivr.readiness(reconciliation=a)["operational_readiness"] == "BLOCKED"


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("missing_claim", "claims:c1:missing"),
        ("duplicate", "inventory:claims:c0:duplicate"),
        ("conflict", "inventory:claims:c0:conflicting_occurrence"),
        ("canonical", "claims:c0:canonical_mismatch"),
        ("classification", "claims:c0:factual_mismatch"),
        ("subunit", "claims:c0:subunit_mismatch"),
        ("missing_lower_rank", "recommendations:r5:missing"),
        ("removed_slot", "ranking:mock-family:ranking_mismatch"),
        ("invented_action", "inventory:invalid_ranking_or_undeclared_action"),
    ],
)
def test_independent_pin_does_not_hide_inventory_error(custody, mutation, expected):
    _, _, record = custody
    claims = record["claims"]
    ranking = record["priorities"][0]["ranking"]
    if mutation == "missing_claim":
        claims.pop()
    elif mutation in ("duplicate", "conflict"):
        claims.append({**claims[0]})
        if mutation == "conflict":
            claims[-1]["factual"] = False
    elif mutation == "canonical":
        claims[0]["canonical"] = "unsupported-merge"
    elif mutation == "classification":
        claims[0]["factual"] = False
    elif mutation == "subunit":
        claims[0]["subunit"] = "wrong-subunit"
    elif mutation == "missing_lower_rank":
        record["recommendations"].pop()
        ranking.pop()
    elif mutation == "removed_slot":
        ranking.pop()
    else:
        ranking.append("undeclared")
    result = check(custody)
    assert result.state == ivr.State.INCOMPLETE and expected in result.issues


def test_source_conflict_is_visible(custody):
    _, source, _ = custody
    source["claim_occurrences"].append(
        {**source["claim_occurrences"][0], "canonical": "contradiction"}
    )
    assert "source:claims:c0:conflicting_occurrence" in check(custody).issues


@pytest.mark.parametrize(
    "condition", ["missing_source", "wrong_pin", "tampered", "wrong_scope"]
)
def test_unverified_binding(custody, condition):
    manifest, source, inventory = custody
    if condition == "wrong_scope":
        source["manifest_sha256"] = "wrong-manifest"
    a, b = cal.seal(source), cal.seal(inventory)
    pins = ivr.CustodyPins(manifest["sha256"], a["sha256"], b["sha256"])
    if condition == "missing_source":
        a = None
    elif condition == "wrong_pin":
        pins = replace(pins, inventory=None)
    elif condition == "tampered":
        b["payload"]["claims"].clear()
    assert ivr.reconcile(manifest, a, b, pins).state == ivr.State.UNVERIFIED


@pytest.mark.parametrize(
    "bad", [True, {"protocol_freeze_approved": "approved"}, {"owner_signature": "fake"}]
)
def test_caller_cannot_approve_operations(custody, bad):
    r = ivr.readiness(reconciliation=check(custody), approvals=bad)
    assert "unauthorized_approval_representation" in r["issues"]
    assert r["operational_readiness"] == "BLOCKED"
    assert set(r["prerequisites"].values()) == {"pending"}
    assert r["confidentiality_items_pending"] == 96


@pytest.mark.parametrize(
    "precondition",
    ["prior_exposure", "financial_conflict", "author_conflict", "shared_identity"],
)
def test_mock_review_screen_fails_closed(precondition):
    rows = [
        {
            "id": f"MOCK-{i}",
            "prior_exposure": False,
            "financial_conflict": False,
            "author_conflict": False,
        }
        for i in range(3)
    ]
    assert ivr.screen_mock_reviewers(*rows) == "synthetic assignment screen passed"
    if precondition == "shared_identity":
        rows[2]["id"] = rows[0]["id"]
    else:
        rows[1][precondition] = True
    with pytest.raises(ValueError):
        ivr.screen_mock_reviewers(*rows)


def test_sparse_missing_and_repeated_occurrences():
    args = (4, 7, 4, 0, 1, 0, 0.04)
    r = ivr.sensitivity(*args, runs=20)
    assert r == ivr.sensitivity(*args, runs=20)
    assert not any(r["passes"].values())
    assert r["totals"]["empty_rank_runs"] == 20
    assert r["totals"]["claim_occurrences"] > r["totals"]["canonical_facts"]
    assert r["totals"]["unresolved_safety"] == r["totals"]["proposals"]


def test_unadjudicated_records_block_joint_simulation():
    r = ivr.sensitivity(3, 1, 1, 1, 0, 1, 0, runs=5)
    assert r["passes"]["joint"] == 0 and r["totals"]["unresolved_safety"] == 15
    observed = r["observed_simulation_family_bound"]
    assert observed["observed_affected_families_across_runs"] == 0
    assert observed["upper_95"] is None
    assert "complete_ascertainment" in observed["unmet"]
    assert r["hypothetical_zero_event_family_design"]["upper_95"] == pytest.approx(
        1 - 0.05 ** (1 / 3)
    )
    with pytest.raises(ValueError):
        ivr.sensitivity(0, 1, 1, 1, 0, 0, 0)


def test_simulation_never_passes_joint_without_all_gates():
    r = ivr.sensitivity(20, 5, 2, 0.5, 0, 0, 0.02, runs=30)
    assert r["passes"]["joint"] <= min(r["passes"].values())
    assert r["totals"]["priority_slots"] <= r["totals"]["proposals"]


def test_missing_pin_envelope(custody):
    manifest, source, inventory = custody
    r = ivr.reconcile(manifest, cal.seal(source), cal.seal(inventory), None)
    assert r.state == ivr.State.UNVERIFIED


def test_engineering_pass_does_not_clear_any_operational_prerequisite(custody):
    from p4_review_gate import Decision, Outcome

    decision = Decision(Outcome.PASS, (), (), (), "{}")
    result = ivr.readiness(reconciliation=check(custody), synthetic_result=decision)
    assert result["operational_readiness"] == "BLOCKED"
    assert result["engineering_instruments_available"] == "available"
    assert set(result["prerequisites"].values()) == {"pending"}
    offered = replace(decision, operational_approval=True)
    rejected = ivr.readiness(synthetic_result=offered)
    assert "invalid_synthetic_decision" in rejected["issues"]


@pytest.mark.parametrize(
    "unmet",
    [
        None,
        "zero_observed_events",
        "independent_families",
        "complete_ascertainment",
        "common_family_rate",
    ],
)
def test_conditional_family_bound(unmet):
    conditions = dict.fromkeys(
        (
            "zero_observed_events",
            "independent_families",
            "complete_ascertainment",
            "common_family_rate",
        ),
        True,
    )
    if unmet:
        conditions[unmet] = False
    bound = ivr.zero_event_family_bound(60, **conditions)
    if unmet:
        assert bound["upper_95"] is None
        assert bound["status"] == "not_applicable" and bound["unmet"] == [unmet]
    else:
        assert bound["upper_95"] == pytest.approx(1 - 0.05 ** (1 / 60))
        assert bound["status"] == "applicable_under_stated_assumptions"


def test_observed_nonzero_suppresses_bound_even_when_detection_complete():
    r = ivr.sensitivity(*ivr.SCENARIOS[0])
    observed = r["observed_simulation_family_bound"]
    assert observed["observed_affected_families_across_runs"] > 0
    assert observed["unmet"] == ["zero_observed_events"]
    assert observed["upper_95"] is None
    assert r["hypothetical_zero_event_family_design"]["upper_95"] is not None


def test_observed_complete_zero_event_run_has_conditional_bound():
    r = ivr.sensitivity(3, 1, 1, 1, 0, 0, 0, runs=1)
    observed = r["observed_simulation_family_bound"]
    assert observed["observed_affected_families_across_runs"] == 0
    assert observed["upper_95"] == pytest.approx(1 - 0.05 ** (1 / 3))
    assert all(observed["assumptions"].values())
