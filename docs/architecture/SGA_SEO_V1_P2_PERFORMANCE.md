# Phase 2 · Performance record

## Equivalent investigation workloads

Measurements use the same tests/test_investigation.py::test_workflow inputs, SQL event hook and deadline as Phase 1. The new private profile also invokes the original workflow with extra wrappers. That invocation overwrote the initial 410 timing record under its existing fixture name. The 410 values below therefore come from the instrumented repetition, and the missing-target values from the separate Phase 1 module run. Neither is a distribution.

| Workload | P1 seconds | P2 seconds | SQL, both | Transitions, both | P2 process peak RSS MiB |
|---|---:|---:|---:|---:|---:|
| 410 target | 1.692 | 1.753 | 698 | 13 | 196.13 |
| Missing target | 1.679 | 1.666 | 698 | 13 | 195.29 |
| Historical technical | 1.524 | 1.530 | 675 | 13 | 195.18 |
| Mapping | 10.582 | 10.533 | 3887 | 62 | 195.18 |
| Report | 9.263 | 9.322 | 3554 | 61 | 195.18 |
| Three revisions | 7.709 | 7.641 | 2123 | 39 | 195.18 |
| Recommendation chain | 24.147 | 23.779 | 9413 | 121 | 196.98 |

The two Phase 2 investigation measurements cover initialization through first result, including duplicate creation and a denied self-grant. Peak RSS is the macOS process high-water mark. The chain still has seven spare transitions. No measured historical workload left unresolved task liability.

| Component in milliseconds | 410 target | Missing target |
|---|---:|---:|
| Evidence registration | 3.011 | 1.629 |
| Ledger verification | 57.316 | 49.569 |
| Specialist verification initial / read | 3.337 / 0.544 | 0.353 / 0.515 |
| Rendering initial / read | 0.078 / 0.069 | 0.052 / 0.059 |

Initial 410 specialist verification increased from 0.484 ms, with additional raw witnesses and a first-use module import. Its readback was 0.544 ms. The initial ledger measurement increased from 51.111 ms. Extra profiling, cache state and scheduling are confounders. Neither an application-wide speedup nor a sustained regression can be established. The historical test_profile medians were 2.085 ms for capacity (10 samples), 0.533 for analysis, 1.854 for registration and 48.494 for verification (two samples each).

## Additional matched instrumentation

tests/test_investigation_recovery.py::test_boundary_profile ran before analytical edits and again with Phase 2. The wrapper covers authorization challenges and final result replay beyond the narrower workflow timer. Times are inclusive and overlap. Each row is the aggregate of that method's calls for one run.

| Method | Calls in each | Before ms | After ms |
|---|---:|---:|---:|
| Boundary.authenticate | 21 | 148.430 | 130.602 |
| Boundary.build | 8 | 602.868 | 524.387 |
| Vault.resolve | 66 | 38.324 | 36.254 |
| integration.snapshot | 10 | 149.705 | 148.088 |
| verification_ledger._decision through module lookup | 1 | 43.642 | 47.589 |
| integration.delivery | 2 | 105.519 | 100.861 |

The decision wrapper observes only direct module lookup. Delivery also has a previously imported alias. The workflow timer in the matched profile was 1.956 s before and 1.753 s after. Rebuilding approved workflow state is the largest measured boundary component. It also rechecks custody and authorization. No caching, SQL shortcuts or ceiling increases were applied. Before optimizing, repeat the comparison serially with multiple cold and warm runs, then separate pure plan derivation from volatile authorization and ledger reads.
