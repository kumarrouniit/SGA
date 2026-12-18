# Phase 1 · Implementation and use

## Reproduce an investigation

Run `tests/test_investigation.py::test_workflow` only with the private disposable cluster from the test report. The example builds a typed Dataset from supplied CrawlResponse evidence and serializes it with computed fields excluded. The trusted fixture owner issues a SourcePermit with the payload SHA-256 bound to the new workflow. The provision request uses version 1.1 and the exact objective in the [architecture map](SGA_SEO_V1_P1_ARCHITECTURE.md).

1. Provision through Boundary as the owner. A repeated identical request returns the same binding.
2. Advance until approval is requested. An owner self-grant fails. The independent reviewer grants the requested operation.
3. Advance under the owner identity. Read result with the current binding. Inspect state.execution_completed and state.objective_satisfied separately.
4. Read Reply.investigation. Its investigation field binds the workflow, scope, original digest, registered artifact, agent and analysis limits. Each finding includes a URL, time, source array offsets, assessment and limits. Resolve offsets against the original crawl identified by the digest. The reviews reference the primary finding and supporting observations. The Markdown is included alongside those records. Repeat the result read to verify stable reconstruction.

## Evidence rules

- Up to ten pages, twenty failures, forty page attempts and twenty robots attempts. The original per-payload 1 MiB, native output 512 KiB and graph budget checks still apply. The report is capped at 256 KiB. Oversized results have no pagination. At least one page is required. No failure-only dataset is supported.
- Policy must be a fresh, valid HTTP 200 capture at the exact origin's robots path. Missing, redirected, invalid, conflicting or stale policy cannot establish eligibility. The policy simulation evaluates Googlebot, counts sitemap references and gives no assurance of actual access or sitemap submission.
- Redirect chains retain schemes and hop codes. A broken path, loop or unresolved terminal response cannot establish eligibility. Transport failures keep diagnostic codes and last completed stages. Only explicit HTTP errors use failure status codes. Failure time uses crawl completion as a proxy.
- A current 200 with complete extraction, applicable permission and no observed exclusion can be technically indexable. The seven-day test is evaluated again on delivery. Time-dependent directives require review. Conflicting signals and repeated final observations are conservative. Identical repeated observations can therefore reduce coverage. Access policy and indexing restrictions are separate.
- Resolve HTML and HTTP declarations against the final URL. Keep multiplicity, distinguish self and cross references, join only supplied responses, and mark redirect aliases separately. Unseen external destinations remain unverified. No search-engine-selected canonical is asserted. An absent declaration on a complete capture is observable and does not by itself prove a defect.
- Clear exclusions receive early technical review. An owner must establish intent and business importance before remediation. No complexity estimate is supported by these captures. Incomplete evidence, broken chains and conflicting declarations can leave a partially satisfied objective despite successful execution.

## Change inventory

All paths are relative to `/Users/rouniitkumar/Desktop/SGA`. Only working copies changed.

| File | Change |
|---|---|
| src/sga/orchestration/investigation.py | New contracts, evidence joins, verification, reviews and renderer |
| src/sga/orchestration/interface.py | Optional typed result |
| src/sga/orchestration/integration.py | Scoped preflight and verified result delivery |
| src/sga/orchestration/verification_ledger.py | Versioned specialist decision and coverage |
| tests/test_investigation.py | New deterministic tests and workflow instrumentation |
| tests/investigation_holdout.json | Six frozen synthetic cases |
| docs/architecture/SGA_SEO_V1_P1_ARCHITECTURE.md | Dependency and gap map |
| docs/architecture/SGA_SEO_V1_P1_IMPLEMENTATION.md | This guide |
| docs/architecture/SGA_SEO_V1_P1_TEST_REPORT.md | Regression, identities and measurements |
| docs/architecture/SGA_SEO_V1_P1_EVALUATION.md | Scenario outcomes and generated example |
| docs/architecture/SGA_SEO_V1_P1_ACCEPTANCE.md | Decision and remaining gates |
