# SGA-P4-IVR-001 | Independent validation readiness

**DRAFT / NOT FROZEN.** Base revision `d939a23016caa8e5ed4abef70e5a3bca1c0ee5ac`. Synthetic engineering instruments for independent technical, statistical, SEO-methodology and evidence-custody review. Actual human judgments, reviewer credentials, custody attestations and operational approval remain pending. See the [readiness package](SGA_P4_VAL_READINESS_001.md), [reviewer calibration](SGA_P4_REVIEW_CAL_001.md), and [review gate](SGA_P4_REVIEW_GATE_001.md).

## Reconciliation instrument

```sh
python -B -m pytest -q --noconftest -p no:cacheprovider tests/test_p4_ivr.py
python -B tests/p4_ivr.py
```

With `tests` on PYTHONPATH, use `p4_ivr.reconcile(manifest, source, inventory, pins)`. Use calibration envelopes. `CustodyPins` holds the three independently retained expected digests. The source payload declares `kind: independent synthetic source ledger`, `manifest_sha256`, `claim_occurrences`, `recommendation_occurrences` and `ranking_references`. Each occurrence uses the gate's scoped IDs. Claim records include an explicit boolean factual classification. Rank references preserve each property's context and eligibility reference and **all** positions, with nulls for missing outputs and lower ranks retained. Declare this ledger from source evidence separately from building the denominator inventory. Authors of the system under evaluation and model-produced outputs cannot serve as the independent authority for the expected ledger.

| Result | Meaning |
|---|---|
| COMPLETE | Pinned, scoped records agree and satisfy the existing inventory and ranking contracts |
| INCOMPLETE | Trusted records disagree, have conflicting or duplicate IDs, contain invalid references or omit an expected item |
| UNVERIFIED | Required envelopes, independent pins, provenance scope or input structure could not be verified |

The comparison checks identities and fields in both directions, verifies scope and mapping, and validates ranking action coverage against the recommendation inventory even for lower ranks. It preserves contradictory variants using the population's independently established canonical assignments. A verified inventory digest on its own has no effect on completeness. A matching pair of records proves agreement within the declared scope. Their semantic accuracy and the completeness of the independently declared ledger require separate custodian and method review. Each item-level issue is emitted in a deterministic JSON result. Use the gate independently for sealed rating outcomes.

## Custody instruments | Blank templates for authorized human completion

Retain this register in restricted, append-only custody outside the evaluation workspace. Keep artifacts referenced by version and a trusted external digest pin. File checksums provide integrity relative to the retained pin. Independent custody must authenticate roles, source, time and storage. An untrusted local checksum alone establishes none of these. Never place actual access details, reviewer names, protected file paths or approval signatures in the repository.

| Artifact or event | Required reference fields to fill |
|---|---|
| Source ledger | Opaque ledger ID `____`, version `____`, manifest scope/digest `____`, independently retained SHA-256 `____`, captured source reference `____`, extraction and completeness evidence `____` |
| Inventory and reconciliation | Opaque inventory ID `____`, version/digest `____`, source ledger pin `____`, mapping revision/digest `____`, reconciliation state and report digest `____` |
| Reviewer packets | Slot A/B `____`, packet version/digest `____`, manifest pin `____`, receiver's approved opaque ID `____`, packet separation check `____` |
| Locked submissions | Submission slot/digest `____`, packet pin `____`, qualified identity verification reference `____`, lock time and receipt `____` |
| Adjudication | Distinct adjudicator reference `____`, ordered original A and B pins `____`, rulings and rationale digest `____`, unresolved flags `____` |
| Access or exposure history | Event ID `____`, actor/role `____`, purpose/scope `____`, artifact pin `____`, time and expiry `____`, outcome/incident `____` |
| Version and lineage | Revision `____`, parent revision and digest `____`, change reason `____`, superseded scope `____`, authority `____` |

**Attestation template.** Role and verified identity reference `____`. Artifact version and trusted digest `____`. I attest only to the evidence and checks listed here `____`. Unresolved exceptions, prior exposure and limitations `____`. Decision and scope `____`. Date in UTC `____`. Signature via approved mechanism `____`. Independent verification and custodian receipt `____`. Separate author, custodian, grader, adjudicator and approving owner as their responsibilities require. All these fields remain blank in this milestone. Transfer a copy of the pinned manifest with a separate authorization reference and expiry, and retain the trusted pin separately.

## Independent reviewer readiness

| Capability | Minimum experience to verify before assignment |
|---|---|
| Technical investigation | Technical audits, root-cause evidence and counterexamples |
| Robots, redirects and HTTP | Policy matching, crawl access and chain troubleshooting |
| Indexability and canonicals | Indexing directives, canonical evidence and limits on selection claims |
| Evidence-backed recommendations | Safe technical remediation, prerequisites and verification criteria |
| Business-aware priorities | Business constraints, opportunity ranking, tie bands and no-action judgments |
| Professional reporting | Technical fact-checking, decision usefulness and evidence-preserving communication |
| Keyword intelligence | Search intent, market/locale and query-to-page review |
| Main Orchestrator | Workflow and authorization testing, state and evidence traceability |

The custodian verifies identity, qualification, availability and independence privately. Record conflict and prior-exposure decisions for each person and case. Exclude source or answer authors, contributors to the evaluated change, parties with outcome-linked interests, and anyone who has seen the answers. Use the synthetic conflict screen only to exercise the rule. Apply the same applicable domain qualifications to a distinct adjudicator.

