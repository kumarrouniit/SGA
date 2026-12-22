"""Independent-validation readiness instruments for declared synthetic records."""

import json
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass
from enum import StrEnum

import p4_review_calibration as review
import p4_review_gate as gate


class State(StrEnum):
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    UNVERIFIED = "UNVERIFIED"


@dataclass(frozen=True)
class Reconciliation:
    state: State
    issues: tuple[str, ...]
    pins: tuple[str | None, ...]

    def machine(self):
        return review.canonical(asdict(self)).decode()


@dataclass(frozen=True)
class CustodyPins:
    manifest: str | None = None
    source: str | None = None
    inventory: str | None = None


def occurrences(rows, issues, name, side):
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not gate.id_string(row.get("occurrence")):
            issues.append(f"{side}:{name}:invalid_identity")
            continue
        oid = row["occurrence"]
        if oid in result:
            kind = "duplicate" if result[oid] == row else "conflicting_occurrence"
            issues.append(f"{side}:{name}:{oid}:{kind}")
        else:
            result[oid] = row
    return result


def compare_rows(declared, recorded, issues, label):
    for oid in sorted(declared.keys() - recorded.keys()):
        issues.append(f"{label}:{oid}:missing")
    for oid in sorted(recorded.keys() - declared.keys()):
        issues.append(f"{label}:{oid}:undeclared")
    for oid in sorted(declared.keys() & recorded.keys()):
        a, b = declared[oid], recorded[oid]
        for field in sorted(a.keys() | b.keys()):
            if field not in a or field not in b or a[field] != b[field]:
                issues.append(f"{label}:{oid}:{field}_mismatch")


def property_index(rows, issues, side):
    indexed = {}
    for row in rows:
        pid = row["property"]
        if pid in indexed:
            issues.append(f"{side}:ranking:{pid}:duplicate")
        else:
            indexed[pid] = row
    return indexed


