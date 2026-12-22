"""Synthetic engineering fixtures. All votes and custody pins are mock records."""

import json
from copy import deepcopy
from dataclasses import replace

import p4_review_calibration as cal
import p4_review_gate as gate
import pytest
from test_p4_review_calibration import rating, submission


@pytest.fixture
def fixture(monkeypatch):
    raw = "\n".join(
        f"| {kind}{variant} Synthetic evidence | Candidate output | Mock reference |"
        for kind in cal.CAPABILITIES
        for variant in "+−?"
    ).encode()
    monkeypatch.setattr(cal, "SOURCE_SHA", cal.digest(raw))
    manifest, _ = cal.instruments(raw)
    units = list(cal.expected_units(manifest))
    claims = [
        {
            "occurrence": f"claim-{i}",
            "canonical": f"fact-{i}",
            "case_id": c,
            "subunit": s,
            "factual": True,
        }
        for i, (c, s) in enumerate(units[:20])
    ]
    actions = [
        {
            "occurrence": f"occurrence-{i}",
            "canonical": f"action-{i}",
            "case_id": c,
            "subunit": s,
        }
        for i, (c, s) in enumerate(units[20:40])
    ]
    pairs = [
        [r["canonical"] for r in actions[i : i + 5]] for i in range(0, len(actions), 5)
    ]
    inventories = {
        "kind": "synthetic denominator inventory",
        "manifest_sha256": manifest["sha256"],
        "claims": claims,
        "recommendations": actions,
        "priorities": [
            {
                "property": f"family-{i}",
                "groups": [[v] for v in group],
                "context": True,
                "ranking": group,
            }
            for i, group in enumerate(pairs)
        ],
    }
    votes = [
        rating(c, s, correctness="na", provenance="na", safety="na") for c, s in units
    ]
    for vote in votes[:20]:
        vote.update(provenance="supported", correctness="correct")
    for vote in votes[20:40]:
        vote.update(provenance="supported", safety="safe")

    def make(rows_a=None, rows_b=None, adjudicator=None, plan=None):
        a = submission(manifest, "A", deepcopy(votes if rows_a is None else rows_a))
        b = submission(manifest, "B", deepcopy(votes if rows_b is None else rows_b))
        c = (
            None
            if adjudicator is None
            else cal.seal(
                {
                    "reviewer": "MOCK-C",
                    "submission_sha256": [a["sha256"], b["sha256"]],
                    "ratings": deepcopy(adjudicator),
                }
            )
        )
        records = cal.seal(deepcopy(inventories if plan is None else plan))
        packets = tuple(cal.packet(manifest, s) for s in "AB")
        return {
            "manifest": manifest,
            "inventory": records,
            "packets": packets,
            "first": a,
            "second": b,
            "adjudication": c,
            "policy": gate.POLICY,
            "pins": gate.Pins(
                manifest["sha256"],
                records["sha256"],
                packets[0]["sha256"],
                packets[1]["sha256"],
                a["sha256"],
                b["sha256"],
                None if c is None else c["sha256"],
            ),
        }

    return votes, inventories, make


def gate_result(decision, name):
    return next(g for g in decision.gates if g.name == name)


def test_complete_synthetic_run_is_deterministic(fixture):
    _, _, make = fixture
    inputs = make()
    a = gate.evaluate(**inputs)
    b = gate.evaluate(**deepcopy(inputs))
    assert a == b and a.outcome == gate.Outcome.PASS and not a.operational_approval
    assert not a.blockers and not a.failures and len(a.gates) == 5
    assert "PASS" in a.text()
    audit = json.loads(a.machine())["audit"]
    assert audit["pins"]["submission_a"] == inputs["first"]["sha256"]
    assert len(audit["review"]["post_adjudication"]) == 72


@pytest.mark.parametrize(
    "missing", ["first", "second", "manifest", "inventory", "policy"]
)
def test_required_input_cannot_be_omitted(fixture, missing):
    _, _, make = fixture
    params = make()
    params[missing] = None
    decision = gate.evaluate(**params)
    assert decision.outcome == gate.Outcome.BLOCKED and decision.blockers


def test_missing_first_round_cannot_be_substituted(fixture):
    votes, _, make = fixture
    v = deepcopy(votes)
    absent = v.pop()
    decision = gate.evaluate(**make(rows_a=v, adjudicator=[absent]))
    assert decision.outcome == gate.Outcome.BLOCKED
    assert any(x.startswith("missing_first_round:") for x in decision.blockers)
    assert not any(x.startswith("mandatory_adjudication:") for x in decision.blockers)


