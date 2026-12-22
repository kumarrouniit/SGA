# SGA-P4-ORG-001 | Owner approval and governance package

**Operational readiness BLOCKED. Phase 4 DRAFT / NOT FROZEN.** Base revision `6e6684f334dbcf135bda282470e77aa4e1907458`. This package is for independent review and owner decisions. Every decision and attestation below is blank or pending. Reuse the [IVR source reconciliation, custody templates and readiness instrument](SGA_P4_IVR_001.md), [operational scoring design](SGA_P4_VAL_DESIGN_001.md), [readiness examples and proposed acceptance policy](SGA_P4_VAL_READINESS_001.md), [reviewer calibration instruments](SGA_P4_REVIEW_CAL_001.md) and [synthetic review gate](SGA_P4_REVIEW_GATE_001.md).

## 1. Operational prerequisite register

**PENDING** means a prerequisite must be completed before this decision can proceed. **EVIDENCE_REQUIRED** means the responsible role must supply an independently verifiable record. **OWNER_DECISION_REQUIRED** means the owner must explicitly decide the scope and disposition after reviewing its required evidence. These are open statuses. The evidence column specifies required references for a future private register.

| ID and approval | Responsible role | Required evidence reference | Dependency | Current status |
|---|---|---|---|---|
| OWN-01 Sponsor scope and decision authority | Owner | Signed scope, capability coverage, permitted stages, accountable roles and revocation point | Independent review of this package | OWNER_DECISION_REQUIRED |
| CUS-01 Independent custodian appointment and acceptance | Owner appoints. Custodian accepts | Signed appointment, conflict verification, access mandate and signed acceptance | OWN-01 | OWNER_DECISION_REQUIRED |
| CONF-01 All 96 confidentiality dispositions | Owner, advised by custodian and privacy/security reviewer | One decision and verification reference per item plus a separate historical exposure assessment | OWN-01, CUS-01 | OWNER_DECISION_REQUIRED |
| ENV-01 Execution boundary and custody verification | Custodian and independent verifier | Signed input allowlist, network and path denial canary results, custody and reproducibility records | CUS-01, CONF-01 for any affected data or access | EVIDENCE_REQUIRED |
| REV-01 Two qualified blind reviewer assignments and independent adjudicator | Custodian verifies. Owner approves | Capability coverage matrix, conflict and exposure attestations, reviewer terms and approved assignments | CUS-01, applicable CONF-01 and ENV-01 controls | EVIDENCE_REQUIRED |
| STAT-01 Statistical design and acceptance policy | Independent statistician proposes. Owner approves | Signed sampling and inference plan, denominator policies, pilot assumptions and numerical acceptance decisions | OWN-01, methodology review and documented admissible design inputs | OWNER_DECISION_REQUIRED |
| AUTH-01 Property-specific authorization and handling | Property controller authorizes. Custodian verifies. Owner approves | Verified property-control or delegate reference, written exact scope, expiry and handling terms | OWN-01, CUS-01, ENV-01 and applicable CONF-01 | EVIDENCE_REQUIRED |
| HOLD-01 Independent holdout secured | Custodian and independent contamination reviewer | Sealed population commitment and family/template screen, access log, cohort isolation and revocation test | CUS-01, CONF-01, ENV-01, STAT-01, AUTH-01 | PENDING |
| FREEZE-01 Final protocol and scoring approval | Owner | Signed fixed protocol, revision and threshold register, model/scorer and confidence versions, evidence-window and custody pins | REV-01, STAT-01, AUTH-01, HOLD-01 and prior open requirements | OWNER_DECISION_REQUIRED |
| RUN-01 Explicit authority to begin a bounded evaluation | Owner and custodian | Signed release of scope, start window and allowed operations with expiry and cancellation process | All prior prerequisites verified and FREEZE-01 approved | PENDING |
| DEL-01 Human approval of delivery | Qualified expert and authorized owner delegate | Final gate and adjudication record, privacy review and authorized recipient/scope | Completed authorized evaluation and cleared all release holds | PENDING |

For each decision retain record ID, artifact/version and digest reference, decision maker and authority reference, scope, expiry, conditions, decision date and custody receipt. A synthetic engineering PASS disposes of none of these approvals. Do not mark a prerequisite closed from a draft, proposed role or self-asserted digest.

