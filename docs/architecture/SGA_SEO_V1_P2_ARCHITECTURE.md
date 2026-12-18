# Phase 2 · Evidence and decision boundaries

18 December 2026 · Offline only

The original technical objective and ten-page budget are unchanged. The main workflow still requires a trusted payload, an authorized scope, a bounded technical task, a separate reviewer grant and registered analytical evidence. There are no new agents, execution endpoints, migrations or external tools.

| Layer | Location within src/sga/orchestration | Decision |
|---|---|---|
| Custody | boundary.py, Boundary.build and Boundary.request | Existing SHA-256 payload permit, workflow and identity checks remain authoritative. Caller opinions cannot become evidence. |
| Execution | offline.py, _Analysis.effect and evidence.py, register | Existing operation, artifact and final receipt remain the basis for recovery. |
| Interpretation | investigation.py, observations | Group redirects by source, preserve temporary and permanent classes, compare observations, and traverse observed canonical edges. |
| Corroboration | claim_checks.py, corroborate | Read independent witnesses directly from page and failure fields. No imports from technical audit, investigation or crawler policy matching. |
| Qualification | investigation.py, recommendations and claim_checks.py, verify_actions | Rank human reviews with evidence links, uncertainty and provisional business relevance. No execution eligibility. |
| Persistence | verification_ledger.py, contract and _decision | Investigation rule version 2.0.0 prevents silent reuse of older decisions. Prior results remain historical. Recovery under changed semantics may require a new authorized assessment. |
| Replay | integration.py, delivery | Reconstruct and compare the digest-bound decision before release. |
| Measurement | tests/seo_evaluation.py and tests/test_calibration.py | Population hashes, observation projection, independent scoring code and frozen outputs. No professional judgments enter production. |

## Independence analysis

Phase 1 invoked the same policy matcher, directive helpers and canonical resolver during production and verification. A defect in those shared transformations could survive recomputation. Phase 2 independently reads raw HTML declarations, generic meta and agent-specific header tokens, timestamps, status, target path witnesses and evidence IDs. It rejects a deliberately broken analyzer that silently loses noindex.

These checks are independent predicates within the same process. URL library behavior, underlying capture quality and schema validation are shared. The full robots matching algorithm and complex HTTP Link parsing still rely on existing components. The verifier is a set of necessary conditions. It cannot certify arbitrary prose, external facts or complete freedom from common-mode defects. A synthetically scored label is never substituted for a registered claim.

## Scope

A supplied subset can answer observation-level questions without establishing property-wide health. Where a known discovery inventory remains incomplete, or a stop reason is supplied, coverage is partial. Unknown whole-site coverage is labeled supplied observations only. No claim of search-engine indexing or selected canonical follows from these observations.