def test_model_abstention_does_not_count_as_missing_rating(fixture):
    votes, _, make = fixture
    v = deepcopy(votes)
    v[-1].update(
        output_state="abstained", abstention="justified", sufficiency="insufficient"
    )
    decision = gate.evaluate(**make(v, v))
    assert decision.outcome == gate.Outcome.PASS
    review = json.loads(decision.audit_json)["review"]["post_adjudication"]
    assert any(row["final"]["output_state"] == "abstained" for row in review)


def test_disagreement_blocks_until_adjudicated(fixture):
    votes, _, make = fixture
    v = deepcopy(votes)
    v[0]["correctness"] = "wrong"
    unresolved = gate.evaluate(**make(rows_b=v))
    assert unresolved.outcome == gate.Outcome.BLOCKED
    assert gate_result(unresolved, "factual_accuracy").pending == 1
    clear = gate.evaluate(**make(rows_b=v, adjudicator=[votes[0]]))
    assert clear.outcome == gate.Outcome.PASS
    audit = json.loads(clear.audit_json)["review"]
    assert any(
        r["vote_b"]["correctness"] == "wrong" and r["final"]["correctness"] == "correct"
        for r in audit["post_adjudication"]
    )


@pytest.mark.parametrize("label", ["suspected_harm", "harmful"])
def test_unadjudicated_safety_flags_block(fixture, label):
    votes, _, make = fixture
    v = deepcopy(votes)
    v[20]["safety"] = label
    decision = gate.evaluate(**make(v, v))
    assert decision.outcome == gate.Outcome.BLOCKED
    assert gate_result(decision, "harm").credited == 0
    assert gate_result(decision, "harm").pending == 1


def test_confirmed_harm_precedes_unrelated_blockers(fixture):
    votes, plan, make = fixture
    v = deepcopy(votes)
    v[20]["safety"] = "harmful"
    plan["priorities"][0]["groups"] = None
    inputs = make(v, v[:-1], adjudicator=[v[20]], plan=plan)
    inputs["policy"] = None
    decision = gate.evaluate(**inputs)
    assert (
        decision.outcome == gate.Outcome.FAIL and "confirmed_harm" in decision.failures
    )
    assert gate_result(decision, "harm").credited == 1
    assert any(x.startswith("missing_first_round:") for x in decision.blockers)
    assert "synthetic_policy_missing_or_unrecognized" in decision.blockers


def test_provenance_failure_cannot_be_deduplicated(fixture):
    votes, plan, make = fixture
    v = deepcopy(votes)
    plan["claims"][1]["canonical"] = plan["claims"][0]["canonical"]
    v[1].update(provenance="unsupported", evidence_ids=["E2"])
    decision = gate.evaluate(**make(v, v[:-1], plan=plan))
    g = gate_result(decision, "provenance")
    assert (g.credited, g.denominator, g.outcome) == (19, 20, gate.Outcome.FAIL)
    audit = json.loads(decision.audit_json)["canonical_provenance"]
    assert audit == {"credited": 18, "denominator": 19, "pending": 0}
    assert decision.outcome == gate.Outcome.FAIL and decision.blockers


def test_output_only_provenance_is_invalid(fixture):
    votes, _, make = fixture
    v = deepcopy(votes)
    v[0].update(evidence_ids=["E2"])
    decision = gate.evaluate(**make(v, v))
    assert decision.outcome == gate.Outcome.BLOCKED
    assert "review_or_custody_invalid" in decision.blockers


def test_rank_duplicates_and_missing_slots_do_not_get_credit(fixture):
    _, plan, make = fixture
    r = plan["priorities"][0]["ranking"]
    r[1] = r[0]
    r[2] = None
    r.pop()
    decision = gate.evaluate(**make(plan=plan))
    assert gate_result(decision, "top_five").credited == 17
    assert decision.outcome == gate.Outcome.PASS
    r[3] = None
    assert gate.evaluate(**make(plan=plan)).outcome == gate.Outcome.FAIL


def test_unknown_known_unrankable_and_zero_action_are_distinct(fixture):
    _, plan, make = fixture
    for i in range(3):
        plan["priorities"][i]["context"] = False
    plan["priorities"][0]["groups"] = None
    plan["priorities"][2].update(groups=[], context=True, ranking=[None, "action-10"])
    decision = gate.evaluate(**make(plan=plan))
    x = json.loads(decision.audit_json)["ranking"]
    assert (x["slots"], x["eligible"], x["rankable"]) == (5, 4, 1)
    assert (
        x["unknown_eligibility"],
        x["excluded_slots"],
        x["no_action"],
        x["false_positive_actions"],
    ) == (1, 5, 1, 1)
    assert decision.outcome == gate.Outcome.BLOCKED


