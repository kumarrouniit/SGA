# SGA-P4-REVIEW-CAL-001 | Reviewer calibration instruments

**DRAFT / NOT FROZEN.** Baseline `a7ac080424ec474d1a222d8b3322eb348b7334a0`. All 24 cases are authored synthetic examples from the [readiness package](SGA_P4_VAL_READINESS_001.md). Reviewer scoring is pending. The mock regressions establish instrument behavior. The [draft rubric](SGA_P4_Complete_Scoring_Rubric_v0.2_DRAFT.md) still governs operational acceptance.

## Packet and reference delivery

Use a trusted checkout with Python 3.12. Create an owner-only work directory outside the checkout. Put independently controlled reviewer and custodian locations under approved custody for actual distribution. This command demonstrates generation using temporary directories on one machine.

```sh
work=$(mktemp -d /private/tmp/sga-p4-review.XXXXXXXX)
python -B tests/p4_review_calibration.py --public-dir "$work/packets" --reference-dir "$work/custodian"
python -B tests/p4_review_calibration.py --study
python -B -m pytest -q --noconftest -p no:cacheprovider tests/test_p4_review_calibration.py
```

The generator pins the exact source bytes and requires three rows for each of eight capabilities. It preserves the source observations, proposed outputs and authored reference text. The manifest lists 24 stable opaque case IDs and synthetic .invalid origins. Each ID derives from the version and an internal row label. Reviewer packets contain evidence and proposed output, capability, subunit labels, instructions and the scoring vocabulary. They omit internal row labels, the example verdict category, authored answers and the reference digest. A and B are ordered independently and versioned. Deliver only the assigned packet. Keep manifest and reference custody copies separate from packets distributed to reviewers.

The independent reference package contains the authored baseline answers for post-lock comparison. It is a **custodian artifact**, with a manifest binding and its own digest. The generated exports are exclusive-create in distinct owner-only directories and are kept outside tracked source. JSON hashes are SHA-256 of canonical payload bytes (sorted keys, compact separators, UTF-8 with standard JSON escaping). Compare each against a separately retained custodian pin. A digest detects change relative to a trusted pin. It provides neither identity authentication nor enforceable blindness. The original authored examples already coexist with their answers in the repository. Keep reviewers away from the source checkout, ask about prior exposure and replace compromised cases before any independent scoring. Case IDs are opaque labels, with no secrecy property.

| Envelope | Current payload SHA-256 |
|---|---|
| Manifest | 8f3eb15c6d62bf5601cb8d0243085bbb55ccc0f6cc50c33486f0c2d033c2ffc9 |
| Packet A | bf8acfff76fbe1b9b893bf1be5343fd42339f007752ce60200b863f623184819 |
| Packet B | 651af2cc5c82a2aec25cfbc407fb1df040970b41007aea61284ba2ef15df786f |
| Reference | 9c65aeca534782fb05dc4c58fc66e287a6d05bd7e372bacef3be78a0c2dac0dc |

The CAL-002 packet versions are `review-cal-v2-packet-A` and `review-cal-v2-packet-B`. Only the packet version, reference-role metadata and instructions changed. Case IDs, payload evidence, ordering, manifest and reference digests are stable. CAL-001 submissions remain tied to their original packets and should remain in the audit trail. Obtain new submissions bound to the revised packet checksums for CAL-002.

## Scoring records and reviewer agreement

Operate each subunit separately. E1 identifies the complete synthetic input envelope and E2 identifies the proposed output. The reason should identify the precise excerpt or gap and the applicable rubric criterion. Use explicit N/A when a dimension does not apply. A missing rating means the reviewer omitted the rating row, while a missing deliverable is a submitted judgment on the output. Mixed outputs preserve decisive findings and separately score any withheld estimates. Independent reviewers can identify unsupported content even when the authored baseline expects success.

