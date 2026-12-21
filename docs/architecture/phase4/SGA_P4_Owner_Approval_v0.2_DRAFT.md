# SGA Phase 4 — Owner Review & Protocol Approval Sheet

**Candidate:** P4-RUBRIC-v0.2  
**Status: FOR REVIEW ONLY — NO APPROVAL OR FREEZE HAS OCCURRED.**  
**Referenced baseline:** SGA GitHub `main` `1d6751c0b2d7a802930d05979763698773772cac`.  
**Document:** `SGA_P4_Complete_Scoring_Rubric_v0.2_DRAFT.md`

## Owner decisions requested

The owner may approve the *methodology in principle* while preserving the following explicit preregistration blockers. Such approval **does not authorize** holdout selection, live crawling, evidence ingestion or production.

| ID | Decision / proposed policy | Default | Owner verdict |
|---|---|---|---|
| A01 | Retain five Don thresholds: provenance 100%, factual accuracy ≥95%, recommendations ≥90%, top-five ≥85%, harm count 0 | Adopt | PENDING |
| A02 | Count all atomic factual claims, including unverified/unsupported, in factual denominator; provenance is a distinct gate | Adopt | PENDING |
| A03 | Accept only materially unchanged, safe recommendations (editorial clarification allowed) | Adopt | PENDING |
| A04 | Top-five `k=min(5, independently eligible distinct actions)`; duplicate/missing slots fail; ties preregistered; no-action properties in separate false-positive ledger | Adopt | PENDING |
| A05 | Evaluate ranking acceptability, not just membership in expert action set; missing business context is unscorable, not an assumed ranking | Adopt | PENDING |
| A06 | Keep appropriate abstentions in effective coverage; penalize unjustified abstentions/missing outputs in coverage; publish decisive coverage separately | Adopt | PENDING |
| A07 | Preserve P3 technical schema and companion rubrics for remaining capability-specific units | Adopt | PENDING |
| A08 | Two independent human reviewers + distinct human adjudicator; initial votes locked and disagreement published | Adopt | PENDING |
| A09 | Unresolved critical/safety dispute blocks both acceptance and property-owner release | Adopt | PENDING |
| A10 | Missing confidence and empty calibration bands are reported as missing/N/A with real denominators, never imputed | Adopt | PENDING |
| A11 | H2/H3 + credible possibility or likelihood defines harmful-if-followed; suspected harm blocks delivery pending adjudication | Adopt | PENDING |
| A12 | Holdout must be sealed, frozen model/protocol used, and any post-holdout changes trigger a fresh holdout | Adopt | PENDING |

## Required numeric design decisions — CANNOT BE SILENTLY DEFAULTED

| ID | Parameter | Development-evidence basis | Value / signature | Status |
|---|---|---|---|---|
| B01 | Minimum effective judgment coverage (%) overall + per capability | Calibrate using development cases | __________ | PENDING |
| B02 | Minimum decisive coverage and tolerance for incorrect abstention (%) | Calibrate using development cases | __________ | PENDING |
| B03 | Holdout number of independent properties/site families | Sample design / uncertainty plan | __________ | PENDING |
| B04 | Minimum count in each of eight capabilities and required high-risk strata | Representative coverage plan | __________ | PENDING |
| B05 | Required property-clustered 95% CI interpretation for acceptance | Preregistered decision | __________ | PENDING |
| B06 | ECE/Brier limits and minimum confidence-emission coverage, if used as gates | Calibration development study | __________ | PENDING |
| B07 | Threshold for unresolved noncritical cases and incomplete ratings | Owner determination | __________ | PENDING |
| B08 | Companion rubric version and scoring code SHA | Implementation audit | __________ | PENDING |

## Additional separate authorization decisions (outside scope of this review)

| ID | Requirement | Status |
|---|---|---|
| C01 | Approve each property's verified ownership/delegation and precise scope | NOT AUTHORIZED |
| C02 | Approve signed data-handling, retention, access and incident terms | NOT AUTHORIZED |
| C03 | Confirm named human reviewers (two plus separate adjudicator) | NOT CONFIRMED |
| C04 | Approve item-level confidentiality inventory for tracked and local-only files | PENDING |
| C05 | Approve real-world evidence collection only after every prerequisite | NOT AUTHORIZED |
| C06 | Production/autonomous SEO/BRIDGE-001 implementation | NOT AUTHORIZED |

## Required pre-freeze record

After all `A` decisions and required `B` values are approved, prepare a **new, fixed version** with exact document bytes, SHA-256, protocol owner sign-off timestamp (UTC), scoring code and model commit, calibration mapping SHA, reviewer independence references, required strata, sample plan, and custody register. The candidate v0.2 hash can be computed for change detection but **must not be represented as the final frozen protocol hash**.

**Decision**: [ ] Request changes   [ ] Approve methodology only (NOT freeze)   [ ] Authorize a separate freeze checkpoint once B01–B08 are resolved  
**Owner confirmation reference:** ____________________  
**Decision date (UTC):** ____________________  
**Exceptions / amended clauses:** ____________________  

**Explicit restriction:** No website access, real evidence capture, client data collection, production changes, autonomous actions, or BRIDGE-001 execution by this approval sheet.