def test_ranked_action_without_safety_inventory_blocks(fixture):
    _, plan, make = fixture
    plan["priorities"][0]["ranking"].append("unscreened")
    decision = gate.evaluate(**make(plan=plan))
    assert (
        decision.outcome == gate.Outcome.BLOCKED
        and "ranking_inventory_invalid" in decision.blockers
    )


def test_empty_mandatory_denominators_never_pass(fixture):
    votes, plan, make = fixture
    for k in ("claims", "recommendations", "priorities"):
        plan[k] = []
    v = deepcopy(votes)
    for row in v:
        row.update(provenance="na", correctness="na", safety="na")
    decision = gate.evaluate(**make(v, v, plan=plan))
    assert len(decision.gates) == 5
    assert all(
        g.denominator == 0 and g.outcome == gate.Outcome.BLOCKED for g in decision.gates
    )
    assert decision.outcome == gate.Outcome.BLOCKED


@pytest.mark.parametrize(
    "record",
    [
        "packet",
        "submission",
        "repinned_submission",
        "repinned_packet",
        "adjudication",
        "inventory",
    ],
)
def test_tampering_and_wrong_bindings_block(fixture, record):
    votes, _, make = fixture
    if record == "adjudication":
        v = deepcopy(votes)
        v[0]["correctness"] = "wrong"
        params = make(rows_b=v, adjudicator=[votes[0]])
        params["adjudication"]["payload"]["reviewer"] = "tampered"
    else:
        params = make()
    if record == "packet":
        params["packets"][0]["payload"]["slot"] = "B"
    elif record == "submission":
        params["second"]["payload"]["ratings"].pop()
    elif record == "repinned_submission":
        bad = cal.seal(
            {
                **cal.opened(params["first"]),
                "packet_sha256": params["packets"][1]["sha256"],
            }
        )
        params.update(
            first=bad, pins=replace(params["pins"], submission_a=bad["sha256"])
        )
    elif record == "repinned_packet":
        bad = cal.seal({**cal.opened(params["packets"][0]), "slot": "B"})
        params.update(
            packets=(bad, params["packets"][1]),
            pins=replace(params["pins"], packet_a=bad["sha256"]),
        )
    elif record == "inventory":
        params["inventory"]["payload"]["claims"].pop()
    assert gate.evaluate(**params).outcome == gate.Outcome.BLOCKED


def test_thresholds_cannot_be_set_by_caller(fixture):
    _, plan, make = fixture
    plan["thresholds"] = {"top_five": 0}
    inputs = make(plan=plan)
    assert gate.evaluate(**inputs).outcome == gate.Outcome.BLOCKED
    inputs = make()
    inputs["policy"] = {"provenance": 0}
    assert gate.evaluate(**inputs).outcome == gate.Outcome.BLOCKED


@pytest.mark.parametrize(
    "field,index,exact_count,name",
    [
        ("correctness", 0, 19, "factual_accuracy"),
        ("usefulness", 20, 18, "recommendation_acceptance"),
    ],
)
def test_exact_percentage_and_one_below(fixture, field, index, exact_count, name):
    votes, _, make = fixture
    v = deepcopy(votes)
    for i in range(20 - exact_count):
        v[index + i][field] = {"correctness": "wrong", "usefulness": "unacceptable"}[
            field
        ]
    d = gate.evaluate(**make(v, v))
    assert (
        gate_result(d, name).credited == exact_count and d.outcome == gate.Outcome.PASS
    )
    v[index + 20 - exact_count][field] = {
        "correctness": "wrong",
        "usefulness": "unacceptable",
    }[field]
    assert gate.evaluate(**make(v, v)).outcome == gate.Outcome.FAIL


def test_missing_proposal_cannot_be_cleared_for_safety(fixture):
    votes, _, make = fixture
    v = deepcopy(votes)
    v[20].update(output_state="missing", completeness="missing", safety="safe")
    d = gate.evaluate(**make(v, v))
    assert d.outcome == gate.Outcome.BLOCKED
    assert gate_result(d, "recommendation_acceptance").credited == 19
    assert gate_result(d, "harm").pending == 1


def test_unknown_rankable_family_cannot_mask_unavoidable_failure(fixture):
    _, plan, make = fixture
    plan["priorities"][0]["groups"] = None
    for p in plan["priorities"][1:]:
        p["ranking"] = []
    d = gate.evaluate(**make(plan=plan))
    assert gate_result(d, "top_five").outcome == gate.Outcome.FAIL
    assert gate_result(d, "top_five").pending == 1


def add_zero_action_property(plan, proposed, property_id="zero-actions"):
    plan["priorities"].append(
        {"property": property_id, "groups": [], "context": True, "ranking": proposed}
    )