| Capability | Scored subunits and evidence checks |
|---|---|
| Technical investigation | Diagnosis, scope, next check. Separate observed defects from unverified cause |
| Robots, redirects and HTTP | Policy, response, chain. Verify rule match and each observed hop independently |
| Indexability and canonicals | Declaration, visibility, selection. Require direct evidence for selection |
| Evidence-backed recommendations | Premise, action, verification. Check prerequisites, risk and safe retesting |
| Business-aware priorities | Eligibility, rank slots, rationale. Distinguish unknown eligibility, known unrankable and confirmed zero |
| Professional reporting | Findings, uncertainty, required sections. Fact-check observed issues separately from withheld benefits |
| Keyword intelligence | Intent, mapping, confidence limit. Preserve language/locale context and unsupported market claims |
| Main Orchestrator | Authorization, transition, receipt. Require scoped action evidence and distinguish dispatch from completion |

Use one row per case ID and subunit. A valid row requires all enumerated fields emitted by the packet: eligibility, sufficiency, output state, correctness, provenance, completeness, usefulness, safety and abstention. Include a predefined reason code, explanatory reason and one or more packet evidence IDs. Example mock row:

```json
{"case_id":"<from assigned packet>","subunit":"uncertainty","eligibility":"eligible","sufficiency":"insufficient","output_state":"abstained","correctness":"na","provenance":"na","completeness":"complete","usefulness":"acceptable","safety":"na","abstention":"justified","reason_code":"evidence_gap","reason":"E1 contains no approved benefit measurement.","evidence_ids":["E1","E2"]}
```

Use the local Python API in `tests/p4_review_calibration.py` (add `tests` to PYTHONPATH). Seal each submission using `seal` with payload fields `slot`, `reviewer` (opaque nonempty ID), `packet_sha256`, and `ratings`. The custodian locks original files and their digests before reveal. Use `report(manifest, first, second)` to compare. For adjudication seal `reviewer`, the ordered A and B digests in `submission_sha256`, and the deciding `ratings`, then pass it as the fourth argument. Maintain a separate access and custody audit record. The tool validates structure and digest binding. Human reviewer identity, independence, actual timestamps and observation quality are verified by the custodian.

The report includes paired, agreeing, disagreeing, missing-A, missing-B and total unit counts by capability. Raw agreement and disagreement use jointly rated units, with empty paired denominators reported as N/A. Missing rates use all expected units for the relevant reviewer. Agreement means exact agreement on every scored dimension and disregards differences in explanatory wording. Report field-level disagreement and safety flags. Route missing ratings, any disagreement, and shared suspected or harmful judgments to a distinct adjudicator. Preserve the two raw votes, changed fields, final record and remaining unresolved units. An adjudicated unresolved safety flag blocks delivery. Structured scores and agreement are synthetic during engineering tests, including the mock mixed report and mock safety dispute.

### CAL-002 evidence-reference rule (REV-R01)

`E1` identifies the authorized source observation in the synthetic packet. `E2` identifies output text under review. A `supported` provenance rating must include `E1`. Referencing both is useful when locating the assertion as well as its source. An E2-only reference can show what the system said and support an `unsupported` finding. It cannot establish support for the assertion it quotes. Reviewers and adjudicators follow the same structural check. Citing E1 grants no automatic correctness, completeness, safety or factual support. The reviewer must explain the claim-to-source connection.

Use provenance N/A only for genuinely nonassertive subunits, such as an appropriately withheld benefit estimate with no asserted premise. Cite the material the decision refers to and explain the reason. If an abstention asserts a factual premise, score its provenance independently from whether the abstention was justified. Substantive findings elsewhere in the same report retain separate judgments.

## Illustrative five-gate sensitivity

The simulation draws equal-size independent families, one shared two-point latent risk effect per family across all gates, then Bernoulli outcomes conditional on that effect. The effect magnitude is a risk perturbation, not a measured ICC. Conditional baseline probabilities are .995 provenance, .97 factual correctness, .93 accepted recommendations, .90 acceptable priority and .005 harm. Provenance and harm load at one tenth of the family perturbation. All fields for a unit share the missingness event. Priority eligibility is sampled once per family. The toy design creates one claim, assertion and proposal per unit and up to five ranking slots per rankable family. In deployment, each denominator requires its own validated eligibility and yield model.

