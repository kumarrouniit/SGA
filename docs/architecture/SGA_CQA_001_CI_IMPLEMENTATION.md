# SGA-CQA-001 · CI implementation and validation

## Local reproduction

Run in the original SGA root with the reviewed Python 3.12.11 environment, locked dependencies, uv 0.13.0, Ruff 0.17.0, Gitleaks 8.30.1 and PostgreSQL 17 tools already available. Use an unused private output directory. Run each command and inspect its exit status separately.

```sh
umask 077
out=$(mktemp -d /private/tmp/sga-cqa.XXXXXXXX)
.venv/bin/python -B cqa/archives.py
.venv/bin/python -B cqa/checks.py
.venv/bin/python -B cqa/gate.py classify --out "$out"
.venv/bin/python -B cqa/gate.py static --out "$out"
.venv/bin/python -B cqa/gate.py unit --out "$out"
.venv/bin/python -B cqa/gate.py seo-regression --out "$out"
.venv/bin/python -B cqa/gate.py postgresql --out "$out"
.venv/bin/python -B cqa/reconcile.py "$out"
.venv/bin/python -B cqa/gate.py security --out "$out"
```

Offline security intentionally exits nonzero with BLOCKED when registry audits are pending. The hosted security step uses `--audit` for pip-audit against hashed uv exports and npm audit against the Lighthouse package lock. Those services receive dependency metadata. Do not run online locally without authorization. Never supply an existing database connection. Loopback fixtures and PostgreSQL shared memory require a compatible local sandbox. A failed shutdown leaves a private cluster directory for operator inspection rather than deleting running server data.

## Workflow and limits

The workflow targets PRs to main, pushes to codex/cqa-001 and manual full runs. No path filters. No schedule until runtime and cost are measured. The classification job feeds cqa-static, cqa-unit, cqa-security, cqa-seo-regression and conditional cqa-postgresql. The always-evaluated cqa-gate verifies required outputs. All check names begin with cqa-. Only contents read access is granted. Checkout uses complete history without persistent credentials. No privileged PR trigger, repository secrets, deployment, self-hosted machines or artifact uploads.

Official [checkout](https://github.com/actions/checkout) and [setup-python](https://github.com/actions/setup-python) use major tags. These are mutable. Validate resolved versions and record reviewed commits before rollout. No third-party actions. Python dependencies follow uv.lock with no project install. The test runner loads src directly. The lock permits source builds when platform wheels are unavailable. Build dependencies, Go scanner installation, runner images and Homebrew patch versions need hosted verification.

Ubuntu 24.04 runs non-database jobs. macOS 15 preserves the Unix socket conventions in tests/test_orchestration_persistence.py. PostgreSQL starts under a random private /private/tmp/SGA005G-H-CQA- directory with a private socket, TCP disabled, host authentication rejected and synthetic local identity. No system database service is started. The historical eleven modules run together followed by investigation, recovery and Phase 3 process cases in the same cluster. The runner checks migration 0010_verification and both namespace ranges for 2301, 2100, 2302, 716 and 1320. It records SQL and transition deltas against the historical workloads and enforces the existing transition budget. Timing is diagnostic.

## Proposed main ruleset · NOT APPLIED

After confidentiality clearance and explicit authorization, validate a controlled PR, manual invocation and a deliberate failure. Check status sources, macOS resources, audit results, logs, recovery cleanup, timeouts and cost. Confirm an absent or failing mandatory job blocks cqa-gate. Check minor and critical diffs. Validate branch updates and reruns before requiring the check.

Then, with separate owner authorization, target refs/heads/main. Require PRs, current branches, cqa-gate from GitHub Actions, independent review, stale approval dismissal, latest-push approval and conversation resolution. Prohibit deletions, force pushes and routine bypass. Require owner review of high-risk paths and explicit recorded approval for critical changes. Configure trusted ownership separately. Do not require the conditional database status on low-risk PRs. Verify [branch protection availability](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), repository visibility, plan, permissions and independent reviewers before activation. No repository rules were queried or changed.