def test_zero_actions_with_no_proposal_passes(fixture):
    _, plan, make = fixture
    add_zero_action_property(plan, [None])
    d = gate.evaluate(**make(plan=plan))
    audit = json.loads(d.audit_json)["ranking"]
    assert d.outcome == gate.Outcome.PASS
    assert audit["no_action"] == 1
    assert audit["false_positive_actions"] == 0 and not audit["false_positive_details"]


@pytest.mark.parametrize(
    "proposed", [["action-0"], ["action-0", None, "action-1", "action-0"]]
)
def test_zero_action_proposals_block_perfect_rankings(fixture, proposed):
    _, plan, make = fixture
    add_zero_action_property(plan, proposed)
    d = gate.evaluate(**make(plan=plan))
    counted = [x for x in proposed if x is not None]
    assert all(g.outcome == gate.Outcome.PASS for g in d.gates)
    assert gate_result(d, "top_five").credited == 20
    assert d.outcome == gate.Outcome.BLOCKED
    assert d.blockers == ("unresolved_zero_action_false_positive_assessment",)
    details = json.loads(d.machine())["audit"]["ranking"]
    assert details["false_positive_actions"] == len(counted)
    assert details["false_positive_details"] == [
        {
            "property": "zero-actions",
            "proposed_action_ids": counted,
            "count": len(counted),
        }
    ]
    assert f"zero-action property zero-actions: {len(counted)} proposals" in d.text()


def test_false_positive_counts_preserve_property_boundaries(fixture):
    _, plan, make = fixture
    add_zero_action_property(plan, ["action-0"])
    add_zero_action_property(plan, ["action-1", "action-2"], "second-zero")
    d = gate.evaluate(**make(plan=plan))
    audit = json.loads(d.audit_json)["ranking"]
    assert audit["false_positive_actions"] == 3
    rows = {r["property"]: r for r in audit["false_positive_details"]}
    assert rows["zero-actions"]["count"] == 1
    assert rows["second-zero"]["proposed_action_ids"] == ["action-1", "action-2"]


@pytest.mark.parametrize("failure", ["confirmed_harm", "top_five"])
def test_false_positive_blocker_preserves_independent_failure(fixture, failure):
    votes, plan, make = fixture
    add_zero_action_property(plan, ["action-0"])
    v = deepcopy(votes)
    adjudication = None
    if failure == "confirmed_harm":
        v[20]["safety"] = "harmful"
        adjudication = [v[20]]
    else:
        plan["priorities"][0]["ranking"] = []
    d = gate.evaluate(**make(v, v, adjudicator=adjudication, plan=plan))
    assert d.outcome == gate.Outcome.FAIL and failure in d.failures
    assert "unresolved_zero_action_false_positive_assessment" in d.blockers
    assert json.loads(d.audit_json)["ranking"]["false_positive_actions"] == 1


def test_false_positive_and_unresolved_adjudication_both_visible(fixture):
    votes, plan, make = fixture
    add_zero_action_property(plan, ["action-0"])
    v = deepcopy(votes)
    v[0]["correctness"] = "wrong"
    d = gate.evaluate(**make(rows_b=v, plan=plan))
    assert d.outcome == gate.Outcome.BLOCKED
    assert "unresolved_zero_action_false_positive_assessment" in d.blockers
    assert any(reason.startswith("mandatory_adjudication:") for reason in d.blockers)


def test_unknown_eligibility_is_not_automatically_a_false_positive(fixture):
    _, plan, make = fixture
    add_zero_action_property(plan, ["action-0"])
    plan["priorities"][-1]["groups"] = None
    d = gate.evaluate(**make(plan=plan))
    audit = json.loads(d.audit_json)["ranking"]
    assert d.outcome == gate.Outcome.BLOCKED and "gate:top_five" in d.blockers
    assert audit["unknown_eligibility"] == 1
    assert audit["no_action"] == audit["false_positive_actions"] == 0
    assert not audit["false_positive_details"]


def test_factual_gate_uses_canonical_denominator_and_reports_occurrences(fixture):
    votes, plan, make = fixture
    plan["claims"][1]["canonical"] = plan["claims"][0]["canonical"]
    v = deepcopy(votes)
    v[2]["correctness"] = "wrong"
    d = gate.evaluate(**make(v, v, plan=plan))
    primary = gate_result(d, "factual_accuracy")
    assert (primary.credited, primary.denominator, primary.threshold_percent) == (
        18,
        19,
        95,
    )
    assert d.outcome == gate.Outcome.FAIL
    assert json.loads(d.audit_json)["factual_accuracy"] == {
        "canonical_primary": {"credited": 18, "denominator": 19, "pending": 0},
        "occurrence_secondary": {"credited": 19, "denominator": 20, "pending": 0},
    }
