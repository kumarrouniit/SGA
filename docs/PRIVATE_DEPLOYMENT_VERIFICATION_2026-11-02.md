# Private Mac deployment verification — 2 November 2026

## Result

The integrated deterministic SEO workflow passed an end-to-end check using
real PostgreSQL, a real HTTPS listener, secure cookies and CSRF, the production
property authorization dependency, and the production crawler. No dependency
overrides or mock crawler were used in this check.

The private deployment is installed as the per-user Mac LaunchAgent
`com.sga.private`, serving only `https://127.0.0.1:8000`. It uses the existing
operator database and local TLS certificate. Read-only readiness inspection
confirmed its migrations are at the repository head, with one enabled account
and one active property. No existing operator records were changed.

## Acceptance evidence

The isolated verification used a newly initialized PostgreSQL cluster with TCP
disabled and a private Unix socket, synthetic credentials held in memory, and
a separate HTTPS service on port 8443. It passed:

- Unauthenticated session denial (401).
- Login and authenticated session inspection (200).
- Secure, HttpOnly, SameSite=Strict session cookie issuance.
- Missing CSRF denial (403).
- One-page synthetic saved-evidence audit through all four modules, including
  an expected technical finding for the supplied synthetic HTTP 404.
- Live one-page `https://guavatrees.com/` crawl and all four module reports.
- Property revocation followed by audit denial (403).
- Logout followed by session denial (401).

The live request used `max_pages=1`, `max_depth=0`. It returned `completed`,
**one collected page**, and **zero crawl failures**. Technical findings: 4;
on-page findings: 1; internal-link findings: 28. Counts do not imply confirmed
ranking problems; read each finding's status, evidence, and limitations.
Keyword intelligence returned successfully; it is not a live keyword-metric
provider. The workflow made no Claude request and performed no website writes.

The isolated HTTPS process and temporary PostgreSQL cluster were stopped and
their temporary data removed. The deployed operator service remains separate.
No operator password was requested or read. Authenticated execution against the
existing operator account itself remains for that operator to perform locally.

Raw evidence: [PRIVATE_E2E_2026-11-02.json](PRIVATE_E2E_2026-11-02.json), including
separately labeled synthetic and live audit responses. Reproduce the test with
`scripts/verify_private_e2e.py --live-crawl --output NEW_REPORT.json` using the
project Python environment and local PostgreSQL tools. Each output must be a
new file. Live crawling is explicit; omit `--live-crawl` for saved-evidence-only
workflow verification.

## Deployment checks and limits

- Verified HTTPS health: 200; unauthenticated session: 401.
- Listener bound to `127.0.0.1:8000`, with one worker and proxy headers disabled.
- Background service starts at login and restarts on unsuccessful exit;
  reboot/startup-order and forced-crash recovery have not been exercised.
- The configured local certificate expires 27 November 2026; renew before then.
- This verifies a bounded four-module workflow, not the entire v9 roadmap or
  complete site coverage. Dashboard, durable history, multi-property crawler
  generalization and full all-module orchestration remain pending.
- Lint, repository formatting and diff whitespace checks passed after adding
  the verification tooling. No new full regression suite was run while the
  deployed service held its coordination lock; the prior full-suite result
  remains historical evidence.
