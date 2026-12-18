# Phase 3 · Implementation and reproduction

## Application changes

| Path under src/sga/orchestration | Change |
|---|---|
| boundary.py | SourcePermit.priorities and Boundary.build validate trusted context against observed pages and bind it to stored custody. |
| verification_ledger.py | Session carries priorities. contract records the new technical investigation version and priority digest. |
| investigation.py | Report.decisions and investigate record the owner queue, uncertainty and source-linked follow-up. |
| decision_context.py | New typed context, decision rules, independent release constraints and Markdown summary. |

The investigation remains bounded to ten pages. The context limit is ten exact URLs. Context older than thirty days is retained as expired and excluded from priority decisions. This is a conservative engineering default and has not been professionally calibrated. The evidence window remains seven days. Freshness considers directly linked page and policy captures. Missing policy and absent target evidence cannot establish complete technical status.

## Decision policy

Unresolved evidence requests additional observation before remediation. Known exclusions warrant professional review. A cross-canonical to a confirmed excluded destination receives prompt defect review. Confirmed low importance or a retirement objective can defer work. Elevated change risk requires professional oversight. Duplicate or non-exclusion cross declarations are lower urgency. Informational subjects have no remedy. Strategic role breaks ties within a queue. Complexity and verification feasibility are supplied context for human planning, without assumed prices or commercial impact. The affected observation count is scoped to the subject, not an estimate of site-wide incidence. Underlying technical reviews retain their original risk, approval, dependencies and verification requirements.

## Test and evaluation additions

- tests/p3_study.py builds deterministic supplied evidence for reserved synthetic hosts and freezes the component predictions.
- tests/p3_evaluation.py screens populations, pins artifacts, scores the fixed engineering checks, and offers coordinator-only intake, submission and adjudication helpers.
- tests/test_p3_decisions.py tests prioritization, expired and foreign context, chronology, nine critical faults, duplicate and overlap checks, frozen output equality, correction chains and missing reviewers.
- tests/test_p3_process.py tests protected provisioning, subprocess exit and restart, and serial profiling.

## Reproduction

Use the Phase 0 private test root, manifest-selected files, clean environment, dedicated home and coordination lock. Include the Phase 1 and Phase 2 additions and the Phase 3 modules above. For the offline regression copy the Phase 2 locked metrics and findings, plus the Phase 3 blind-evidence, synthetic-checks, predictions and scores files under their repository paths. Run pytest with bytecode and the cache provider disabled. Run the eleven original combined modules in Phase 0 order on one newly initialized Unix socket PostgreSQL cluster with TCP disabled, followed separately by test_investigation.py, test_investigation_recovery.py and test_p3_process.py. Never run the process tests against an existing database.

A new prediction run needs an empty private results directory and only the blind-evidence.json input at the test copy root. Use the same offline Python path and run python tests/p3_study.py. Its exclusive-create destination is ../results/predictions.json. Compare this to the pinned artifact before scoring. Each correction gets a new ID and parent checksum. Never replace a locked first prediction. Only that protected synthetic component copy should be used for the initial blind run. The complete regression subsequently compares outputs with the archived copies.

The new modules do not change the frozen Phase 2 study, whose outputs are still required to match exactly. The P3 population is now regression material for future tuning.