1. Screen eligibility, authorizations, shared families, templates, scenarios, near duplicates and provenance before labeling. Each reviewer receives an assigned, de-identified packet with model identity hidden when practicable. Keep reviewer identities blinded to one another and case references, predictions and peers' labels out of first-round packets.
2. Lock both first-round records and their binding digests independently before opening the prediction lane. Report exact disagreement over jointly rated units, missing judgments over eligible units, field and safety disagreement, reviewer bandwidth and any amended judgments. Run calibration exercises separately to compare rubric interpretation. Do not convert calibration agreement into professional acceptance.
3. Have the third reviewer adjudicate missing required ratings, reference disputes and safety flags using bounded authorized evidence. Retain both pre-adjudication records, resulting scores and unresolved cases. Block operational acceptance while required or critical safety judgments are unresolved. Preserve negotiated transitions and reviewer scope in the access log.
4. On exposure or scope violation, revoke access, stop scoring, retain audit evidence and notify the custodian and owner. Quarantine affected cases and replace them with a newly screened, independently secured, separately versioned population. Record exclusions without deleting prior records. The authored synthetic cases, the historical previously accessed holdout fixture and both CAL-001 populations are ineligible for independent holdout use.

## Five-gate planning study

Run `python -B tests/p4_ivr.py` with the repository's Python 3.12. Seed 904, 300 runs per scenario. Reproduced stdout SHA-256 is `1e8accca1e2a3b4461867a6ec8f26a578fe45f2f5f0e0af6a2ac4e9cda0aad38`. This code draws independent families, with uniform integer case yields from 1 to the scenario maximum and one shared within-family latent shift. The shift is a synthetic dependence parameter with no estimated ICC. A case can produce repeated occurrences of one factual assertion with separately drawn support. Repeated occurrences contribute to provenance. Facts use one canonical unit per case and require all its occurrences to receive support. One proposal is assigned per case. Up to five slots contribute when the family is rankable. Missing reviews and unadjudicated outcomes are drawn separately. They earn no success credit and block safety clearance. Empty ranking studies fail that gate.

| Families, max yield, max repeats | Rankable probability, missing review, adjudication gap, shift | Provenance / fact / recommendation / priority / harm / joint passes (of 300) | Empty rank | Simulated harm observed / latent |
|---|---|---|---:|---:|
| 20, 1, 1 | 1, 0, 0, 0 | 264 / 271 / 256 / 272 / 272 / 181 | 0 | 28/28 |
| 60, 7, 3 | .35, .02, .03, .02 | 0 / 19 / 95 / 211 / 0 / 0 | 0 | 346/366 |
| 60, 7, 5 | .02, .05, .10, .04 | 0 / 0 / 0 / 79 / 0 / 0 | 100 | 306/358 |

The five gates remain **100% atomic provenance, ≥95% factual accuracy, ≥90% expert-accepted recommendations, ≥85% top-five acceptability, and zero harmful-if-followed recommendations**. Joint passes are intersections within the same run. The simulation reports generated and observed harm to expose detection gaps. Latent harms are knowable only in simulation. A zero-event one-sided family-level binomial bound assumes independent sampled families, complete review and a common affected-family rate. It describes affected families separately from proposal-level harm. Missing safety reviews cannot justify this inference. Zero observed harms remains the gate.

These pass frequencies describe the assumed design, with finite simulation error. Report Monte Carlo intervals for boundary rates. They establish neither operational power nor interval coverage. For actual design, register separate target estimands and denominators, the sampling frame and risk strata, eligible yield and correlation ranges and review workload. Compare stratified resampling of intact families against hierarchical sensitivity models with explicitly assessed assumptions, sparse strata rules, one-sided rare-event reporting and sensitivity to missingness. Require independent review of joint acceptance error, any simultaneous-inference policy, precision targets and prespecified stopping assumptions. All choices and sample sizes remain pending owner approval before holdout exposure.

## Readiness decision register and handoff

| Prerequisite | Status | Evidence and owner decision needed |
|---|---|---|
| Engineering instruments available | Available | Independent review of reconciliation coverage, pins, custody templates and statistical sensitivity |
| Independent custody verified | Pending | Appoint custodian, test access and execution controls, verify custody and audit evidence |
| Qualified reviewers approved | Pending | Verify role competence, conflicts and exposure and assign independent humans |
| Statistical design approved | Pending | Justify design parameters and sign preregistration and inference policy |
| Property authorization granted | Pending | Independently verify property permissions, handling terms and separate approved scope |
| Confidentiality decisions resolved | Pending | All 96 item decisions remain private and pending explicit owner review. Historical exposure is separate |
| Independent holdout secured | Pending | Validate new isolated population under independent custody |
| Protocol freeze approved | Pending | Owner approval at a separate checkpoint after prerequisite verification |

The readiness function rejects representations of approved operational states from a caller and returns explicit blockers. A synthetic engineering PASS and a matching reconciliation are engineering evidence only. No independent custody, human approvals or operational scoring are recorded. Reviewers should challenge false completeness, exact scoped grouping, lack of evidence for operational assumptions and behavior under incomplete approval. The next checkpoint is independent technical, statistical and SEO-methodology review of the published SHA. T3, protocol freeze, production and BRIDGE-001 remain outside this milestone.
