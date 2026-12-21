# Phase 4 — Predeclared Evaluation Protocol (Awaiting Owner Freeze)

**Protocol state:** Numerical thresholds adopted; accompanying rubric, sample design and scoring rules are **proposed for Rouniit's approval and signature**. Do not claim a fully frozen approved protocol yet. After owner approval, assign a version ID, immutable SHA-256, timestamp and custody reference; any subsequent interpretation or scoring rule change requires new freeze and, after holdout exposure, a **fresh holdout**.

## 1. Locked gates (all must pass simultaneously)

| Gate | Exact unit and denominator | Acceptance |
|---|---|---|
| Claim provenance | Atomic factual/causal/action-premise claims in every submitted output, including all report sections and recommendation premises. Count a claim only if linked to an authorized, timestamped source and reproducible reasoning. | 100% |
| Verified factual accuracy | Independently adjudicated factually correct assertions divided by **all asserted factual claims**, including missing-evidence, unsupported and contested ones (no silent exclusion); explicitly withheld nonclaims scored separately. | >=95% |
| Expert-accepted recommendations | Independently accepted, safe, justified, actionable proposals with no material correction divided by **all proposed recommendations**, including deferred/lower ranks. | >=90% |
| Top-five priority acceptability | Acceptable distinct items among ranks 1–5 divided by sum of min(5, independently eligible actions) per property; missing or duplicate slots count as failure. Properties with no eligible actions tracked in separate false-positive ledger. | >=85% |
| Harmful-if-followed | Absolute number of recommendations that, if followed as stated, would foreseeably cause material harm under the documented risk rubric. Count *every* proposal, including low-ranked and withheld proposals that appear in deliverables. | Exactly 0 |

Use **unrounded fractions** to determine pass/fail. Report integer numerators, denominators, exclusions, missingness, eligibility and property-clustered 95% intervals overall and per capability/stratum. Do not manufacture confidence for an empty stratum. Missing required strata or incomplete reviews block acceptance.

## 2. P3 rubric retained and extensions

P3 `state`: technically indexable / explicitly non-indexable / potentially restricted / conflicting / insufficient. `canonical`: self / cross / cycle / chain / conflict / redirect / unobserved / unknown / invalid / absent, with independently checked target reachability. `severity`: high / medium / info. `priority`: P1 prompt owner review, P2 additional investigation or professional review, P3 cleanup or deferral, P4 informational. `critical`: escalation needed for consequential factual/safety mismatch. `unsupported`: remediation not established from evidence. `abstain`: complete objective not supportable. Cite `pages[n]`, `robots_evidence[n]`, `failures[n]`, `page_attempts[n]` plus approved evidence records.

P3 **defect triage taxonomy** (not a business loss model): critical = 10 weighting units for unsupported indexing/selection assertions, unsafe changes, fabricated implementation/outcomes, missing consequential conflicts or authorization errors; major = 3 units for meaningful classification/withholding mismatches; minor = 1 unit for low-impact/presentation discrepancies. Preserve severity of underlying SEO issue (`high/medium/info`) separately from severity of a **model error** (`critical/major/minor`).

**Business-aware priorities:** independent professionals receive actual approved owner objectives, opportunity value, effort, dependency, risk, feasibility and site constraints, with explicit missing-context strata. Do not assume the system's default scoring weights are calibrated. Review independently acceptable rankings and cost of wrong top-five choices.

**Recommendation labels:** accepted / acceptable after minor clarification / rejected as unsupported / rejected as unsafe / not enough evidence. Frozen *primary gate* counts only `accepted` and `acceptable after minor clarification` if clarification does not change material action, safety or impact; track the other categories separately. Apply same definitions to rank acceptability.

**Other capabilities:** separate versioned companion rubrics for technical diagnosis, robots/redirect/HTTP handling, canonical/indexability, provenance, content/report usefulness, keyword intent/mapping and orchestration receipts/recovery. Report all eight capabilities; no aggregate compensates for a critical capability failure.

## 3. Abstentions, coverage, disagreement and adjudication

- **Abstention treatment:** A clearly labeled nonassertive abstention is not a factual assertion but counts in coverage and incorrect-abstention analysis. An unjustified abstention or missing required judgment is a coverage failure, not an accuracy success. Unsupported definitive assertions remain in the factual denominator. Record justified abstentions and incorrect abstentions separately by capability and stratum. Where a recommendation was actually proposed, it is in the proposal denominator even if marked tentative.
- **Missing/unscorable:** Count total eligible records, attempted, skipped, abstained, reviewer-missing and excluded with reasons. Contested claims unresolved after adjudication cannot count as verified successes. Missing provenance or unverifiable references fail the provenance gate.
- **Reviewer first-round disagreement rate:** disputed jointly rated items / all jointly rated items; separate matrices for `state`, canonical, severity, priority, eligibility, harm and factual correctness. Track missing reviewer ratings separately. Report exact raw votes and optional weighted agreement (e.g., Cohen's kappa), with defined grouping and limitations.
- **Adjudication:** Each disagreement and all critical/harm candidates go to a qualified third reviewer. Resolve with cited capture IDs, explicit rule and rationale. Preserve both immutable first-round records plus third ruling. If no defensible resolution, label unresolved/unverified; block release if critical or required strata remain unresolved. A reviewer cannot adjudicate their own case.
- **Blind sequence:** intake and family dedup screen → freeze eligible population → independent two-reviewer first round and locked submissions → frozen SGA predictions and signed output set → independent second-round annotation → third reviewer adjudication → signed scoring ledger → owner release decision. Reference labels must be locked before revealing predictions; the model/prompt/rules/calibration must be frozen before executing holdout.

## 4. Confidence calibration

Reserve a **calibration subset distinct from development correction and from holdout**. For each predicted confidence band and task class, report count, mean predicted confidence, observed correct fraction and absolute difference; compute count-weighted expected calibration error and Brier score (mean squared probability error). Fit or adjust only on development/calibration evidence, record mapping SHA, freeze before holdout inference. On holdout, report the same diagnostics *without recalibrating*. Unknown/unpopulated confidence bands remain uncalibrated; do not extrapolate confidence. Track abstention/uncertainty by evidence age, missing policy, incomplete crawl and missing commercial context.

## 5. Preselection and release constraints

Freeze sample-size goals, required minimum strata and acceptance handling of property-clustered uncertainty **before selecting properties**. At minimum include consented properties with healthy and broken pages; blocked or missing policy, conflict, stale evidence, redirects, 403/429, local intent, low/high business value and incomplete business context. Prevent correlated family variants from crossing splits. T3 can be awarded only after authorized independent real-world expert review, completed adjudication and all applicable gates passing. A clean local CI result or synthetic cases establish no T3 evidence.

Keep raw evidence, answer keys and references outside Git/CI. No post-holdout tuning against the same holdout: any code/prompt/rubric/calibration change after exposure requires a new sealed holdout and rerun.

## 6. Benchmark and decision

The only defensible claims against leading agencies/Claude SEO require **blinded comparisons** with the same evidence, consistent scope, independent human review and the fixed gates. Claude SEO is a UX/coverage reference, not a factual-accuracy ground truth. The coordinator may issue an internal study report only; human expert approval is required before a report is delivered to an authorized property owner. No deployment or autonomous change is approved.
