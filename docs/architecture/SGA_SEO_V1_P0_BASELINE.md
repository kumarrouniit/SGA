# SGA SEO V1 Phase 0 • Engineering baseline

18 December 2026 · Local non-production verification · Paths relative to the original SGA root

## Verified state

The authoritative root is `/Users/rouniitkumar/Desktop/SGA`. The separate MAC desktop assistant is outside scope. HEAD and the local upstream reference were read without fetch, remote queries or synchronization.

| Item | Local observation |
|---|---|
| Branch | main |
| HEAD | `d642e412239fc499f000f9112aef559e01c4ced2` |
| Configured fetch and push remote | origin, `https://github.com/kumarrouniit/SGA.git` |
| Upstream | origin/main |
| Cached origin/main | `a19f8b52e9e7255f58ca3ddbe9264714068915e2` |
| Local comparison | One commit ahead, zero behind. The HEAD delta contains 262 files, 342,785 insertions and 216 deletions |
| Tracked index entries | 470 |
| Staged delta | 78 additions and two modifications, 51,055 insertions and two deletions |
| Staged distribution | Three migrations, 29 source files and 48 tests or fixtures |
| Index file SHA-256 | `79926467ab2388caef2ba9d65d8dfca17e982019c6fa188bfc67a8279ab846f0` |
| Logical index SHA-256 | `10f0c1cb28e4f8c6cfe5978e4707ee4a69e4fc4dc87f399969b17964d7cf8890` from git ls-files --stage -z |

| Git population | Before Phase 0 | With two test edits and five new reports |
|---|---:|---:|
| Staged | 80 | 80 |
| Unstaged tracked | 9 | 11 |
| Both staged and unstaged | 1 | 3 |
| Untracked, excluding ignored | 23 | 28 |
| Ignored files | 20,687 | 20,687 |

Overlaps are intentional. The crawler service is MM. The two test modules changed from A to AM because their original additions remain staged while the isolation changes reside in the working directory. The remaining eight unstaged entries predate this task.

Ignored files by first path component were .tools 11,018, .venv 9,331, src 169, tests 89, .ruff_cache 56, migrations 8, scripts 6, .pytest_cache 5, backups 3, a local environment file and its backup. These are counts, without file contents. The digest of the NUL-delimited ignored path stream was `063151d6a10f464901a7c1d66609e43255d65b80cddb4a94f1f1c9f52e9b3070`. Reproduce via `git --no-optional-locks ls-files --others --ignored --exclude-standard -z | shasum -a 256`.

## Development continuity

The pre-edit check matched every H.1 source, architecture and frozen-file hash, including the untracked modules. Eighteen historical evidence archives contained 1,401 matching manifest entries. The H.1 SHA256SUMS digest was `b01d6342208281af6f8c9ce28284a733a3236483b35b8f330398e8374118b472`. No earlier evidence or expectation was overwritten.

| Population | Fingerprint |
|---|---|
| H.1 source set, 342 files | `2a008ef9cbbae06f07160dd9a97c8c27172ed4a268f0331fe631e0303eb66a59` |
| Same set with Phase 0 fixture correction | `96cea61d77fefe9061a37392bd0abc0a3cd480db1c2b9dc123df48a28a849c5b` |
| Frozen benchmarks, 23 unchanged | `708c38c78ecc422ac10f98c24613cc50eabc43aed7a89c430afd38a2bbb9304c` |
| test_offline_graph.py | `a29bf39c110f1e064a8d6270fc4f9ac96f75439d0280f2fb064f89d1fd015005` |
| test_orchestration_interface.py | `9eadf32b0e9071a83935acdff02007626f6c16ce500ada67b73c29b8f96c1754` |

For each sorted relative filename from the H.1 source or benchmark manifest, append UTF-8 path bytes, a zero byte and the binary SHA-256 digest of the active file. SHA-256 of the concatenation gives the population digest. All 342 source files matched the isolated test copy. The five reports increase the architecture document count from 19 to 24 outside that source hash. Preservation claims apply to the recorded populations. Files without a historical content manifest cannot be certified retrospectively.

## Open repository issues and future work

H.1 recorded the same transition from no staging to 80 staged entries. The current index mtime is consistent with that observation. Git reflog records reference movements and cannot attribute individual staging operations. No local evidence inspected establishes who authorized those changes. A staging record or user confirmation is needed for attribution. No index repair is authorized. The remote reference is cached and current server state is unknown.

A partial crawler edit and a missing indexed dependency make the staged tree unsuitable for release. See the security review. Preserve both sides pending explicit review. Do not infer that passing working-tree tests certify the staged tree.

## Exact pre-existing index delta

The following entries were already staged. The status column reflects the index against HEAD.


