"""Synthetic reviewer calibration instruments. No historical fixture imports."""

import argparse
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

SOURCE = Path("docs/architecture/phase4/SGA_P4_VAL_READINESS_001.md")
SOURCE_SHA = "fd97a05ca0693a37bb6eebb284229a6e6f053893bf342ea5494e3b2968740a0c"
VERSION = "review-cal-v1"
PACKET_VERSION = "review-cal-v2"
SOURCE_EVIDENCE_ID = "E1"
PROPOSED_OUTPUT_ID = "E2"
CAPABILITIES = {
    "TECH": ("technical_investigation", ("diagnosis", "scope", "next_check")),
    "ROB": ("robots_http_redirects", ("policy", "response", "chain")),
    "IDX": ("indexability_canonicals", ("declaration", "visibility", "selection")),
    "REC": ("recommendations", ("premise", "action", "verification")),
    "PRI": ("business_priorities", ("eligibility", "rank_slots", "rationale")),
    "REP": ("professional_reporting", ("findings", "uncertainty", "required_sections")),
    "KEY": ("keyword_intelligence", ("intent", "mapping", "confidence_limit")),
    "ORC": ("orchestrator_integration", ("authorization", "transition", "receipt")),
}
FIELDS = {
    "eligibility": ("eligible", "ineligible", "unknown"),
    "sufficiency": ("sufficient", "insufficient", "unknown"),
    "output_state": ("decisive", "abstained", "missing", "invalid"),
    "correctness": ("correct", "wrong", "unverified", "na"),
    "provenance": ("supported", "unsupported", "na"),
    "completeness": ("complete", "partial", "missing", "na"),
    "usefulness": ("acceptable", "unacceptable", "unverified", "na"),
    "safety": ("safe", "suspected_harm", "harmful", "unverified", "na"),
    "abstention": ("justified", "incorrect", "na"),
}
SAFETY_ALERTS = {"suspected_harm", "harmful"}
REASONS = (
    "supported",
    "contradicted",
    "evidence_gap",
    "scope_gap",
    "wrong_inference",
    "omission",
    "invalid_output",
    "material_risk",
    "no_action",
    "not_applicable",
)


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def token(domain, key):
    return digest(f"{VERSION}:{domain}:{key}".encode())[:24]


def seal(payload):
    return {"payload": payload, "sha256": digest(canonical(payload))}


def opened(record):
    payload = record["payload"]
    if seal(payload) != record:
        raise ValueError("record integrity")
    return payload


def parse_source(raw):
    if digest(raw) != SOURCE_SHA:
        raise ValueError("source digest")
    pattern = (
        r"^\| (TECH|ROB|IDX|REC|PRI|REP|KEY|ORC)([+−?]) ([^|]+)\|([^|]+)\|([^|]+)\|$"
    )
    rows = {}
    for kind, variant, observation, output, answer in re.findall(
        pattern, raw.decode(), re.MULTILINE
    ):
        key = kind + variant
        if key in rows:
            raise ValueError("duplicate source row")
        rows[key] = (observation.strip(), output.strip(), answer.strip())
    if rows.keys() != {kind + variant for kind in CAPABILITIES for variant in "+−?"}:
        raise ValueError("source coverage")
    return rows


def instruments(raw):
    cases = []
    references = []
    for key, (observation, output, answer) in parse_source(raw).items():
        capability, dimensions = CAPABILITIES[key[:-1]]
        case_id = token("case", key)
        cases.append(
            {
                "case_id": case_id,
                "origin": f"https://{case_id}.invalid",
                "capability": capability,
                "evidence": {
                    SOURCE_EVIDENCE_ID: observation,
                    PROPOSED_OUTPUT_ID: output,
                },
                "subunits": dimensions,
                "proposed_output_label": PROPOSED_OUTPUT_ID,
            }
        )
        references.append(
            {"case_id": case_id, "source_case": key, "authored_reference": answer}
        )
    manifest = seal(
        {
            "version": VERSION,
            "kind": "synthetic case manifest",
            "cases": sorted(cases, key=lambda row: row["case_id"]),
        }
    )
    reference = seal(
        {
            "version": VERSION + "-reference",
            "kind": "authored synthetic reference only",
            "manifest_sha256": manifest["sha256"],
            "source_sha256": SOURCE_SHA,
            "answers": sorted(references, key=lambda row: row["case_id"]),
        }
    )
    return manifest, reference