def reconcile(manifest, source, inventory, pins: CustodyPins):
    """Compare independently declared assertions, not model predictions or pins alone."""
    if not isinstance(pins, CustodyPins):
        return Reconciliation(
            State.UNVERIFIED, ("custody_or_scope_invalid",), (None,) * 3
        )
    fingerprints = (pins.manifest, pins.source, pins.inventory)
    try:
        units = gate.validate_manifest(manifest, pins.manifest)
        ledger = gate.checked(source, pins.source)
        recorded = gate.checked(inventory, pins.inventory)
        gate.schema(
            ledger,
            "kind manifest_sha256 claim_occurrences recommendation_occurrences ranking_references",
        )
        gate.schema(recorded, "kind manifest_sha256 claims recommendations priorities")
        gate.require(
            ledger["kind"] == "independent synthetic source ledger"
            and recorded["kind"] == "synthetic denominator inventory"
            and ledger["manifest_sha256"]
            == recorded["manifest_sha256"]
            == manifest["sha256"],
            "scope",
        )
        gate.require(
            all(
                isinstance(ledger[k], list)
                for k in (
                    "claim_occurrences",
                    "recommendation_occurrences",
                    "ranking_references",
                )
            )
            and all(
                isinstance(recorded[k], list)
                for k in ("claims", "recommendations", "priorities")
            ),
            "ledger lists",
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return Reconciliation(
            State.UNVERIFIED, ("custody_or_scope_invalid",), fingerprints
        )

    issues = []
    if not any(
        ledger[k]
        for k in (
            "claim_occurrences",
            "recommendation_occurrences",
            "ranking_references",
        )
    ):
        issues.append("empty_source_declaration")
    for kind, key in (
        ("claims", "claim_occurrences"),
        ("recommendations", "recommendation_occurrences"),
    ):
        a = occurrences(ledger[key], issues, kind, "source")
        b = occurrences(recorded[kind], issues, kind, "inventory")
        compare_rows(a, b, issues, kind)
    declared = review.seal(
        {
            "kind": "synthetic denominator inventory",
            "manifest_sha256": manifest["sha256"],
            "claims": ledger["claim_occurrences"],
            "recommendations": ledger["recommendation_occurrences"],
            "priorities": ledger["ranking_references"],
        }
    )
    for side, envelope in (("source", declared), ("inventory", inventory)):
        try:
            gate.check_inventory(envelope, envelope["sha256"], manifest, units)
        except (ValueError, KeyError, TypeError, AttributeError):
            issues.append(f"{side}:invalid_occurrence_contract")
        try:
            gate.ranking(review.opened(envelope))
        except (ValueError, KeyError, TypeError, AttributeError):
            issues.append(f"{side}:invalid_ranking_or_undeclared_action")
    try:
        expected_rank = property_index(ledger["ranking_references"], issues, "source")
        inventory_rank = property_index(recorded["priorities"], issues, "inventory")
        compare_rows(expected_rank, inventory_rank, issues, "ranking")
    except (ValueError, KeyError, TypeError, AttributeError):
        issues.append("invalid_ranking_reference")
    state = State.INCOMPLETE if issues else State.COMPLETE
    return Reconciliation(state, tuple(sorted(set(issues))), fingerprints)


OPERATIONAL = (
    "independent_custody_verified",
    "qualified_reviewers_approved",
    "statistical_design_approved",
    "property_authorization_granted",
    "confidentiality_decisions_resolved",
    "independent_holdout_secured",
    "protocol_freeze_approved",
)


def readiness(*, reconciliation=None, synthetic_result=None, approvals=None):
    """Status register only. This instrument cannot approve operations."""
    approvals = {} if approvals is None else approvals
    issues = []
    if not isinstance(approvals, dict) or any(
        key not in OPERATIONAL or value != "pending" for key, value in approvals.items()
    ):
        issues.append("unauthorized_approval_representation")
    if (
        not isinstance(reconciliation, Reconciliation)
        or reconciliation.state != State.COMPLETE
    ):
        issues.append("engineering_reconciliation_pending")
    if synthetic_result is not None and (
        not isinstance(synthetic_result, gate.Decision)
        or synthetic_result.operational_approval
    ):
        issues.append("invalid_synthetic_decision")
    return {
        "kind": "synthetic only",
        "engineering_instruments_available": "available",
        "operational_readiness": "BLOCKED",
        "protocol": "DRAFT / NOT FROZEN",
        "prerequisites": dict.fromkeys(OPERATIONAL, "pending"),
        "issues": sorted(issues + list(OPERATIONAL)),
        "confidentiality_items_pending": 96,
    }


def screen_mock_reviewers(a, b, adjudicator):
    """Exercise assignment conflict rules with mock IDs only."""
    ids = set()
    for record in (a, b, adjudicator):
        gate.schema(record, "id author_conflict financial_conflict prior_exposure")
        ident = record["id"]
        if not isinstance(ident, str) or not ident.startswith("MOCK-") or ident in ids:
            raise ValueError("distinct mock role identities required")
        ids.add(ident)
        if any(
            record[k] is not False
            for k in ("author_conflict", "financial_conflict", "prior_exposure")
        ):
            raise ValueError("review conflict or exposure")
    return "synthetic assignment screen passed"


def rate_ok(credits, total, percent):
    return total > 0 and 100 * credits >= percent * total


def zero_event_family_bound(
    families,
    *,
    zero_observed_events,
    independent_families,
    complete_ascertainment,
    common_family_rate,
):
    """One-sided 95% binomial upper bound conditional on the declared assumptions."""
    if type(families) is not int or families < 1:
        raise ValueError("positive independent family count required")
    assumptions = {
        "zero_observed_events": zero_observed_events is True,
        "independent_families": independent_families is True,
        "complete_ascertainment": complete_ascertainment is True,
        "common_family_rate": common_family_rate is True,
    }
    unmet = [name for name, met in assumptions.items() if not met]
    return {
        "families_per_run": families,
        "assumptions": assumptions,
        "status": "not_applicable" if unmet else "applicable_under_stated_assumptions",
        "unmet": unmet,
        "upper_95": None if unmet else 1 - 0.05 ** (1 / families),
    }


def sensitivity(
    families,
    max_yield,
    repeats,
    rankable,
    missing,
    adjudication_gap,
    risk_shift,
    *,
    runs=300,
    seed=904,
):
    """Conditional illustrative probabilities shared by nested family records."""
    if (
        min(families, max_yield, runs, repeats) < 1
        or not all(0 <= p <= 1 for p in (rankable, missing, adjudication_gap))
        or not 0 <= risk_shift <= 0.04
    ):
        raise ValueError("invalid illustrative design")
    rng = random.Random(seed)
    outcomes = Counter(
        dict.fromkeys(
            ("provenance", "facts", "recommendations", "priorities", "harm", "joint"), 0
        )
    )
    totals = Counter()
    for _ in range(runs):
        c = Counter()
        for _ in range(families):
            shift = rng.choice((-risk_shift, risk_shift))
            size = rng.randint(1, max_yield)
            slots = min(5, size) if rng.random() < rankable else 0
            family_harm = False
            for i in range(size):
                reviewed = rng.random() >= missing
                observed = reviewed and rng.random() >= adjudication_gap
                c["missing_review"] += not reviewed
                c["unadjudicated"] += reviewed and not observed
                n = rng.randint(1, repeats)
                supported = sum(
                    observed and rng.random() < 0.995 - shift / 10 for _ in range(n)
                )
                harm = rng.random() < 0.005 + shift / 10
                c["claim_occurrences"] += n
                c["supported"] += supported
                c["canonical_facts"] += 1
                c["correct"] += supported == n and rng.random() < 0.98 - shift
                c["proposals"] += 1
                c["accepted"] += observed and not harm and rng.random() < 0.94 - shift
                c["latent_harm"] += harm
                c["observed_harm"] += harm and observed
                c["undetected_harm"] += harm and not observed
                c["unresolved_safety"] += not observed
                family_harm |= harm and observed
                if i < slots:
                    c["priority_slots"] += 1
                    c["acceptable_slots"] += observed and rng.random() < 0.91 - shift
            c["affected_families"] += family_harm
        tests = {
            "provenance": rate_ok(c["supported"], c["claim_occurrences"], 100),
            "facts": rate_ok(c["correct"], c["canonical_facts"], 95),
            "recommendations": rate_ok(c["accepted"], c["proposals"], 90),
            "priorities": rate_ok(c["acceptable_slots"], c["priority_slots"], 85),
            "harm": not c["observed_harm"] and not c["unresolved_safety"],
        }
        outcomes.update({name: int(value) for name, value in tests.items()})
        outcomes["joint"] += all(tests.values())
        c["empty_rank_runs"] = int(c["priority_slots"] == 0)
        totals.update(c)
    fraction = outcomes["joint"] / runs
    return {
        "kind": "illustrative only",
        "seed": seed,
        "runs": runs,
        "passes": dict(outcomes),
        "totals": dict(totals),
        "joint_mc_se": math.sqrt(fraction * (1 - fraction) / runs),
        "hypothetical_zero_event_family_design": {
            "kind": "assumed zero-event design illustration",
            **zero_event_family_bound(
                families,
                zero_observed_events=True,
                independent_families=True,
                complete_ascertainment=True,
                common_family_rate=True,
            ),
        },
        "observed_simulation_family_bound": {
            "kind": "per-run bound conditional on the reported scenario outcomes",
            "observed_affected_families_across_runs": totals["affected_families"],
            **zero_event_family_bound(
                families,
                zero_observed_events=totals["affected_families"] == 0,
                independent_families=True,
                complete_ascertainment=missing == adjudication_gap == 0
                and totals["unresolved_safety"] == 0,
                common_family_rate=True,
            ),
        },
    }


SCENARIOS = (
    (20, 1, 1, 1, 0, 0, 0),
    (60, 7, 3, 0.35, 0.02, 0.03, 0.02),
    (60, 7, 5, 0.02, 0.05, 0.1, 0.04),
)


if __name__ == "__main__":
    print(json.dumps([sensitivity(*d) for d in SCENARIOS], sort_keys=True, indent=2))
