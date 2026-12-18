# Phase 2 · Implementation and reproduction

## Analytical changes

- `src/sga/orchestration/investigation.py` adds canonical_path, redirect_types and observation population scope. Only a single unambiguous, fresh, complete 200 declaration supplies a traversable edge. Traversal stops at a self-reference, unavailable edge or repeated URL. The ten-page ceiling bounds the path. Chains and cycles retain references and withhold a complete objective. An unknown or redirected destination cannot be pronounced healthy.
- Divergent redirect destinations or an observed final page also appearing as a redirect source trigger uncertainty. The four supported redirect codes remain visible. Connection, header and body failures retain capture stages and never establish a missing page solely from a transport error.
- Existing approval-only recommendations are ordered by observed exclusion risk, investigation needs and deferrable cleanup. P1 covers supported exclusion conditions, P2 covers incomplete, conflicting or restricted evidence, and P3 covers non-exclusion duplicate or cross-canonical reviews. Informational rows produce no review. Business priority is provisional. No traffic, revenue, value, effort or intent data is assumed.
- `src/sga/orchestration/claim_checks.py` checks source witnesses, raw directives, paths, bounded confidence and review linkage. Named checks supplement the existing audit. `src/sga/orchestration/verification_ledger.py` versions this extension separately from generic verification.

## Testing and artifacts

- `tests/test_investigation_calibration.py` contains deterministic development tests, claim and review mutations, a common-mode fault probe, the synthetic evidence loader and a reproducible findings and metrics export through package().
- `tests/seo_holdout.json` contains 16 distinct reserved synthetic properties. `tests/seo_reference.json` holds separately written developer expectations. These are engineering labels. Both files were hashed before evaluation. No analyst function produced the reference labels.
- `tests/seo_evaluation.py` rejects frozen-file drift, duplicate IDs, repeated hosts, exact normalized scenario copies with changed IDs or hosts, incomplete judgments and unresolved tie breaks. It separates scoring from the analyst. Isolation checks cover supplied manifests and selected Phase 1 development paths. The check cannot detect all semantic duplicates or contamination outside these populations.
- `tests/test_investigation_recovery.py` contains private database interruption, concurrency, custody and timing probes. It invokes the unchanged Phase 1 measured workflow for comparison.
- The six P2 reports, the blind REVIEW_PACKET.md, locked FINDINGS.json and scored METRICS.json are under docs/architecture with prefix SGA_SEO_V1_P2_. Only the blind packet should be provided for first-round review.

## Reproduction

Use the Phase 0 private test-root recipe and Phase 1 source additions, plus the Phase 2 changed files listed above. Use current working copies and include FINDINGS.json and METRICS.json under the same docs/architecture path for exact comparison. Keep secrets, user state, live provider flags and operational databases out of the copies. Run the complete offline suite with cache provider disabled, then use the Phase 0 combined module order on a new synthetic PostgreSQL cluster. Run tests/test_investigation.py and tests/test_investigation_recovery.py separately on that same cluster. The database tests require the existing private root guard, dedicated coordination lock and TCP disabled.

To reproduce the study, run tests/test_investigation_calibration.py::test_frozen_study in that offline environment. The test regenerates findings and metrics in memory and requires exact file equality. Do not update expected artifacts in place to resolve drift. Version changed evidence separately, including the rubric, with a documented reason.

The primary test population is fixed. Once the developer has seen the scored results it should be treated as a regression set. Future tuning needs a new held-out population.