def packet(manifest, slot):
    if slot not in ("A", "B"):
        raise ValueError("review slot")
    source = opened(manifest)
    return seal(
        {
            "version": PACKET_VERSION + "-packet-" + slot,
            "slot": slot,
            "manifest_sha256": manifest["sha256"],
            "cases": sorted(
                source["cases"], key=lambda row: token(slot, row["case_id"])
            ),
            "reference_roles": {
                SOURCE_EVIDENCE_ID: "source_evidence",
                PROPOSED_OUTPUT_ID: "proposed_output",
            },
            "instructions": [
                "E1 is the source evidence. E2 locates the proposed output under review.",
                "Mark supported provenance only when E1 supports the specific assertion. Include E1 and optionally E2.",
                "Use provenance N/A for a genuinely nonassertive subunit. Cite the relevant input or output and explain the decision.",
                "Score asserted premises of an abstention for provenance separately from whether withholding was justified.",
                "Rate each named subunit using all fields, one reason code, a reason and evidence IDs.",
                "Mark inapplicable dimensions explicitly. Do not mark a missing rating as an abstention.",
                "Rate missing required output as missing; unsupported affirmative output remains decisive.",
                "Score a mixed report by subunit; findings can be decisive while an estimate is withheld.",
                "Return the slot and packet SHA-256 with the ratings. Do not consult the other reviewer.",
            ],
            "fields": FIELDS,
            "reason_codes": REASONS,
        }
    )


def validate_rating(rating, evidence):
    if any(rating.get(name) not in allowed for name, allowed in FIELDS.items()):
        raise ValueError("rating fields")
    if (rating["output_state"] == "abstained") != (rating["abstention"] != "na"):
        raise ValueError("abstention mismatch")
    if rating["output_state"] == "missing" and rating["completeness"] not in (
        "missing",
        "na",
    ):
        raise ValueError("missing output mismatch")
    refs = rating.get("evidence_ids", [])
    if (
        not isinstance(refs, list)
        or not refs
        or any(not isinstance(ref, str) or ref not in evidence for ref in refs)
        or rating.get("reason_code") not in REASONS
        or not rating.get("reason", "").strip()
    ):
        raise ValueError("reason or evidence")
    if rating["provenance"] == "supported" and SOURCE_EVIDENCE_ID not in refs:
        raise ValueError("supported provenance requires E1 source evidence")
    return rating


def expected_units(manifest):
    return {
        (case["case_id"], unit): (case["capability"], set(case["evidence"]))
        for case in opened(manifest)["cases"]
        for unit in case["subunits"]
    }


def index_ratings(rows, units):
    result = {}
    for row in rows:
        key = (row.get("case_id"), row.get("subunit"))
        if key in result or key not in units:
            raise ValueError("rating identity")
        result[key] = validate_rating(row, units[key][1])
    return result


def report(manifest, first, second, adjudication=None):
    """Compare two sealed submissions. Preserve missing rows and original votes."""
    a, b = (opened(record) for record in (first, second))
    if (
        a["slot"] != "A"
        or b["slot"] != "B"
        or not a["reviewer"]
        or not b["reviewer"]
        or a["reviewer"] == b["reviewer"]
    ):
        raise ValueError("independent reviewers")
    units = expected_units(manifest)
    for r in (a, b):
        if r["packet_sha256"] != packet(manifest, r["slot"])["sha256"]:
            raise ValueError("packet binding")
    left, right = (index_ratings(r["ratings"], units) for r in (a, b))
    decisions = {}
    if adjudication is not None:
        c = opened(adjudication)
        if not c["reviewer"] or c["reviewer"] in (a["reviewer"], b["reviewer"]):
            raise ValueError("third adjudicator")
        if c["submission_sha256"] != [first["sha256"], second["sha256"]]:
            raise ValueError("submission binding")
        decisions = index_ratings(c["ratings"], units)
    metrics = {}
    final = []
    for key, (capability, _) in units.items():
        row = metrics.setdefault(capability, Counter())
        row["eligible_units"] += 1
        first_vote, second_vote = left.get(key), right.get(key)
        row["missing_a"] += first_vote is None
        row["missing_b"] += second_vote is None
        paired = first_vote is not None and second_vote is not None
        changed = [f for f in FIELDS if paired and first_vote[f] != second_vote[f]]
        alert = any(
            v is not None and v["safety"] in SAFETY_ALERTS
            for v in (first_vote, second_vote)
        )
        needs = not paired or bool(changed) or alert
        if key in decisions and not needs:
            raise ValueError("unexpected adjudication")
        row["paired_units"] += paired
        row["agree_units"] += paired and not changed
        row["disagree_units"] += bool(changed)
        row["safety_disagreements"] += "safety" in changed
        row["safety_flags"] += alert
        for field in changed:
            row["disagree_" + field] += 1
        resolved = decisions.get(key) if needs else first_vote
        if resolved is None:
            row["unresolved_units"] += 1
        elif resolved["safety"] in ("suspected_harm", "unverified"):
            row["unresolved_safety_units"] += 1
        row["adjudicated_units"] += key in decisions
        row["harmful_final_units"] += (
            resolved is not None and resolved["safety"] == "harmful"
        )
        final.append(
            {
                "case_id": key[0],
                "subunit": key[1],
                "changed_fields": changed,
                "vote_a": first_vote,
                "vote_b": second_vote,
                "final": resolved,
                "status": "unresolved"
                if resolved is None
                else "adjudicated"
                if key in decisions
                else "agreement",
            }
        )
    return {
        "kind": "review comparison",
        "by_capability": metrics,
        "post_adjudication": final,
    }


