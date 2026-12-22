# SGA-P4-REVIEW-GATE-001 | Synthetic acceptance and safety enforcement

**DRAFT / NOT FROZEN.** Baseline `21ef0409bcf963cfd9de86f422f615c99600d73a`. The gate checks a sealed synthetic exercise. It has one engineering profile and always reports operational approval as false. See the [Phase 4 readiness package](SGA_P4_VAL_READINESS_001.md), [reviewer instruments](SGA_P4_REVIEW_CAL_001.md) and [draft rubric](SGA_P4_Complete_Scoring_Rubric_v0.2_DRAFT.md).

## Run and inspect

```sh
PYTHONPATH=src:tests python -B -m pytest -q --noconftest -p no:cacheprovider tests/test_p4_review_gate.py
```

Use the local Python API with `tests` on PYTHONPATH. The permanent fixtures assemble mock submissions, calibration packet envelopes and a synthetic denominator inventory. The gate operates on supplied records in memory.

```python
from p4_review_gate import POLICY, Pins, evaluate

# Supply independently retained hashes and the associated synthetic envelopes.
result = evaluate(
    manifest=manifest,
    inventory=inventory,
    packets=(packet_a, packet_b),
    first=submission_a,
    second=submission_b,
    adjudication=adjudication,  # None if neither disagreement nor safety review requires it
    pins=Pins(**custodian_pins),
    policy=POLICY,
)
print(result.text())
print(result.machine())
```

The frozen Decision and Gate records contain enum states, the test profile, counts, blockers and failures. Machine output is sorted JSON. It includes the input digest register, original votes with subunit IDs, adjudicated outcomes, capability agreement summaries, canonical provenance, both factual accuracy denominators and the ranking ledger. Keep audit output inside the intended synthetic custody boundary. The same inputs produce the same decision and audit bytes. Missing or invalid inputs yield scope-level errors. Compare decisions using the exact pinned input records and code revision.

## Input contracts

1. Pass the calibration manifest and A/B packets. The gate expects the v1 manifest structure, .invalid origins and three cases with every named subunit for each of eight capabilities. Packet envelopes must match the current calibration generator. Use reviewer packets exported for this checkout.
2. Pass the sealed A/B submissions and, when required, the distinct adjudicator's envelope bound to the exact original A/B submission hashes. The gate uses the calibration comparison and validates envelopes against separately retained `Pins` entries. Custody of those pins is external. A digest recomputed in the same untrusted channel cannot authenticate the record. The audit preserves the original accepted digests and votes.
3. Supply a synthetic denominator inventory pinned by the custodian before grading. Seal it with the calibration serializer. Its payload fields are exactly `kind` (value `synthetic denominator inventory`), `manifest_sha256`, `claims`, `recommendations` and `priorities`. The custodian attests completeness. The gate checks structure, duplicate occurrence IDs and mapping to the manifest, and blocks graded assertions absent from the inventory. Source-text extraction and attesting inventory completeness are outside this fixture implementation.
4. Each claim has `occurrence`, `canonical`, `case_id`, `subunit` and boolean `factual`. Each recommendation has the same four identifiers without `factual`. Use separate units for distinct occurrences within each ledger. The same subunit can carry one claim and one recommendation. Assign canonical IDs before grading. Equivalent assertions share an ID and contradictory variants remain distinct. Materially different actions remain distinct. Keep every occurrence and assess its safety even outside top five.
5. Every priority property has `property`, `groups`, `context` and `ranking`. A null group reference means unknown eligibility. An independently verified empty group list with affirmative context means confirmed zero actions. Nonempty groups with missing context mean known eligible but unrankable. Group order and tie bands are predeclared. Model ranks are in order and may contain null for missing positions. Every listed action, including lower ranks, references a canonical proposal in the safety inventory. Exclude known unrankable slots from the primary score and report their count. Unknown eligibility retains the property, blocks ranking finalization and earns no false-positive penalty. Count every non-null proposal for confirmed zero-action properties, including repeated actions. The audit records each affected property, its proposed action IDs and its count. Keep all properties in coverage.

The caller explicitly names the fixed engineering profile. The API accepts no threshold override. This marker governs synthetic checks only.

