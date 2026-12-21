# SGA-CQA-001 · Quality architecture

The application remains unchanged. The entry point is `cqa/gate.py` from the repository root. The workflow uses separate hosted machines. Tests use a second, private copy of selected files on each machine. The Git checkout is needed for impact review, never for writes.

| Component | Responsibility |
|---|---|
| `.github/workflows/cqa.yml` | Trigger selection, isolated jobs and final dependency checks |
| `cqa/policy.py` | Highest-impact path, comparison base, protected files, assertion and rename signals, secure defaults |
| `cqa/runner.py` | Copy allowlist, scrubbed environment, JUnit identity hashing, disposable cluster and profiles |
| `cqa/security.py` | Local-ref and proposed-tree scanning, exact finding classification, confidentiality inventory |
| `cqa/baseline.json` | Accepted identity rows, snapshot, frozen inputs and formatting debt hashes |
| `cqa/checks.py` | Independent tests of the quality controls |
| `cqa/reconcile.py` | Join complete local reports for the same commit, baseline, lock, risk and run |
| `cqa/archives.py` | Local-only Phase 3 identity and historical manifest verification |

## Control flow

1. Compare the proposed tree with the PR base or push predecessor. Include both paths on moves. A missing initial push base or manual dispatch takes the full route. An invalid or unavailable SHA fails the job. Local mode includes untracked, nonignored files.
2. Each job recomputes impact. Guarded inputs must match before tests run. Static validation separately checks syntax, dependency consistency, workflow policy and changed assertions. The unit job imports and collects the full suite before its focused run.
3. Execute pytest with a temporary HOME, private lock, isolated scratch paths and explicit Python import roots. No .env, Git metadata or operational database URL is supplied. The existing pytest network policy stays in force. Only the database stage injects synthetic PostgreSQL variables.
4. Parse JUnit before deleting the private working directory. Hash normalized class and test names with SHA-256 using the Phase 0 convention. Reject duplicate keys, failed processes, zero tests, unexpected skips and incomplete mandatory populations. JSON records individual hashes. Markdown contains sanitized totals. A failed run cannot overwrite a previous JSON report.
5. The final check requires classification success and matching job-level completion outputs as well as success states. CI compares each population against its own accepted column. The local join validates the union separately. Neither human review nor branch enforcement can be established by this script.

## Boundaries

Full offline and PostgreSQL results overlap. Never add their counts. Unit and threat runs are subsets. The CQA control suite is independent. New passing identities are reported for promotion. Private archives remain on the Mac. Hosted machines receive no archive access or production secrets. Job summaries contain aggregate diagnostics. Raw logs, client evidence, JUnit and scan reports have no upload step.

A PR can propose edits to the controls themselves. Workflow checks are regression defenses, not a sandbox for hostile code. Review the diff against the trusted base before permitting execution with any trust or merging. Require independent review of policy, baseline, scanner exceptions and workflow changes. Keep sensitive repositories off untrusted runners until confidentiality clearance.