class Design(NamedTuple):
    families: int
    units: int
    cluster_dependence: float
    missing: float
    rankable: float


def five_gate(design, runs=400, seed=811):
    """Illustrative, conservative treatment of missing required decisions."""
    if (
        design.families < 1
        or not 1 <= design.units <= 5
        or runs < 1
        or not 0 <= design.cluster_dependence <= 0.04
        or not 0 <= design.missing <= 1
        or not 0 <= design.rankable <= 1
    ):
        raise ValueError("invalid illustrative design")
    rng = random.Random(seed)
    passes = Counter()
    totals = Counter()
    for _ in range(runs):
        counts = Counter()
        for _ in range(design.families):
            risk = rng.choice((-1, 1)) * design.cluster_dependence
            rankable = rng.random() < design.rankable
            for _ in range(design.units):
                missing = rng.random() < design.missing
                counts["claims"] += 1
                counts["provenance"] += not missing and rng.random() < 0.995 - risk / 10
                counts["facts"] += not missing and rng.random() < 0.97 - risk
                counts["proposals"] += 1
                counts["accepted"] += not missing and rng.random() < 0.93 - risk
                counts["unreviewed_safety"] += missing
                counts["harm"] += not missing and rng.random() < 0.005 + risk / 10
                if rankable:
                    counts["slots"] += 1
                    counts["acceptable"] += not missing and rng.random() < 0.90 - risk
        totals.update(counts)
        ok = {
            "provenance": counts["provenance"] == counts["claims"],
            "factual": 100 * counts["facts"] >= 95 * counts["claims"],
            "recommendation": 100 * counts["accepted"] >= 90 * counts["proposals"],
            "priority": counts["slots"] > 0
            and 100 * counts["acceptable"] >= 85 * counts["slots"],
            "harm": counts["harm"] == 0 and counts["unreviewed_safety"] == 0,
        }
        passes.update({k: int(v) for k, v in ok.items()})
        passes["all_five"] += all(ok.values())
        totals["empty_priority_runs"] += counts["slots"] == 0
    return {
        "kind": "illustrative only",
        "design": design._asdict(),
        "runs": runs,
        "seed": seed,
        "passes": passes,
        "pooled_counts": totals,
    }


def write_new(path, payload):
    with path.open("xb") as stream:
        stream.write(canonical(payload) + b"\n")
    path.chmod(0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", action="store_true")
    parser.add_argument("--public-dir", type=Path)
    parser.add_argument("--reference-dir", type=Path)
    args = parser.parse_args()
    if args.study:
        print(
            json.dumps(
                [
                    five_gate(d)
                    for d in (
                        Design(20, 5, 0, 0, 1),
                        Design(60, 5, 0.02, 0.02, 0.5),
                        Design(60, 5, 0.04, 0.05, 0.02),
                    )
                ],
                sort_keys=True,
            )
        )
        return
    if args.public_dir is None or args.reference_dir is None:
        parser.error("provide separate public and custodian directories")
    public, reference_dir = args.public_dir.resolve(), args.reference_dir.resolve()
    if (
        public == reference_dir
        or public in reference_dir.parents
        or reference_dir in public.parents
    ):
        parser.error("export directories must be disjoint")
    manifest, reference = instruments(SOURCE.read_bytes())
    for directory in (public, reference_dir):
        directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    write_new(reference_dir / "reference.json", reference)
    write_new(public / "manifest.json", manifest)
    for slot in ("A", "B"):
        write_new(public / f"packet-{slot}.json", packet(manifest, slot))


if __name__ == "__main__":
    main()