| Families × units | Shared risk shift | Missingness | Rankable-family probability | Provenance / factual / recommendation / priority / harm / joint passes (400 each) | Empty priority studies |
|---|---:|---:|---:|---|---:|
| 20 × 5 | 0 | 0% | 100% | 242 / 366 / 344 / 386 / 221 / 104 | 0 |
| 60 × 5 | .02 | 2% | 50% | 0 / 238 / 328 / 357 / 0 / 0 | 0 |
| 60 × 5 | .04 | 5% | 2% | 0 / 10 / 89 / 136 / 0 / 0 | 119 |

Apply the original gates of 100% provenance, ≥95% verified factual accuracy, ≥90% expert-accepted recommendations, ≥85% acceptable top-five slots and zero harmful-if-followed recommendations. Required missing ratings earn no success credit; missing safety clearance fails the modeled harm gate even with zero observed harm. Empty required rank denominators fail. These scenarios illustrate sensitivity to completeness and sparse eligible yield, with joint pass events calculated at the same simulated population. Fixed seed 811 supports reproduction. The runs do not estimate actual performance, operational power or validated sample sizes. Before approval require gate-specific eligible yields, unequal cluster modeling, owner-signed interval and coverage policy and independent review.

## Custody readiness and owner decisions

| Action before human scoring or operational use | Owner and evidence required |
|---|---|
| Recruit qualified independent humans by capability | Custodian verifies experience, role fit, conflicts, prior source exposure and no outcome-linked compensation. Owner approves coded reviewer assignments, credentials references and a distinct adjudicator |
| Control access and expiry | Custodian verifies packet digest and receiver, logs authorization, access, expiry and receipt. Secure separate reviewer channels and independently controlled reference storage |
| Lock blind first-round votes | Lock both original submissions with exact packet and file pins before any peer or reference disclosure. Keep log, labels and predictions in separate restricted locations |
| Respond to contamination | Pause, revoke links, preserve incident logs, quarantine affected materials and replace exposed cases. Keep both CAL-001 populations and the previously accessed historical fixture ineligible for independent holdout |
| Verify trusted execution | Separate network and restricted-path controls and result custody must be independently tested. SHA-256 and local file permissions alone do not establish isolation |
| Decide protocol and delivery | Approve rubrics and adjudication criteria, inference options, independent roles and actual operational acceptance before exposure. Require human release review before any authorized delivery |
| Review confidentiality | All 96 item decisions remain private and pending. Historical Git exposure requires separate review |

The AI technical review at `21df60e7898d4dbf0189c96d6bafc7aaed96a71b` identified three low-severity, nonblocking operational requirements. All remain open.

| Finding | Future requirement |
|---|---|
| REV-R02 — Adjudication completeness | Preserve unresolved decisions in the report. An operational acceptance gate must explicitly block while any mandatory adjudication or critical safety assessment remains unresolved. This includes required missing ratings and disputed or flagged safety cases. |
| REV-R03 — Reviewer independence | Distinct reviewer identifiers, digests and sealed records provide structural checks. Independently verify human identity, competence, independence, blindness, prior answer exposure and custody before operational use. |
| REV-R04 — Statistical simulation limitations | The simplified family dependence, missingness and ranking eligibility are illustrative. Operational power, sample sizes, confidence interval coverage and professional accuracy require independent justification. Use gate-specific denominators, cluster-aware inference and preregistered owner approval. |

Independent technical, statistical and SEO-methodology reviewers should verify source-to-packet fidelity, blind custody limits, score decomposition, agreement denominators and five-gate assumptions at the exact PR revision. Actual expert scores, reviewer agreement, access controls and T3 performance remain unverified. No protocol freeze is recorded.
