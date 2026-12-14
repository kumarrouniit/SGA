# Browser dashboard and durable audit history

Open **https://127.0.0.1:8000/** on the Mac and sign in with your existing SGA
account. Select an assigned property, enter an HTTPS page URL, choose one, five,
or ten pages, and select **Run audit**. The report opens automatically when the
run finishes. You can refresh or close the browser and reopen the report from
history later. A saved CrawlResponse JSON file can also be uploaded for offline
analysis. This creates a saved report without contacting a website.

Reports contain page/fetch-failure counts, findings with evidence and
limitations, module summaries, module/priority filters, and JSON download.
Large reports display at most 250 matching findings at once; the download
contains the entire saved result. Technical, on-page, internal-link, keyword,
advanced-content and structured-data modules share one crawl. Choose an individual
specialist or all six in **Audit type**. No Claude call is made by this workflow.

There are **10 specialist modules**, plus the crawler and generic SEO analyzer
(12 broader capabilities). Competitor, backlink and performance specialists accept
validated request JSON uploads; download their input schema from the dashboard.
These uploads contain actual evidence, not an instruction to fetch measurements.
Advanced keyword research runs through the configured local Lima VM. Use
**Research this report · up to 100 candidates** on a saved keyword audit, or upload
its request JSON. All ten specialists can execute locally with suitable evidence
and a ready worker. See `KEYWORD_RESEARCH_MAC_DEPLOYMENT.md` for setup and limits.
See `SPECIALIST_INTEGRATION_2026-11-02.md` for the inventory and remaining priorities.

## Storage and access

Migration `0004_durable_audit_runs` adds `audit_runs`. Each row records its run
ID, property, initiating account, target URL, timestamps, status, safe failure
message, and completed JSON report (bounded to 25 MB). Reports include the
engines' supporting evidence but do not archive every raw crawl/input payload.
There is no automatic deletion or retention policy in this release.

History access is property-scoped: only enabled, authenticated accounts with an
active assignment to the active property can list or read its reports. Users
assigned to the same property share its history. Unassigned or revoked users
cannot retrieve a report even with its run ID. History responses use
`Cache-Control: no-store`. Page evidence is rendered as text, with a restrictive
Content Security Policy and no third-party scripts, fonts or analytics.

API endpoints:

- `GET /api/v1/modules`: ten specialists, evidence requirements and platform availability.
- `GET /api/v1/modules/{module}/schema`: supplied-evidence request schema.
- `GET /api/v1/properties`: assigned properties and exact registered hostnames.
- `POST /api/v1/audit-runs`: accept an AuditWorkflowRequest or SpecialistRunRequest and return HTTP 202
  with a persistent run ID. A valid session, matching Origin, CSRF token, and
  active property assignment are required. One durable run is admitted at a
  time; a busy request returns 409. The JSON request limit is 10 MB.
- `GET /api/v1/audit-runs?limit=25&offset=0`: paginated summaries, without loading
  report bodies. Maximum page size is 100.
- `GET /api/v1/audit-runs/{run_id}`: authorized metadata and saved report.

The existing `/api/v1/seo/audit` endpoint remains synchronous and does not save
history; use the dashboard or audit-runs endpoint for durable reports.

## Lifecycle and recovery

The row is committed as `running` before in-process background work begins.
The terminal state is `completed`, `partial`, `failed`, or `interrupted`.
Completed reports survive process restarts. On startup, under the application's
single-worker coordination lock, leftover running rows become interrupted.
Start a new audit to retry them. This is durable history and explicit
interruption recovery, not a distributed queue or automatic task replay.

Database failure prevents new history writes; there is no in-memory history
fallback. If final report persistence fails, the service logs a generic error;
the row can remain running until restart marks it interrupted. Multi-worker or
multi-host execution, cancellation, request idempotency, automatic resume, and
raw evidence archival are not implemented by this release.

## Deployment and verification — 2 November 2026

- The local database was backed up to a mode-600 custom-format PostgreSQL dump
  under the ignored `backups/` directory. `pg_restore --list` validated the
  archive structure before migration; a full restore drill was not performed.
- The additive migration was applied to the configured local beta database.
  Existing accounts/properties were not edited; the new history starts empty.
- Full offline regression: **900 passed, 3 skipped**. PostgreSQL and two live
  Claude tests remain gated in that suite. Separate real PostgreSQL/HTTPS
  acceptance exercised the new migration and history APIs.
- Real HTTPS acceptance verified completed-report persistence across a server
  restart, interrupted-run recovery, CSRF enforcement, and report denial after
  revocation. See `DASHBOARD_HISTORY_E2E_2026-11-02.json`.
- A separate disposable loopback HTTP development fixture verified browser
  sign-in, real one-page Guava Trees audit, report viewing (33 findings, zero
  crawl failures), module/priority filters, JSON download, report reopening on
  refresh, and sign-out. It also verified an unassigned operator cannot list,
  retrieve, or create property-scoped history. The fixture was removed after
  verification. Production remains HTTPS with secure cookies.
- The per-user LaunchAgent was restarted with the upgraded code. Restarting the
  entire Mac and PostgreSQL startup ordering remain outside this verification.

The deployed crawler still accepts only authorized Guava Trees hosts. A broader
multi-property crawler, dashboard property administration, all-module
orchestration, and external data providers remain future work.
