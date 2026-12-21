# Phase 4 — Authorization, Intake and Independent Reviewers

## A. Required documents and gates (in order)

**Gate 0 — Sponsor and scope approval:** Obtain owner signature approving this operating protocol, target capabilities, intended evidence types, agreed sampling plan and independent reviewers. No collection until subsequent gates are satisfied.

**Gate 1 — Property authorization (before ingestion):** The coordinator verifies control/ownership by a non-invasive owner-approved method, or receives written delegated authorization specifying domain/origin(s), relevant subdomains, legal entity/contact, authorized time window and methods. Record a non-secret authorization reference, validation date, verifier identity, revocation route and scope expiry. An asserted website URL, site branding, or public crawlability is **not** authorization. For mixed ownership (subdomains, staging or contractors), separately establish authority. Stop on ambiguity, revocation or out-of-scope resources.

**Gate 2 — Data-handling agreement:** Sign/approve purpose, minimization, permitted evidence types, excluded data, role-based access, encrypted custody, permitted processors and regions, audit logs, incident contact/timeframe, retention duration and deletion requirements, redistribution restrictions, nonproduction use, reviewer confidentiality, withdrawal behavior and breach response. Resolve any cross-border or contractual restrictions with appropriate owner/legal review. Do not place client evidence, credentials, personal data, blind answers or reviewer identities in GitHub, CI, public dashboards or ordinary logs. Avoid collecting secrets entirely. Define an incident hold, suspension and approved purge process.

**Gate 3 — Intake screening before labeling or predictions:** Coordinator assigns opaque property/family/case IDs, validates approved origins/rights and permitted evidence, redacts disallowed fields, verifies completeness, timestamps and provenance, and performs source authenticity checks. Build collision/contamination register spanning historical P1/P2/P3 cases and proposed development, calibration and holdout records. Use P3 fingerprint checks for host, normalized subject, page signature and scenario signature; add manual semantic, template, organization and related-property similarity checks. Quarantine collisions/uncertainty; log screen version, outcome, reason, reviewer, counts and appeal/exception approvals. Freeze eligible inventory and signed exclusions BEFORE any independent labels or predictions.

**Gate 4 — Partition:** Split at property and related organization/site-family level (not page-only). Preserve template and scenario separation; prohibit evidence/prompt or answer-key transfer from holdout to development/calibration. Register group IDs and strata. Development set supports debugging; distinct calibration set supports confidence calibration only; sealed holdout is unavailable to developers and cannot be used for tuning. Sample targets, minimum per-capability/stratum counts, intended confidence interval precision and sampling/cluster design must be approved *before selection*. Do not guess sample counts from available sites.

**Gate 5 — Independent labeling:** Give two qualified reviewers separate P3 blind packets and only approved evidence and submission templates. Each independently records observations, references, uncertainty/abstention, state, canonical relation, severity, priority, unsupported/critical flags and rationale. Extend using separate controlled rubrics for keyword, reporting, evidence linkage, business-aware top-five and end-to-end orchestrator judgments. Lock both submissions (hashes plus timestamp) before revealing predictions; never overwrite an original submission.

**Gate 6 — Adjudication:** After both locks, coordinator reveals frozen predictions for second-round annotations. A third qualified independent adjudicator handles every disagreement and critical case with cited reasons; unresolved cases stay unverified. Keep the original reviews, adjudication and correction trail; independently approve final reviewer-facing exports. Human expert sign-off is mandatory before any report reaches a property owner.

## B. Reviewer eligibility and confirmation

- **Minimum experience:** Demonstrated professional technical SEO investigations including robots and Googlebot policy, redirects/HTTP, indexability, canonical signals, and severity/priority judgments. Additional independent reviewers or SMEs must cover keyword search intent, business-aware prioritization, reporting/editorial relevance and data analysis where the technical pair lacks coverage.
- **Independence:** Cannot be SGA implementation authors, label authors for the same cases, business beneficiaries of the evaluated conclusions, or paid by outcome. Disclose agency/client ties and any previous access to SGA predictions or case answers. Reassign conflicted cases.
- **Qualification:** Coordinator privately checks professional work samples, credentials or references, signs confidentiality terms, checks conflicts, gives a unique reviewer code and qualification reference. Do not expose private identity in blind packets or repo artifacts.
- **Availability:** Two independent primary expert judgments per eligible case; a distinct adjudicator for disagreements/critical cases; confirm reviewer roster, specialty coverage and backup availability before intake.
- **Blindness:** Reviewers cannot access source code, model outputs, other reviewers' grades, synthetic reference checks or scoring until their first-round submission is locked. Review randomization, versioned packet delivery, custody logs and unblinding are coordinator-controlled.
- **Sign-off:** Human reviewers explicitly accept the adjudicated score ledger and any client-facing report. Their sign-off is not equivalent to approval of automatic implementation.

## C. Draft owner authorization/intake record (no real data populated)

| Required field | Blank record value |
|---|---|
| Project/property ID | PENDING |
| Verified owner/legal entity | PENDING |
| Authorization type, signed proof reference, verifier, date | PENDING |
| Approved origins, methods, timing, restrictions | PENDING |
| Data agreement ID, custodian, retention, deletion and incident contact | PENDING |
| Intake screening version, prior-population register and outcomes | PENDING |
| Development / calibration / holdout partition and family map | PENDING |
| Reviewer qualification, conflict, NDA, roster and adjudicator | PENDING |
| Owner approval and protocol freeze signature | PENDING |

**Hard stop:** Missing any mandatory field blocks evidence ingestion, independent labeling, inference and client delivery. No live records have been entered.
