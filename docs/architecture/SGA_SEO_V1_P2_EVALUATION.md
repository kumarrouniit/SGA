# Phase 2 · Analytical evaluation

**Independent professional validation — NOT VERIFIED.** No human reviewer decisions, adjudications or external reference judgments exist for this run. All reported numerical rates below compare synthetic outputs with a separately written developer rubric. No commercial or professional accuracy estimate follows.

## Population and denominators

Sixteen focal observations on sixteen fictional properties. Additional pages support joins. The primary score covers only pages[0] for each case. A positive binary claim is either technical eligibility or explicit exclusion. Each focal observation contributes one opportunity for each predicate. The remaining states are negative for both predicates. This avoids treating every correctly withheld decision as a positive discovery. It also means a negative is a rubric label, not evidence of real non-indexing.

| Metric | Result | Denominator |
|---|---:|---|
| Claim precision | 10/10 | Affirmative binary claims |
| Claim recall | 10/10 | Expected affirmative claims |
| False-positive rate | 0/22 | Expected negative predicates |
| False-negative rate | 0/10 | Expected positive predicates |
| Unsupported classification proxy | 0/32 | State and canonical label slots with mismatching label or missing required evidence |
| Evidence attribution | 16/16 | Exact reference sets, ignoring order |
| Indexability classification | 16/16 | Focal states |
| Canonical classification | 16/16 | Focal relationship categories |
| Severity errors | 0/16 | Severity labels |
| Recommendation eligibility | 16/16 | Manual review needed versus absent |
| Priority agreement | 15/15 | Expected manual reviews, including any missed ones |
| Appropriate abstention | 10/10 | Required incomplete assessments |

The unsupported classification proxy does not count every statement in the report. Target status, redirects, HTML versus Link disagreement, transport stages, repeated observations and access precedence receive additional development or historical checks outside this denominator. Nothing here measures free-form claim accuracy across clients.

### Confusion matrices

Rows are reference judgments, columns are predictions. Positive / negative binary counts are TP 10, FP 0, FN 0, TN 22. All multiclass off-diagonal counts were zero. The machine record includes sparse matrices, every expected and observed label, and an error list. Missing matrix cells are zero. Rates with zero denominator are null.

| Dimension | Diagonal counts |
|---|---|
| Indexability | Eligible 9, restricted 1, excluded 1, insufficient 4, conflicting 1 |
| Canonical | Self 8, cross 4, chain 1, cycle 1, unobserved 1, conflict 1 |
| Severity | High 4, medium 11, info 1 |
| Priority | None 1, P1 4, P2 10, P3 1 |
| Abstention | Required 10, otherwise 6 |

Critical errors include a false positive eligibility or exclusion, omitted required abstention, wrong attribution, or a priority disagreement involving P1. Remaining differences count as minor under this test rubric. Zero critical and zero minor disagreements were recorded. These small and deliberately selected populations cannot establish an operational error bound.

### Artifact controls

| File | SHA-256 |
|---|---|
| tests/seo_holdout.json | fb395c9c2bd8de9f715235673e26c6fa464fd5de76d5905a769bae2c398e23df |
| tests/seo_reference.json | 3fc046ca6e5d5529e477beed88d36b7a673c7886925088bd10fd13e68e4c4750 |
| SGA_SEO_V1_P2_FINDINGS.json | f23ab45ac51cde8baf5ce163c0a2db2789b7b8be869162f48ad2d89385cec5ac |
| SGA_SEO_V1_P2_METRICS.json | fbb9e62003bac64d82449e7eae9d018bee0f4a613caca355962d75969f94d89e |

## Coordinator protocol

1. Recruit two qualified technical SEO professionals with documented independence from implementation and each other. Record qualifications and conflicts privately. Issue only SGA_SEO_V1_P2_REVIEW_PACKET.md to each. Do not provide this report, source code, scoring rubric answers, findings or metrics.
2. Collect the two independent dated judgments, evidence notes and rationales. Lock each submission by digest before opening any model output. Neither submission can overwrite the original. Track unresolved or out-of-vocabulary observations separately.
3. Release only the locked findings for the second round. Each reviewer independently grades each factual claim against its cited evidence as supported, contradicted, insufficient or outside scope. Record missed claims, incorrect priority ordering, eligibility, severity and criticality. Keep a separate reviewer record for prose and recommendations. Do not change first-round labels.
4. Compare locked first-round judgments by case and field. A third qualified adjudicator must record a reason and final evidence-based label for every disagreement. Preserve both originals. Escalate every critical issue even when the reviewers agree. If unresolved, withhold professional acceptance.
5. The coordinator can pass validated records to seo_evaluation.adjudicate and score the resulting labels against the original frozen observed labels. Independent preparation, reviewer identity, digest custody and conflict resolution require human oversight. The helper only checks data consistency. Separately publish claim-level prose grades and missed-claim denominators before any professional validation decision. Do not pool professional and developer judgments.
