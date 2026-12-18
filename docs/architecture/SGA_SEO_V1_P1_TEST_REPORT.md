# Phase 1 · Local test record

18 December 2026 · Final working copies · Python 3.12.11 · PostgreSQL 17.11

| Invocation | Passed | Skipped | Failed or errors | Seconds |
|---|---:|---:|---:|---:|
| Offline discovery | 1,525 | 124 | 0 | 107.13 |
| Combined historical PostgreSQL, eleven modules | 133 | 0 | 0 | 1,318.14 |
| Phase 1 module on that same disposable cluster | 33 | 0 | 0 | 7.55 |
| Unique identities | 1,647 | 2 | 0 | — |

All 1,616 historical outcomes matched the H.1 identities file. Of 124 offline skips, 120 historical and two new database tests passed on the private cluster. Only test_live_claude and test_live_claude_haiku stayed disabled. Thirteen historical and 31 new tests were exercised in both modes. Zero duplicate identities within each XML. No failure was replaced by a later result in reconciliation.

## Reproduction and evidence

Use the [Phase 0 reproduction contract](SGA_SEO_V1_P0_REGRESSION_REPORT.md#reproduction-contract). Extend its list of intentional hash changes with the three changed files below and copy the three new files separately. Require the aggregate source fingerprint below and preserve the Phase 0 test fixture edits. Use private mode 0700 temporary roots, manifest-listed files only, a clean environment, isolated HOME and separate coordination locks. Run the same eleven modules in the documented order on a fresh Unix socket cluster with TCP off, then use the same PostgreSQL environment for `python -m pytest -q --tb=short -p no:cacheprovider tests/test_investigation.py --junitxml=../results/p1.xml`. Use a separate identical copy without database variables for the full suite. No operational data was copied. Stop the cluster before disposing of temporary data.

Normalize identities with the Phase 0 sanitizer and compact sorted JSON encoding. Require historical collection membership plus exactly the 33 new identities, matching historical outcomes, and zero failed or errored observations. Deduplicate across runs. Raw XML hashes identify these executions only. The sanitized ledger below preserves the selected outcomes without machine-specific raw logs.

| Population | Normalized SHA-256 |
|---|---|
| Historical offline | e55c8464ce889f78074ba69b096836498c7121cae63d14c0f5430c80ac43206c |
| Full offline | 416d4b174dec06abdd60eabeba318dd1a26ac160f53f60d4d25a5a6cab5b196e |
| Combined | f90753efbe74184ae15bd4843fbf23f33f59ba8fe9dd23f3bd88d48e8e4412ba |
| Phase 1 | c6dc7ac71f268eacc9e5931345dc48429b7d702d6c435ae2ca1a1ea6f12b50a7 |
| Historical reconciled | 8f710143f53bfdf312a5abeb658f3b988d07ee714bed6507053a253a5ee06ba0 |
| Full reconciled | 0d4a8094b0a460990df8288158912e9e0107d9e88fb25b72485dd7314abd83eb |

The same 342 source files matched Phase 0 before editing. Adding three files and accounting for three edits yields 345 files with fingerprint `aa03395811c42741c6e3534b944a67d6dd2ef1b190e4e1fc9dad973f77d16697`. The 23 frozen historical benchmarks retain `708c38c78ecc422ac10f98c24613cc50eabc43aed7a89c430afd38a2bbb9304c`. All 1,401 archive entries across 18 historical archives matched. The new holdout is separate.

During development, four transport cases omitted the required retry count. Adding it allowed the assertions to run. A later two-page test exposed duplicate coverage timestamps. Deduplicating only the dimension timestamp set preserved the underlying pages. The pre-final combined run passed 133 tests. Only the fresh final run is counted. Ruff check and formatting passed on all five changed Python files.

## Database readback

Read-only queries confirmed 0010_verification. Original tenants for 716, 2100, 2301 and 2302 each retained one workflow and zero API initialization markers. Each corresponding offset tenant retained one workflow and one marker. For 1320, both tenants retained two workflows with zero original and two offset markers. No previous collision recurred. Four node_recover events occurred across the two new workflows. Repeated result reads returned equal reports. This provides recovery evidence for normal approval and replay. Process termination during Phase 1 report creation was not independently injected.

## Measured resources

Each new workload ran once in the final module. Timings include duplicate provisioning and a denied self-grant through first result, excluding the last equality replay. SQL counts use before_cursor_execute. Peak RSS is cumulative process high-water memory on macOS. Component times overlap and must not be summed.

| Target | Seconds | Transitions | SQL | Registration ms | Ledger verification ms | Specialist check ms, initial / read | Render ms, initial / read | Peak RSS MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Observed 410 | 1.692 | 13 | 698 | 1.999 | 51.111 | 0.484 / 0.422 | 0.081 / 0.070 | 195.34 |
| Missing | 1.679 | 13 | 698 | 1.525 | 48.949 | 0.224 / 0.224 | 0.051 / 0.055 | 195.46 |

The new workflows include more boundary calls than the historical technical test. The 23 extra SQL statements cannot be attributed solely to reporting. The equivalent historical comparisons below show unchanged SQL and transition counts. Peak process RSS was 197.03 MiB. No unresolved task liabilities remained in those five measurements.

| Historical workload | Phase 0 seconds | Current seconds | SQL | Transitions |
|---|---:|---:|---:|---:|
| Technical | 1.56 | 1.524 | 675 | 13 |
| Mapping | 10.62 | 10.582 | 3887 | 62 |
| Report | 9.04 | 9.263 | 3554 | 61 |
| Three revisions | 7.25 | 7.709 | 2123 | 39 |
| Recommendation chain | 23.04 | 24.147 | 9413 | 121 |

The combined run took 206.64 seconds longer than Phase 0. Two isolated clusters overlapped for much of this run. The test_profile medians changed from 1.960 to 1.742 ms for registration and 45.862 to 49.420 ms for verification, each from two samples. Capacity was 2.180 ms over ten samples. Equivalent workflow SQL volumes were stable and the new specialist rule is gated to its own phrase. Contention, timing variance and verification overhead cannot be separated from these samples. Repeat serially before setting a latency budget. No limits were raised.

## Source and XML SHA-256

```text
f1c6d0433ec7fa99d91cfa5c9c2d9b70d049e00cd3ba23ed774879df25a43d45  src/sga/orchestration/investigation.py
62d7da72f789f261e33b593d5865ca2dbfc2c652ceb64b5f5c91b866ec8858e6  src/sga/orchestration/verification_ledger.py
59266330e64997bdf33e669ffce88f0f92cbe7b80b18be1d8c960a7f21b51571  src/sga/orchestration/interface.py
0fdf4ae3efc85f976dea4c43bebdd32216d5d6c65232d2593d96e1d102ec098a  src/sga/orchestration/integration.py
a40ba3ee9b371b8b2ce06dc0b8a7afd148a09308248b050b6e9a23296737a259  tests/test_investigation.py
6d2e4325b84b51ba8291329c19bd7f3cb80d930bf0319429d0562fb19d48043a  tests/investigation_holdout.json
759c81c8b19d37f710bb27335486ef18044197f41eb1ff6192ac69f367921f38 offline.xml
abc9b3e34c0dfa14b67de0a021affec4ff75eb46123999f3385f32fe1875f246 combined.xml
58ddaf477e7000d11ac85071bc915869fa666691c4174f937b9c991050a9dc3a p1.xml
```

## Database-enabled runs in order

```text
0.003 PASS tests.test_orchestration_persistence::test_edges
0.002 PASS tests.test_orchestration_persistence::test_exact_balance
37.521 PASS tests.test_orchestration_persistence::test_postgres_cases
7.690 PASS tests.test_orchestration_persistence::test_independent_processes
57.536 PASS tests.test_orchestration_persistence::test_process_death
0.337 PASS tests.test_orchestration_persistence::test_schema_and_history
0.241 PASS tests.test_orchestration_persistence::test_serialization_conflict
1.300 PASS tests.test_orchestration_persistence::test_audit_finance
0.684 PASS tests.test_orchestration_persistence::test_dependencies_and_scope
2.115 PASS tests.test_orchestration_persistence::test_reference_and_limits
0.369 PASS tests.test_orchestration_persistence::test_restart_checkpoint
0.671 PASS tests.test_orchestration_execution::test_pure_execution
0.020 PASS tests.test_orchestration_execution::test_isolation
113.968 PASS tests.test_orchestration_execution::test_execution_matrix
60.090 PASS tests.test_orchestration_execution::test_graph_exits
21.233 PASS tests.test_orchestration_execution::test_graph_races
38.533 PASS tests.test_orchestration_execution::test_architecture
29.965 PASS tests.test_offline_graph::test_chains
65.058 PASS tests.test_offline_graph::test_windows
9.641 PASS tests.test_offline_graph::test_concurrent
1.559 PASS tests.test_offline_graph::test_receipt_without_evidence
1.759 PASS tests.test_offline_graph::test_revoked_parent
1.450 PASS tests.test_offline_graph::test_independent
3.104 PASS tests.test_verification_ledger::test_revise
72.452 PASS tests.test_verification_ledger::test_windows
62.278 PASS tests.test_verification_ledger::test_races
29.662 PASS tests.test_verification_ledger::test_all_chains
8.198 PASS tests.test_hardening_dag::test_change[False]
13.043 PASS tests.test_hardening_dag::test_change[True]
10.675 PASS tests.test_hardening_dag::test_crash[tasks]
10.796 PASS tests.test_hardening_dag::test_crash[invalidate]
10.827 PASS tests.test_hardening_dag::test_crash[before_reuse]
10.940 PASS tests.test_hardening_dag::test_crash[checkpoint]
10.476 PASS tests.test_hardening_dag::test_crash[committed]
11.263 PASS tests.test_hardening_dag::test_race[revise]
11.523 PASS tests.test_hardening_dag::test_race[verify]
11.591 PASS tests.test_hardening_dag::test_race[cancel]
16.249 PASS tests.test_hardening_dag::test_competing_budget
14.821 PASS tests.test_revision_chains::test_schedule[False]
11.666 PASS tests.test_revision_chains::test_schedule[True]
4.275 PASS tests.test_revision_chains::test_chains[multi]
13.486 PASS tests.test_revision_chains::test_chains[independent]
7.017 PASS tests.test_revision_chains::test_chains[serp]
24.770 PASS tests.test_revision_chains::test_available
27.455 PASS tests.test_revision_chains::test_recover_and_compete
10.320 PASS tests.test_revision_chains::test_boundaries[edge]
9.383 PASS tests.test_revision_chains::test_boundaries[reuse]
9.383 PASS tests.test_revision_chains::test_boundaries[invalidation]
3.771 PASS tests.test_revision_chains::test_cancel_revised[False]
3.948 PASS tests.test_revision_chains::test_cancel_revised[True]
0.113 PASS tests.test_replacement_closure::test_review_regressions
0.027 PASS tests.test_replacement_closure::test_separate_requests
7.089 PASS tests.test_replacement_closure::test_chain[links]
6.922 PASS tests.test_replacement_closure::test_chain[mapping]
15.690 PASS tests.test_replacement_closure::test_chain[chain]
0.030 PASS tests.test_replacement_closure::test_pinned
0.002 PASS tests.test_replacement_closure::test_410_requires_exact_evidence
0.001 PASS tests.test_replacement_closure::test_no_candidate_authority_from_extra_text
4.240 PASS tests.test_supersession::test_replace
0.910 PASS tests.test_supersession::test_block[revoke]
0.877 PASS tests.test_supersession::test_block[expired]
0.959 PASS tests.test_supersession::test_block[deny]
0.895 PASS tests.test_supersession::test_block[consumed]
0.882 PASS tests.test_supersession::test_block[reserved]
0.906 PASS tests.test_supersession::test_block[claim]
0.977 PASS tests.test_supersession::test_block[possible]
1.016 PASS tests.test_supersession::test_block[unknown]
1.313 PASS tests.test_supersession::test_block[substitution]
9.925 PASS tests.test_supersession::test_race[replace reserve]
7.814 PASS tests.test_supersession::test_race[replace cancel]
8.498 PASS tests.test_supersession::test_race[replace claim]
7.984 PASS tests.test_supersession::test_race[replace replace]
8.846 PASS tests.test_supersession::test_race[cancel reserve]
14.356 PASS tests.test_supersession::test_cut[invalidate]
14.776 PASS tests.test_supersession::test_cut[task]
14.080 PASS tests.test_supersession::test_cut[checkpoint]
12.930 PASS tests.test_supersession::test_cut[cancel_cut]
11.329 PASS tests.test_supersession::test_cut[committed]
9.820 PASS tests.test_supersession::test_report_revision
1.449 PASS tests.test_orchestration_interface::test_smoke
0.007 PASS tests.test_orchestration_interface::test_contract_matrix
6.007 PASS tests.test_orchestration_interface::test_process[creation]
6.152 PASS tests.test_orchestration_interface::test_process[prepare]
6.222 PASS tests.test_orchestration_interface::test_process[consume]
6.188 PASS tests.test_orchestration_interface::test_process[reservation]
5.949 PASS tests.test_orchestration_interface::test_process[invoke]
6.554 PASS tests.test_orchestration_interface::test_process[register]
6.222 PASS tests.test_orchestration_interface::test_process[verify]
6.280 PASS tests.test_orchestration_interface::test_process[revision]
5.173 PASS tests.test_orchestration_interface::test_process[cancel]
6.015 PASS tests.test_orchestration_interface::test_process[recover]
6.823 PASS tests.test_orchestration_interface::test_concurrent_creation[same]
6.614 PASS tests.test_orchestration_interface::test_concurrent_creation[different]
0.300 PASS tests.test_orchestration_interface::test_advisory
2.854 PASS tests.test_orchestration_interface::test_workflows[technical]
6.847 PASS tests.test_orchestration_interface::test_workflows[mapping]
5.939 PASS tests.test_orchestration_interface::test_workflows[report]
4.154 PASS tests.test_orchestration_interface::test_workflows[multi]
15.689 PASS tests.test_orchestration_interface::test_workflows[chain]
1.359 PASS tests.test_orchestration_interface::test_workflows[resource]
17.028 PASS tests.test_orchestration_interface::test_shared
0.887 PASS tests.test_orchestration_interface::test_review[deny]
0.782 PASS tests.test_orchestration_interface::test_review[revoke]
0.581 PASS tests.test_orchestration_interface::test_review[cancel]
0.576 PASS tests.test_orchestration_interface::test_review[expired]
0.877 PASS tests.test_orchestration_interface::test_review[unknown]
0.492 PASS tests.test_orchestration_interface::test_isolation
0.016 PASS tests.test_orchestration_interface::test_default_boundary
0.151 PASS tests.test_orchestration_interface::test_injected_evidence
2.446 PASS tests.test_orchestration_interface::test_profile
1.254 PASS tests.test_orchestration_interface::test_asgi_execution
0.009 PASS tests.test_boundary_h1::test_matrix
1.670 PASS tests.test_boundary_h1::test_identity
1.572 PASS tests.test_boundary_h1::test_end_to_end[simple]
10.650 PASS tests.test_boundary_h1::test_end_to_end[mapping]
9.313 PASS tests.test_boundary_h1::test_end_to_end[report]
7.759 PASS tests.test_boundary_h1::test_end_to_end[multi]
24.218 PASS tests.test_boundary_h1::test_end_to_end[chain]
7.769 PASS tests.test_boundary_h1::test_cut[identity]
5.872 PASS tests.test_boundary_h1::test_cut[ingest]
5.335 PASS tests.test_boundary_h1::test_cut[marker]
4.967 PASS tests.test_boundary_h1::test_cut[commit]
5.620 PASS tests.test_boundary_h1::test_race[create:create]
5.553 PASS tests.test_boundary_h1::test_race[create:conflict]
6.202 PASS tests.test_boundary_h1::test_race[grant:deny]
7.037 PASS tests.test_boundary_h1::test_race[grant:cancel]
6.169 PASS tests.test_boundary_h1::test_race[cancel:cancel]
0.058 PASS tests.test_boundary_h1::test_analytical_controls
0.422 PASS tests.test_boundary_h1::test_custody
2.428 PASS tests.test_boundary_h1::test_history
5.715 PASS tests.test_boundary_h1::test_cancel_during_ingestion
6.634 PASS tests.test_boundary_h1::test_grant_revision
1.487 PASS tests.test_database_postgres::test_migration_upgrade_seed_and_safe_downgrade_refusal
2.073 PASS tests.test_investigation::test_workflow[False]
1.915 PASS tests.test_investigation::test_workflow[True]
0.002 PASS tests.test_investigation::test_access[User-agent: *\nDisallow: /\nUser-agent: Googlebot\nAllow: /\nSitemap: https://fixture-site.com/map.xml-allow]
0.002 PASS tests.test_investigation::test_access[User-agent: *\nDisallow: /private-disallow]
0.002 PASS tests.test_investigation::test_access[None-unknown]
0.002 PASS tests.test_investigation::test_access[Disallow: /-invalid]
0.002 PASS tests.test_investigation::test_directives[googlebot: noindex-explicitly non-indexable]
0.003 PASS tests.test_investigation::test_directives[other: noindex-technically indexable]
0.002 PASS tests.test_investigation::test_directives[index, noindex-conflicting]
0.007 PASS tests.test_investigation::test_chain
0.003 PASS tests.test_investigation::test_error[404]
0.003 PASS tests.test_investigation::test_error[410]
0.003 PASS tests.test_investigation::test_error[503]
0.002 PASS tests.test_investigation::test_transport[ConnectError-None]
0.003 PASS tests.test_investigation::test_transport[ConnectTimeout-None]
0.002 PASS tests.test_investigation::test_transport[ReadTimeout-http11.send_request_headers]
0.002 PASS tests.test_investigation::test_transport[ReadTimeout-http11.receive_response_headers]
0.006 PASS tests.test_investigation::test_canonicals
0.006 PASS tests.test_investigation::test_incomplete
0.001 PASS tests.test_investigation::test_scope[//example.invalid/]
0.001 PASS tests.test_investigation::test_scope[https://example.invalid/]
0.001 PASS tests.test_investigation::test_scope[https://fixture@example.invalid/]
0.001 PASS tests.test_investigation::test_scope[file:///x]
0.001 PASS tests.test_investigation::test_scope[https://fixture-site.com/a b]
0.003 PASS tests.test_investigation::test_claim_guard
0.002 PASS tests.test_investigation::test_holdout[case0]
0.002 PASS tests.test_investigation::test_holdout[case1]
0.002 PASS tests.test_investigation::test_holdout[case2]
0.002 PASS tests.test_investigation::test_holdout[case3]
0.002 PASS tests.test_investigation::test_holdout[case4]
0.002 PASS tests.test_investigation::test_holdout[case5]
0.004 PASS tests.test_investigation::test_scoped_sources
0.004 PASS tests.test_investigation::test_priorities
```
