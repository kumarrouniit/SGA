# Phase 2 · Security and recovery

## Isolation

Work remained under /Users/rouniitkumar/Desktop/SGA. Manifest-filtered test copies ran in owner-only temporary directories. The test environment used an empty inherited environment, a dedicated HOME, coordination lock, Unix socket and disposable PostgreSQL database. TCP listeners on those clusters were disabled. No website crawl, paid provider request, operational database connection, GitHub activity, production setting or authentication change was authorized or performed. The offline suite includes local test fixtures and loopback behavior.

## Boundaries and failure behavior

The following tests are in tests/test_investigation_recovery.py. Interruption probes raise a BaseException at a selected method boundary and re-enter via the original request interface. They exercise transaction unwinding and durable state reads. These new probes do not simulate power loss or termination of a PostgreSQL server. Historical process-exit tests provide complementary coverage.

| Injection or case | Checked behavior |
|---|---|
| offline.register after its write | No completed assessment, verified artifact list or releasable report. No forced retry of the uncertain operation. |
| investigation.observations at construction entry | No committed assessment. Re-entry uses already completed technical work. |
| investigation.verify after checking claims | No premature assessment. Reconstruction releases only the partial cycle diagnosis. |
| investigation.render after producing Markdown | Uncommitted report withheld. Controlled re-entry preserves one receipt. |
| verification_ledger.verify after commit | Existing partial result read twice, no new execution receipt. |
| Repeated provision | Same binding returned for the same request. |
| Missing and corrupt historical custody | Isolated fixture rows removed or damaged only inside the disposable test database. No report or authorization returned. |
| Expired identity | Clock moves beyond the synthetic session lifetime. Result remains blocked. |
| Concurrent reviewer grant and owner cancellation | Two local threads synchronize at a barrier. Neither callback executes the task. If the grant wins, the owner explicitly cancels using current state. Later advance is rejected. |
| Partial objective | A cycle remains unresolved despite execution completing and a final technical receipt. |

The concurrency probe checks a safety invariant for observed scheduling. It is not an exhaustive interleaving proof. The registration cut proves withholding, not automatic resumability. No application retry policy was added.

## Analytical challenge tests

tests/test_investigation_calibration.py probes ten deliberate finding mutations, four action mutations and a faulty analyzer that drops noindex. The verification witnesses reject the altered subject, timestamp, reference, severity, rationale, business promotion, selected canonical, directives, eligibility and declaration. The action verifier rejects an altered priority, missing approval, removed dependency and unsupported benefit. Negative tests are finite. The phrase filter is a narrow safeguard for fixed templates, not a general factuality classifier.

## Preservation incident

The initial Phase 2 test module reused the existing filename tests/test_calibration.py. The first offline run collected 1,655 identities and omitted the 21 original calibration identities. This run is excluded. The original was restored from a private copy taken before the collision. Its SHA-256 06467428dbcdaa94d2a2408e60d15833edc444d50c2cad949deaea5932aa3abb matched both the historical manifest and the prior index. The new module is tests/test_investigation_calibration.py. The corrected suite was rerun in full. The original was already intact in the independent combined PostgreSQL root. No index operations were used to resolve the collision.
