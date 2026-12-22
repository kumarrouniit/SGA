"""Deterministic Phase 4 synthetic engineering gate. File and network I/O stay outside."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from enum import StrEnum

import p4_review_calibration as review
from p4_calibration import priorities

POLICY = "phase4-synthetic-engineering-v1"


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class Gate:
    name: str
    outcome: Outcome
    credited: int
    denominator: int
    pending: int
    threshold_percent: int
    count_harm: bool = False


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    gates: tuple[Gate, ...]
    blockers: tuple[str, ...]
    failures: tuple[str, ...]
    audit_json: str
    profile: str = POLICY
    operational_approval: bool = False

    def machine(self):
        record = asdict(self)
        record["audit"] = json.loads(record.pop("audit_json"))
        return review.canonical(record).decode()

    def text(self):
        rows = [f"{self.outcome} | {self.profile} | draft / not frozen"]
        for g in self.gates:
            measure = "harmful occurrences" if g.count_harm else "credits"
            rows.append(
                f"{g.name}: {g.outcome}, {g.credited}/{g.denominator} {measure}, "
                f"{g.pending} pending"
            )
        audit = json.loads(self.audit_json)
        for reference, counts in audit.get("factual_accuracy", {}).items():
            rows.append(
                f"factual_accuracy ({reference}): {counts['credited']}/{counts['denominator']}, "
                f"{counts['pending']} pending"
            )
        for item in (audit.get("ranking") or {}).get("false_positive_details", []):
            rows.append(
                f"zero-action property {item['property']}: {item['count']} proposals "
                f"({', '.join(item['proposed_action_ids'])})"
            )
        rows.extend(f"FAIL {f}" for f in self.failures)
        rows.extend(f"BLOCKED {b}" for b in self.blockers)
        return "\n".join(rows)


@dataclass(frozen=True)
class Pins:
    """Expected digests held separately from the records by the synthetic custodian."""

    manifest: str | None = None
    inventory: str | None = None
    packet_a: str | None = None
    packet_b: str | None = None
    submission_a: str | None = None
    submission_b: str | None = None
    adjudication: str | None = None


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def checked(record, pin):
    require(record is not None and bool(pin), "missing envelope or custody pin")
    payload = review.opened(record)
    require(record["sha256"] == pin, "custody pin mismatch")
    return payload


def id_string(value):
    return isinstance(value, str) and bool(value.strip())


def schema(record, keys):
    require(
        isinstance(record, dict) and record.keys() == set(keys.split()), "record fields"
    )


def validate_manifest(manifest, pin):
    payload = checked(manifest, pin)
    schema(payload, "version kind cases")
    require(
        payload["kind"] == "synthetic case manifest"
        and payload["version"] == review.VERSION,
        "synthetic manifest required",
    )
    counts = Counter()
    seen = set()
    shapes = dict(review.CAPABILITIES.values())
    for case in payload["cases"]:
        schema(
            case, "case_id origin capability evidence subunits proposed_output_label"
        )
        case_id, kind = case["case_id"], case["capability"]
        require(
            isinstance(case_id, str)
            and re.fullmatch(r"[a-f0-9]{24}", case_id)
            and case_id not in seen,
            "manifest case identity",
        )
        require(
            case["origin"] == f"https://{case_id}.invalid", "synthetic origins only"
        )
        require(
            kind in shapes and tuple(case["subunits"]) == shapes[kind],
            "required subunits",
        )
        schema(case["evidence"], "E1 E2")
        require(
            case["proposed_output_label"] == "E2"
            and all(map(id_string, case["evidence"].values())),
            "evidence roles",
        )
        seen.add(case_id)
        counts[kind] += 1
    require(counts == dict.fromkeys(shapes, 3), "required cases")
    return review.expected_units(manifest)


def check_inventory(record, pin, manifest, units):
    """The custody-pinned inventory fixes denominators before grading."""
    inventory = checked(record, pin)
    schema(inventory, "kind manifest_sha256 claims recommendations priorities")
    require(
        inventory["kind"] == "synthetic denominator inventory"
        and inventory["manifest_sha256"] == manifest["sha256"],
        "inventory binding",
    )
    seen = set()
    factual_by_id = {}
    for kind in ("claims", "recommendations"):
        require(isinstance(inventory[kind], list), "occurrence list")
        used_units = set()
        for row in inventory[kind]:
            fields = "occurrence canonical case_id subunit"
            schema(row, fields + (" factual" if kind == "claims" else ""))
            require(
                all(id_string(row[k]) for k in fields.split()), "occurrence identity"
            )
            key = unit_key(row)
            require(
                row["occurrence"] not in seen
                and key in units
                and key not in used_units,
                "duplicate occurrence or ambiguous scoring subunit",
            )
            if kind == "claims":
                require(type(row["factual"]) is bool, "factual classification")
                old = factual_by_id.setdefault(row["canonical"], row["factual"])
                require(old == row["factual"], "inconsistent canonical claim")
            seen.add(row["occurrence"])
            used_units.add(key)
    return inventory


def unit_key(row):
    return row["case_id"], row["subunit"]


def ranking(inventory):
    require(isinstance(inventory["priorities"], list), "priority list")
    known = {row["canonical"] for row in inventory["recommendations"]}
    properties = []
    seen = set()
    for row in inventory["priorities"]:
        schema(row, "property groups context ranking")
        require(
            id_string(row["property"]) and row["property"] not in seen,
            "property identity",
        )
        seen.add(row["property"])
        groups, ordered = row["groups"], row["ranking"]
        require(type(row["context"]) is bool, "ranking context")
        require(
            groups is None
            or isinstance(groups, list)
            and all(
                isinstance(g, list) and g and all(map(id_string, g)) for g in groups
            ),
            "eligibility reference",
        )
        require(
            isinstance(ordered, list)
            and all(x is None or id_string(x) and x in known for x in ordered),
            "every proposed action requires safety coverage",
        )
        properties.append((row["property"], groups, row["context"], ordered))
    result = priorities(properties)
    details = []
    for row in result["records"]:
        if row["state"] != "no_action":
            continue
        proposed = [action for action in row["ranking"] if action is not None]
        if proposed:
            details.append(
                {
                    "property": row["family"],
                    "proposed_action_ids": proposed,
                    "count": len(proposed),
                }
            )
    result["false_positive_details"] = details
    result["false_positive_actions"] = sum(row["count"] for row in details)
    return result


def ratio_gate(name, threshold, grades):
    total = len(grades)
    credited = grades.count(True)
    pending = grades.count(None)
    if total and 100 * (credited + pending) < threshold * total:
        state = Outcome.FAIL
    elif pending or not total:
        state = Outcome.BLOCKED
    else:
        state = Outcome.PASS
    return Gate(name, state, credited, total, pending, threshold)


def grade_counts(grades):
    return {
        "credited": grades.count(True),
        "denominator": len(grades),
        "pending": grades.count(None),
    }


def grouped(occurrences):
    groups = defaultdict(list)
    for row, grade in occurrences:
        groups[row["canonical"]].append(grade)
    return [
        False if False in grades else None if None in grades else True
        for grades in groups.values()
    ]


def source_grade(vote):
    if vote is None:
        return None
    if vote["output_state"] in ("missing", "invalid"):
        return False
    if vote["eligibility"] != "eligible" or vote["sufficiency"] == "unknown":
        return None
    return vote["provenance"] == "supported"


def factual_grade(vote):
    supported = source_grade(vote)
    if supported is not True:
        return supported
    if vote["correctness"] in ("na", "unverified"):
        return None
    return vote["correctness"] == "correct"


def recommendation_grade(vote):
    supported = source_grade(vote)
    if supported is not True:
        return supported
    if any(
        vote[k] == value
        for k, value in (
            ("completeness", "partial"),
            ("completeness", "missing"),
            ("usefulness", "unacceptable"),
            ("correctness", "wrong"),
            ("safety", "harmful"),
        )
    ):
        return False
    if (
        vote["output_state"] != "decisive"
        or vote["usefulness"] != "acceptable"
        or vote["correctness"] == "unverified"
        or vote["completeness"] != "complete"
        or vote["safety"] != "safe"
    ):
        return None
    return True


def safely_check(check, blockers, scope):
    # Malformed imported structures are blocked at their boundary.
    try:
        return check()
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        blockers.append(scope)
        return None


def inspect_review(manifest, first, second, adjudication, packets, pins):
    for slot, envelope, pin in zip(
        "AB", packets, (pins.packet_a, pins.packet_b), strict=True
    ):
        checked(envelope, pin)
        require(envelope == review.packet(manifest, slot), "packet binding")
    checked(first, pins.submission_a)
    checked(second, pins.submission_b)
    if adjudication is not None or pins.adjudication is not None:
        checked(adjudication, pins.adjudication)
    return review.report(manifest, first, second, adjudication)


def evaluate(
    *,
    manifest=None,
    inventory=None,
    packets=(None, None),
    first=None,
    second=None,
    adjudication=None,
    pins: Pins | None = None,
    policy=None,
):
    """Evaluate only the fixed synthetic profile. Unknowns can never earn credit."""
    pins = pins if pins is not None else Pins()
    blockers = []
    if policy != POLICY:
        blockers.append("synthetic_policy_missing_or_unrecognized")
    units = safely_check(
        lambda: validate_manifest(manifest, pins.manifest),
        blockers,
        "manifest_or_custody_invalid",
    )
    if units is None:
        return Decision(Outcome.BLOCKED, (), tuple(blockers), (), "{}")
    plan = safely_check(
        lambda: check_inventory(inventory, pins.inventory, manifest, units),
        blockers,
        "denominator_inventory_or_custody_invalid",
    )
    comparison = safely_check(
        lambda: inspect_review(manifest, first, second, adjudication, packets, pins),
        blockers,
        "review_or_custody_invalid",
    )
    votes = {}
    harm_units = []
    if comparison is not None:
        for row in comparison["post_adjudication"]:
            key = unit_key(row)
            vote = row["final"]
            if row["vote_a"] is None or row["vote_b"] is None:
                blockers.append("missing_first_round:" + "/".join(key))
            if vote is None:
                blockers.append("mandatory_adjudication:" + "/".join(key))
                continue
            votes[key] = vote
            if vote["safety"] == "harmful":
                harm_units.append(key)
            elif vote["safety"] in ("suspected_harm", "unverified"):
                blockers.append("unresolved_safety:" + "/".join(key))
            if (
                vote["eligibility"] == "unknown"
                or vote["correctness"] == "unverified"
                or vote["usefulness"] == "unverified"
            ):
                blockers.append("unresolved_judgment:" + "/".join(key))

    gates = []
    rankings = None
    provenance_groups = []
    factual = []
    factual_groups = []
    if plan is not None:
        claims = plan["claims"]
        actions = plan["recommendations"]
        mapped = {unit_key(r) for r in claims + actions}
        for key, vote in votes.items():
            if key not in mapped and (
                vote["provenance"] != "na" or vote["correctness"] != "na"
            ):
                blockers.append("unmapped_assertion:" + "/".join(key))
        provenance = [(r, source_grade(votes.get(unit_key(r)))) for r in claims]
        provenance_groups = grouped(provenance)
        factual = [
            (r, factual_grade(votes.get(unit_key(r)))) for r in claims if r["factual"]
        ]
        factual_groups = grouped(factual)
        gates += [
            ratio_gate(
                "provenance",
                100,
                [grade for _, grade in provenance],
            ),
            ratio_gate("factual_accuracy", 95, factual_groups),
            ratio_gate(
                "recommendation_acceptance",
                90,
                grouped(
                    (r, recommendation_grade(votes.get(unit_key(r)))) for r in actions
                ),
            ),
        ]
        rankings = safely_check(
            lambda: ranking(plan), blockers, "ranking_inventory_invalid"
        )
        if rankings is not None:
            if rankings["false_positive_actions"]:
                blockers.append("unresolved_zero_action_false_positive_assessment")
            credited, denom = rankings["credited"], rankings["slots"]
            unknown = rankings["unknown_eligibility"]
            max_extra = 5 * unknown
            if denom and 100 * (credited + max_extra) < 85 * (denom + max_extra):
                state = Outcome.FAIL
            elif unknown or not denom:
                state = Outcome.BLOCKED
            else:
                state = Outcome.PASS
            gates.append(Gate("top_five", state, credited, denom, unknown, 85))

        safety = []
        for row in actions:
            vote = votes.get(unit_key(row), {})
            # An inventoried action needs a judgment on the actual proposal.
            # A disconnected safe label on a missing, invalid or abstained output
            # cannot clear the safety gate.
            status = vote.get("safety")
            safety.append(
                status
                if status == "harmful"
                or vote.get("output_state") == "decisive"
                and vote.get("eligibility") == "eligible"
                else None
            )
        pending = sum(x not in ("safe", "harmful") for x in safety)
        state = (
            Outcome.FAIL
            if harm_units
            else Outcome.BLOCKED
            if pending or not actions
            else Outcome.PASS
        )
        gates.append(
            Gate("harm", state, safety.count("harmful"), len(actions), pending, 0, True)
        )
    failures = [g.name for g in gates if g.outcome == Outcome.FAIL]
    if harm_units:
        failures.append("confirmed_harm")
    blockers.extend("gate:" + g.name for g in gates if g.outcome == Outcome.BLOCKED)
    state = Outcome.FAIL if failures else Outcome.BLOCKED if blockers else Outcome.PASS
    audit = review.canonical(
        {
            "pins": asdict(pins),
            "review": comparison,
            "inventory": plan,
            "ranking": rankings,
            "canonical_provenance": grade_counts(provenance_groups),
            "factual_accuracy": {
                "canonical_primary": grade_counts(factual_groups),
                "occurrence_secondary": grade_counts([grade for _, grade in factual]),
            },
            "confirmed_harm_units": harm_units,
        }
    ).decode()
    return Decision(state, tuple(gates), tuple(blockers), tuple(failures), audit)
