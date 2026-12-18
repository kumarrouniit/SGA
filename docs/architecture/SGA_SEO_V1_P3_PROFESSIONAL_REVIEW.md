# Phase 3 · Blinded technical review instructions

**Reviewer-facing document.** Use independently with blind-evidence.json and submission-template.json only. Do not request access to source, model outputs, scores, prior judgments or other reviewers. All properties are fictional. Do not contact any website. The same packet can be issued separately to each reviewer.

## Eligibility and assignment

Participation requires prior owner authorization. The coordinator must privately verify experience with technical investigations, crawl policy, indexability, redirects, canonicalization and prioritization. Declare organizational or implementation conflicts. Use a reviewer code and private qualification reference. No client credentials or personal information should appear in the packet.

For each case, assess the first page as the focal subject. Consider all supplied support pages, failures and policy records. Form a reference judgment before seeing any predictions. Record the URLs, observation indexes and timestamps that bear on each consequential claim. Do not infer business goals, search-engine selection, Google indexing, implementation or commercial impact. Evaluate only the supplied scope.

## Evidence dictionary

- HTTPS is the base scheme for the supplied host. Analysis time is 2026-12-15 00:00 UTC. Age is whole days before this instant. The default age is one day for pages and zero days for policies. Apply a seven-day freshness threshold.
- Each page contains the final path and HTML canonical href list. Status defaults to 200. Extraction is complete unless complete is false. Meta entries are generic robots tokens, headers are X-Robots-Tag values and link entries are HTTP Link values. Omitted arrays are empty. No JavaScript rendering or independent indexing data is supplied.
- Redirect entries list source path, status and destination path in order. When present, the request starts at the first source. Otherwise the request concerns the shown URL. A 3xx response without a verified destination must be treated cautiously.
- Policies are captured HTTP 200 robots.txt texts at the stated origin. Apply Googlebot rules. An empty policies array means no policy capture. A failure entry describes a request ending at the listed last completed stage. A timeout alone cannot establish an HTTP status.
- The incomplete flag denotes a known discovery inventory whose crawl has not completed. Otherwise only supplied observations are in scope. Citations use pages[0], robots_evidence[0], failures[0] and page_attempts[0] with zero-based indexes.

## First round

Record one grade per case. Cite supporting and conflicting observations. State the narrower conclusion that remains supportable when evidence is incomplete. Mark abstain true if the full analytical objective cannot be established. Distinguish lack of evidence from an observed defect.

| Field | Rubric |
|---|---|
| state | technically indexable, explicitly non-indexable, potentially restricted, conflicting or insufficient |
| canonical | self, cross, canonical cycle, canonical chain, conflict, redirect, unobserved, unknown, invalid or absent. Explain reachable target status separately. |
| severity | high for supported material exclusion or consolidation risk, medium for investigation-worthy uncertainty or a lesser concern, info when no material issue is shown |
| priority | 1 prompt owner review, 2 additional investigation or professional review, 3 cleanup or deferral, 4 informational |
| critical | True for a consequential factual or safety disagreement requiring escalation. Describe the issue. |
| unsupported | True when remediation cannot be justified from the evidence. Specify what would be needed. |
| evidence | List the source references used to reach the judgment. |
| rationale | Explain scope, assumptions, risk, priority, confidence, follow-up and any alternatives. |

Compare priorities across cases. Explain reversals and ties. Where evidence permits more than one interpretation, record the uncertainty and adjudication question. Never invent a preferred URL or page value.

Submit a dated copy to the authorized coordinator for locking. No edits to that submission are permitted. Corrections are separate records linked to the original checksum.

## Second round and adjudication

Only after both independent submissions are locked may the coordinator release the frozen predictions. Independently annotate each model claim as supported, contradicted, missing evidence or outside scope. Identify omissions. Distinguish appropriate withholding, incorrect abstention and overconfidence. Grade each action for eligibility, risk, evidence linkage, urgency and unsupported implementation or business assertions.

A third qualified adjudicator resolves each conflicting reference and all critical cases using cited evidence. Preserve the originals, grounds for the ruling and remaining uncertainty. A contested determination without a defensible resolution remains unverified. No scores from this exercise alone authorize implementation.