```text
A	migrations/versions/0008_orchestration.py
A	migrations/versions/0009_analytical_evidence.py
A	migrations/versions/0010_verification.py
M	src/sga/crawler/service.py
A	src/sga/orchestration/__init__.py
A	src/sga/orchestration/action_review.py
A	src/sga/orchestration/adapters.py
A	src/sga/orchestration/authorization.py
A	src/sga/orchestration/boundary.py
A	src/sga/orchestration/contracts.py
A	src/sga/orchestration/control_models.py
A	src/sga/orchestration/deliverables.py
A	src/sga/orchestration/evidence.py
A	src/sga/orchestration/evidence_plan.py
A	src/sga/orchestration/execution.py
A	src/sga/orchestration/execution_models.py
A	src/sga/orchestration/integration.py
A	src/sga/orchestration/interface.py
A	src/sga/orchestration/interpreter.py
A	src/sga/orchestration/manifests.py
A	src/sga/orchestration/offline.py
A	src/sga/orchestration/persistence.py
A	src/sga/orchestration/planner.py
A	src/sga/orchestration/planning_models.py
A	src/sga/orchestration/planning_rules.py
A	src/sga/orchestration/planning_validation.py
A	src/sga/orchestration/registry.py
A	src/sga/orchestration/report_review.py
A	src/sga/orchestration/resources.py
A	src/sga/orchestration/retention.py
A	src/sga/orchestration/verification.py
A	src/sga/orchestration/verification_ledger.py
A	tests/fixtures/adapters_v1.json
A	tests/fixtures/alignment_v1.json
A	tests/fixtures/alignment_v2.json
A	tests/fixtures/control_policy_v1.json
A	tests/fixtures/e2_native_v1.json
A	tests/fixtures/e2_objectives_v1.json
A	tests/fixtures/e2_quality_v1.json
A	tests/fixtures/e2_reuse_v1.json
A	tests/fixtures/e2_revision_v1.json
A	tests/fixtures/e3_closure_v1.json
A	tests/fixtures/execution_v1.json
A	tests/fixtures/h1_analytics_v1.json
A	tests/fixtures/h1_boundary_v1.json
A	tests/fixtures/h1_scenarios_v1.json
A	tests/fixtures/h_contract_v1.json
A	tests/fixtures/h_scenarios_v1.json
A	tests/fixtures/hardening_v1.json
A	tests/fixtures/intent_frozen.tsv
A	tests/fixtures/objectives_v1.json
A	tests/fixtures/persistence_v1.json
A	tests/fixtures/planning_v1.json
A	tests/fixtures/propagation_v1.json
A	tests/fixtures/recommendations_v1.json
A	tests/fixtures/verification_v1.json
A	tests/test_alignment.py
A	tests/test_boundary_h1.py
A	tests/test_calibration.py
A	tests/test_closure.py
A	tests/test_contextual_intent.py
M	tests/test_crawler.py
A	tests/test_hardening.py
A	tests/test_hardening_dag.py
A	tests/test_offline_adapters.py
A	tests/test_offline_graph.py
A	tests/test_orchestration_controls.py
A	tests/test_orchestration_execution.py
A	tests/test_orchestration_interface.py
A	tests/test_orchestration_interpreter.py
A	tests/test_orchestration_persistence.py
A	tests/test_orchestration_planner.py
A	tests/test_orchestration_planning_security.py
A	tests/test_orchestration_registry.py
A	tests/test_replacement_closure.py
A	tests/test_revision_chains.py
A	tests/test_sufficiency.py
A	tests/test_supersession.py
A	tests/test_verification.py
A	tests/test_verification_ledger.py
```

## Pre-existing unstaged files

```text
src/sga/crawler/service.py
src/sga/keyword_audit/context_review.py
src/sga/keyword_audit/decision_reports.py
src/sga/keyword_audit/decisions.py
src/sga/keyword_audit/engine.py
src/sga/keyword_audit/purpose.py
src/sga/keyword_audit/strategy.py
src/sga/keyword_audit/validation.py
src/sga/technical_audit/engine.py
```

## Pre-existing untracked files

```text
docs/SGA_005E4_RECONCILIATION.json
docs/architecture/SGA_004_CAPABILITY_REGISTRY.md
docs/architecture/SGA_004_IMPLEMENTATION_PLAN.md
docs/architecture/SGA_004_MAIN_ORCHESTRATOR.md
docs/architecture/SGA_004_SECURITY_AND_EVIDENCE.md
docs/architecture/SGA_004_STATE_AND_CONTRACTS.md
docs/architecture/SGA_004_WORKFLOW_SCENARIOS.md
docs/architecture/SGA_005A_IMPLEMENTATION.md
docs/architecture/SGA_005B_IMPLEMENTATION.md
docs/architecture/SGA_005C_IMPLEMENTATION.md
docs/architecture/SGA_005D_IMPLEMENTATION.md
docs/architecture/SGA_005E1_IMPLEMENTATION.md
docs/architecture/SGA_005E2_IMPLEMENTATION.md
docs/architecture/SGA_005E3_IMPLEMENTATION.md
docs/architecture/SGA_005E4_IMPLEMENTATION.md
docs/architecture/SGA_005E_IMPLEMENTATION.md
docs/architecture/SGA_005F_IMPLEMENTATION.md
docs/architecture/SGA_005G_IMPLEMENTATION.md
docs/architecture/SGA_005H1_IMPLEMENTATION.md
docs/architecture/SGA_005H_IMPLEMENTATION.md
src/sga/keyword_audit/alignment.py
src/sga/keyword_audit/intent.py
src/sga/keyword_audit/recommendations.py
```
