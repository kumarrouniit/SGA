# Existing Phase 3 helper compatibility and gap assessment

Verified from GitHub `main` code: `tests/p3_evaluation.py`, `tests/p3_study.py`, `docs/architecture/SGA_SEO_V1_P3_PROFESSIONAL_REVIEW.md`, `SGA_SEO_V1_P3_EVALUATION.md`, `SGA_SEO_V1_P3/submission-template.json`, `SGA_SEO_V1_VAL_001A.md`.

| Existing helper | Reuse in Phase 4 | Important limit |
|---|---|---|
| `fingerprints`, `screen` | Host/path/content-signature overlap screening | Not exhaustive semantic or related-property dedup; no external rights verification |
| `history` | Check selected historical holdouts/development paths | Not a complete history of all SGA studies or real properties |
| `intake` | Record intake version and approval reference, pre-label | Allows `authorized_deidentified` only by string; **does not authenticate authorization or check redaction** |
| `freeze`, `read_lock` | Create-only JSON records and SHA-256 pins | Local filesystem not immutable external storage or authenticated custody |
| `seal_submission` | Require complete first-round reviewer grades | Reviewer identity/qualification refs are unverified strings; `reviewer_code` needs coordinator controls |
| `compare_locked` | Check the two sealed submissions and first-round disagreements | Limited structured fields; not full text/evidence adjudication or business-priority scoring |
| `seal_adjudication` | Link third-rater decisions and reasons | No human competency or identity verification |
| `score` | Reproduce Phase 3 synthetic engineering study | Not a professional holdout scorer for all five gates or eight capabilities |
| `tests/p3_study.py` | Offline synthetic technical component runner | Hard-coded `.invalid` lane and bounded technical investigation, not production collection |

**Gate 001 design:** Do not modify P3 helpers yet. Reuse their tested contracts and add externally governed owner-approval, rights checking, reviewer vetting and companion rubrics only when their requirements are specifically approved. Technical state, canonical, priority, abstention and supporting citations use the P3 submission schema. Business-aware priorities, keyword intent/mapping, report quality and end-to-end orchestration need separate preregistered companion rubrics rather than coercion into P3 fields.

## Preflight custody boundary

The preflight dynamically executes the supplied checkout's Phase 3 Python module. Use only a trusted, reviewed checkout. The new case uses a synthetic `.invalid` host, but `intake()` calls `history()` to read historical fixtures for overlap checks. This local read collects no new real-world evidence. Keep historical fixtures, prediction outputs, answer keys and restricted records out of independent reviewer packets. A separate custodian must limit each packet to the de-identified evidence authorized for its assigned cases. Release second-round outputs through a separate controlled channel only after both reference submissions are locked.

## Eight capability coverage plan (not executed on real sites)

| Capability | Offline synthetic readiness target | T3 requirement |
|---|---|---|
| Technical SEO | Healthy/blocked/conflicting/incomplete cases | Blinded independent reference judgments |
| Robots/redirects/HTTP | Googlebot policy and HTTP 403/429/redirect edge cases | Authorized captured exchanges |
| Indexability/canonical | Declared vs observed, inaccessible noindex and unknown selection | Independent observed indexing evidence where legitimately available |
| Evidence-backed recommendations | Each claim evidence link + negative unsupported action | Expert accepted safe/actionable rate |
| Business-aware priority | Supplied goals/effort/risk vs missing-context strata, top-5 mapping | Measured blinded expert ranking with real approved business context |
| Professional reporting | All findings/uncertainty carried to report | Expert usefulness/correctness and dangerous wording checks |
| Keyword intelligence | Local/nonlocal intent and keyword-page mapping with no invented metrics | Blind intent and mapping judgments based on licensed evidence |
| Main Orchestrator | Synthetic persisted execution/receipts/approval blocks | Authorized end-to-end supervised workflow review; BRIDGE-001 remains separate |

All domains currently **T2** at most. No claim of verified real-world professional accuracy or competitive superiority.