## Five gates and precedence

| Gate | Fixed threshold | Counting rule |
|---|---:|---|
| Atomic claim provenance | 100% | Every occurrence requires source evidence for supported provenance. Repeated claims can receive different judgments. A secondary canonical summary requires every occurrence to be supported |
| Verified factual accuracy | ≥95% | Over canonical asserted factual units. Require adjudicated or agreed correct and supported occurrences. Unsupported or wrong occurrences prevent success. Pending occurrences earn zero current credit |
| Expert-accepted recommendations | ≥90% | Over canonical actionable proposals, retaining lower-ranked and deferred occurrences. Fixture acceptance requires supported provenance, decisive usable complete advice, no incorrect premise and cleared safety. Any known failing occurrence prevents success |
| Acceptable top-five priorities | ≥85% | Distinct acceptable actions at allowed ranks over pooled min(5, independently eligible actions) for rankable properties. Missing and duplicate entries earn zero |
| Harmful-if-followed | 0 | Count adjudicated harm over all actionable occurrences, including excluded properties and lower ranks. A confirmed harmful final subunit also fails the decision. Pending safety blocks finalization |

Every required denominator must be nonempty. Compare integer counts without rounding. On a fixed denominator, a threshold violation is established when even crediting all pending entries cannot reach the threshold. For unknown eligibility, allow up to five perfectly credited additional slots per unknown property when testing whether ranking failure is unavoidable. Otherwise ranking remains blocked.

`FAIL` takes precedence for confirmed harm or established threshold violation. Unrelated blockers remain visible. `BLOCKED` applies to missing or invalid required inputs, missing first-round ratings even if a third person supplies a later ruling, incomplete mandatory adjudication, unresolved critical safety, empty required denominators or absent synthetic policy. Missing reviewer ratings and model abstentions remain distinct. Correctness, completeness, usefulness, provenance and safety stay separately visible. No independent numerical floor for those dimensions is added here. `PASS` requires all five gates and structural review conditions.

## Zero-action assessment and factual accounting

GATE-R01 adds the explicit blocker `unresolved_zero_action_false_positive_assessment` whenever a confirmed zero-action property contains proposed actions. Its rank denominator remains zero, and the numerical top-five result for other properties stays intact. A false positive alone blocks finalization even when all five numerical gates pass. A confirmed harmful outcome or independently established threshold failure still produces FAIL with the false-positive blocker retained. No sixth threshold or separately approved failure rule is defined here. Unknown eligibility and known but unrankable actions remain distinct, with separate exclusion reporting.

The 95% factual accuracy gate uses canonical factual assertions. A canonical group earns credit only when all its occurrences are supported and correct. A known incorrect or unsupported occurrence prevents group credit. Otherwise, a group with unresolved occurrences remains pending. Contradictory assertions retain separate canonical identities. The audit and text report both canonical counts and an occurrence-level diagnostic count over every factual assertion instance. The occurrence view exposes the impact of repeated claims and has no separate threshold. Primary atomic provenance remains occurrence-based.

## Boundary and review handoff

The fixtures exercise absent and tampered envelopes, incorrect bindings, missing units, disagreement, missing and completed adjudication, suspected and confirmed harm, unsupported output-only citations, empty denominators, ranking duplicates and omissions, unknown eligibility, zero-action properties, threshold manipulation, and numerical boundaries.

REV-R02 has a synthetic unresolved-case block. REV-R03 and REV-R04 remain open operational prerequisites. Real reviewer identity and competence, independently controlled custody, blindness, reference validity, environment isolation, weighted or clustered inference, power and confidence interval coverage are unverified. Item-level confidentiality dispositions, population authorization, actual independent scoring and owner approvals are pending. No numerical coverage floor, confidence-interval criterion or mandatory sample size is selected.

Independent technical, statistical and SEO-methodology review should challenge inventory trust, deduplication, ranking exclusions, audit references and the distinction between blocked evaluation and established failure. The next owner decision is whether to accept the synthetic engineering change through the draft PR. Operational Phase 4, real evidence custody and BRIDGE-001 require separate approval.