## 2. Private-use confidentiality decision sheet

Copy this blank **record shape** into custody-approved private storage. Instantiate exactly one row for each of the 96 existing inventory items, using an opaque ID mapped by the custodian. The identity map and completed rows stay private. Reconcile to 96 unique IDs, count pending and approved rows and investigate discrepancies before changing any disposition. The current count is **96 pending owner decisions**. Follow the [existing confidentiality procedure](SGA_P4_IVR_001.md#readiness-decision-register-and-handoff).

| Field | Private entry |
|---|---|
| Opaque item ID and restricted inventory reference | ____ |
| Sensitivity, rights or authorization, and approved readers | ____ |
| Current location/tracking status and retention obligation | ____ |
| Proposed disposition and purpose | ____ |
| Approved private destination, access controls and expiry | ____ |
| Historical Git/checkouts/artifacts exposure assessment reference | ____ |
| Reviewer, competing obligations and exceptions | ____ |
| Owner decision, scope, effective date and authority reference | ____ |
| Authorized executor, verification and audit receipt | ____ |
| Current status | OWNER_DECISION_REQUIRED |

A disposition may be keep restricted, move to approved custody, sanitize for a separately approved purpose, or withhold pending review. Require explicit item approval before action and independent verification before any wider access. Track historical Git exposure separately from the current working-tree location. Escalate unresolved rights, retention or exposure to the owner. Keep affected records in their existing custody while decisions are open.

## 3. Independent custodian appointment and acceptance

- Owner records mandate, scope, access limits, term, escalation and replacement procedure. Verify role independence from implementation authorship, grading and financial stakes.
- Candidate provides a private verified identity reference, competence in handling blinded evidence and audit records, conflict/exposure declaration and written acceptance of duties. Owner authorizes appointment after review.
- Custodian accepts responsibility for authorization checks, manifest and digest pin custody, access grants and expiry, separate packet delivery, sealed vote retention, incident response and revocation. Use the [blank IVR attestation forms](SGA_P4_IVR_001.md#custody-instruments--blank-templates-for-authorized-human-completion).
- Independent verifier observes synthetic canary execution and confirms denied network/restricted-path access, reproducible inputs and separate output custody. A local hash alone does not verify identity, independent storage or blindness.
- Escalate inability to verify any required control. Owner appointment and custodian acceptance require separate recorded decisions.

## 4. Reviewer recruitment and verification

Use the [IVR reviewer governance](SGA_P4_IVR_001.md#independent-reviewer-readiness) and [capability rubrics](SGA_P4_VAL_DESIGN_001.md#2-eight-capability-rubrics). Vet the following experience through private work samples or references and rubric exercises with synthetic data. Assign domain-qualified reviewers to each scored unit. A single reviewer can cover several capabilities only where competence is verified for each.

| Capability | Competence evidence to request |
|---|---|
| Technical investigation | Audits that separate causation, observed defects and alternative explanations |
| Robots, redirects and HTTP | Rule precedence, user-agent scope, retry status and redirect-chain diagnosis |
| Indexability and canonicals | Directive observability, canonical declarations versus observed search-engine selection |
| Evidence-backed recommendations | Scoped remedies, risk assessment, implementation feasibility and verification |
| Business-aware prioritization | Goal and resource tradeoffs, eligible action sets, tie bands and missing context |
| Professional reporting | Technical fact-checking, actionable reporting and uncertainty communication |
| Keyword intelligence | Relevant locale and market expertise, search intent, evidence-based query-to-page mapping |
| Main Orchestrator | Evaluation of permissions, transitions, recovery, receipts and handoff traceability |

For each proposed person, record only a private opaque ID, competence reference, relevant capabilities, availability, conflict and prior-answer exposure attestations, terms and owner assignment approval. Screen case authors, implementers, financial interests, prior answer access and dependence on outcome. Reassign conflicted cases. Require two independently locked first-round records before peer labels, reference answers or system outputs are revealed under the approved sequence. Use separate packets, blinded system identity where applicable and a distinct adjudicator qualified for the disputed domain. Report missing ratings and pre-adjudication disagreement over jointly rated units. The custodian tracks exceptions and escalates unresolved mandatory or safety assessments. No responsible person is assigned in this package.

## 5. Statistical review request

Ask an independent statistician to challenge the estimands and joint acceptance behavior using the [Phase 4 readiness proposal](SGA_P4_VAL_READINESS_001.md#val-r02--statistical-acceptance-and-sampling-proposal), [IVR sensitivity study](SGA_P4_IVR_001.md#five-gate-planning-study) and [draft scoring rubric](SGA_P4_Complete_Scoring_Rubric_v0.2_DRAFT.md).

| Governing threshold | Primary counting rule for review |
|---|---|
| 100% atomic claim provenance | Supported atomic occurrences / all atomic occurrences. Retain uncited repeats. A secondary canonical view credits an ID only if all occurrences are supported |
| ≥95% verified factual accuracy | Verified canonical factual assertions / all canonical asserted factual units. Keep contradictory variants distinct, including unsupported and unresolved assertions in the denominator. Report occurrences separately |
| ≥90% expert-accepted recommendations | Expert-accepted canonical actionable proposals / all such proposals, retaining low ranks and withheld-for-later proposals where actionable. Use occurrence evidence to challenge grouping and safety |
| ≥85% acceptable top-five priorities | Acceptable distinct ranks / pooled min(5, independently eligible actions) on rankable properties. Missing and duplicate slots fail. Report exclusions, unknown eligibility, zero-action false positives and rankable coverage separately |
| Zero harmful-if-followed recommendations | Count confirmed harmful occurrences across all proposals. Report affected families separately. Missing or unresolved safety assessment blocks finalization |

Require review of source-to-inventory completeness, eligibility and deduplication, coverage levels, missing ratings and abstention rules, applicability and empty denominators, reviewer disagreement, clustered family/template sampling, unequal yields, sparse strata, power/precision, joint inference and stopping rules. If numerical confidence is unavailable, retain ordinal counts and missingness. Review uncertainty methods and whether interval bounds inform acceptance. For a zero-event family bound require zero observations, independent families, complete ascertainment and a defensible common family rate. The synthetic IVR scenarios are sensitivity examples. Before exposure the statistician records assumptions, alternatives and unresolved risks, and the owner approves the prespecified policy, sampling plan and intended precision or power. All numerical design decisions remain open.

## 6. Holdout isolation and authorization

- Verify property ownership or delegated authority, exact origins, capture method, evidence types, time window, storage and processing terms, approved recipients, expiry and revocation. Record references only before authorized intake. Public reachability provides no authorization.
- Custodian partitions by independent property family, template and scenario. Screen scope, near duplicates, de-identification and prior overlaps before labeling. Authored synthetic cases, both CAL-001 populations and the previously accessed historical fixture are ineligible as independent holdouts.
- Seal membership, direct evidence and expected references in separate custody. Use role-bound allowlists, denied network by default, independently checked manifests and separate prediction and label stores. Give reviewers only their authorized packet and log every release, read entitlement, expiry and return. Follow IVR incident and replacement procedure on exposure.
- Require pre-exposure statistical approval, signed protocol version, calibration/model/scorer pins and explicit owner start authority. Securing a sealed population does not authorize opening it. Human expert sign-off and authorized delivery scope remain separate checkpoints.

## 7. Owner decision sequence and stops

1. Review this draft and record OWN-01, appoint a qualified custodian, then privately review CONF-01. **Stop** on unclear mandate, rights, exposure or adverse confidentiality decisions.
2. Verify ENV-01 controls and prepare reviewer assignments and the statistical plan. **Stop** on failed canaries, unverified independence, exposure, disagreement about denominator policy or unsigned design assumptions.
3. Verify property authorization and have the custodian secure the independent holdout under the approved scope. **Stop** on scope ambiguity, overlap, leaked identities or answers, expired permission or any unverified population boundary.
4. Review the completed register. Only a separate signed freeze and explicit bounded start approval can permit exposure or operational validation. **Stop** on any unresolved prerequisite or missing signature. Replace an exposed holdout through independent re-screening and new version approval.
5. Before delivery verify complete mandatory judgments and adjudications, clear critical safety flags, and obtain qualified human approval. **Stop** on confirmed harm, unmet thresholds, unresolved mandatory assessment or unauthorized recipients.

Current checkpoint is independent technical, statistical, SEO-methodology and custody review of this documentation. Phase 4 remains unfrozen and operational readiness blocked.
