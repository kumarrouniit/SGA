# SGA v9.0 Mission Status

**Status date:** 2026-10-27<br>
**Overall decision:** PARTIAL<br>
**Scope:** Repository-level inventory and acceptance register. This is not a
claim that the v9.0 mission is complete.

## Status semantics

- **COMPLETE** — implementation and required acceptance tests passed.
- **PARTIAL** — implementation exists, but required behavior, integration, or
  acceptance evidence remains incomplete.
- **FAILING** — executed implementation or tests demonstrate a defect.
- **BLOCKED** — a specific external dependency or decision prevents completion.
- **NOT TESTED** — sufficient execution evidence is not available.

A skipped test is not a pass. Existing module tests establish their tested
contracts only; they do not establish end-to-end v9.0 integration.

## Verified repository baseline

- FastAPI application entry point is `sga.main:app`; the `sga` console command
  starts the loopback server without arguments and supports auth CLI
  subcommands.
- The application exposes `/health`, `/api/v1/system/status`, `/api/v1/seo/*`,
  `/api/v1/crawl`, `/api/v1/auth/*`, and `/api/v1/admin/accounts*` routes.
- The SEO API is a collection of module endpoints. `MainAgent` is a LangGraph
  workflow for generic SEO analysis and has additional methods for selected
  audits; it is not a unified run coordinator across all modules.
- Claude is the sole model provider. Model routing, structured output
  validation, retry/timeouts, cost reservation, and telemetry are implemented
  in the LLM layer and exercised by mocked tests. Live Claude tests are
  opt-in; no live call was made for this inventory.
- Crawler access is opt-in, read-only, scoped to approved Guava Trees hosts,
  guarded by crawler-specific local-caller rules, and covered by SSRF/TLS
  tests. These controls are not user authentication or property authorization.
- Phase 2C.1/2C.2 PostgreSQL models, migrations, auth service, CLI, and
  account-auth APIs exist in the current worktree. No disposable PostgreSQL
  database was available, so database-backed acceptance remains **BLOCKED**.
- Analysis and system-status routes now have a router-wide authenticated
  session gate; `/health` remains the only intentionally public application
  route. Property-scoped guards resolve all supplied first-party URL evidence
  to one active property and active account assignment before route work.
  An authenticated administrator can enroll an exact hostname and create their
  own assignment through `sga auth provision-property`. The command does not
  verify domain ownership or contact the site; this remains an explicit
  operator trust responsibility. `sga auth revoke-property` disables a
  property and revokes its active assignments in one audited transaction.
  PostgreSQL-backed verification is blocked.
- Reporting is module-specific. Performance evidence and competitor reports
  can write under an explicitly approved local output root. No consolidated
  run report/artifact registry or Slack adapter was found.
- No dashboard frontend, scheduler, persistent run lifecycle, queue, or run
  history API was found. No approved Google Search Console provider adapter
  was found. These absences do not imply those integrations were tested.
- The repository has unit and API tests for modules, LLM behavior, crawler
  guards, workers, database models, and auth routes. There is no checked-in CI
  workflow or configured PostgreSQL service in the inspected repository.

## Requirements and milestone register

| ID | Requirement / intended behavior | Relevant implementation and integration | Focused acceptance evidence | Status | Remaining work / dependencies |
|---|---|---|---|---|---|
| A-01 | Inventory real routes, modules, dependencies, and execution paths | `src/sga/api.py`, `src/sga/agents/`, module packages, `pyproject.toml`, `tests/`, `docs/` | Route and package inspection; module-specific tests | PARTIAL | This register captures the verified high-level architecture; each module still needs a requirement-by-requirement audit. |
| M01 | Safe crawl discovery, scope, reproducibility, and diagnostics | `src/sga/crawler/{service,transport,urls,schemas}.py`; `/api/v1/crawl`; technical/on-page audit callers | `uv run pytest -q tests/test_crawler.py tests/test_crawler_urls.py tests/test_crawler_tls.py`: **67 passed** after sitemap and robots-rule corrections | PARTIAL | Discovery parses bounded robots-declared sitemap indexes/URL sets through the protected fetch path. Most-specific `Allow`/`Disallow` rules win independent of directive order. Completeness flags intentionally remain false. Audit all calling routes; runtime SSRF/TLS tests are not a live production crawl. |
| M02 | Technical/indexability audit findings with evidence | `src/sga/technical_audit/`; `/api/v1/seo/technical-audit` | `uv run pytest -q tests/test_crawler.py tests/test_technical_audit.py`: **59 passed** after adding sitemap URL evidence and directly observed sitemap-listed HTTP-error findings | PARTIAL | Crawler distinguishes sitemap URLs from general internal discovery. A sitemap URL is flagged only when a crawl directly observes 4xx/5xx for that entry; unfetched entries are not called broken. Sitemap contents, policy details, and completeness are not retained, so consistency/coverage remain unavailable. Broader technical criteria audit remains. |
| M03 | On-page and internal-link analysis | `src/sga/onpage_audit/`, `src/sga/link_audit/`; respective API routes | `uv run pytest -q tests/test_onpage_audit.py tests/test_link_audit.py`: **65 passed**; credential regressions cover sitemap/site-discovery URLs, canonical evidence, redirects, links (including raw hrefs), and images | PARTIAL | URL credentials are rejected across the on-page and link-audit evidence URL fields. Broader ranking-claim, evidence, and per-page acceptance criteria remain to be audited. |
| M04 | Keyword/SERP data with provenance and provider failure handling | `src/sga/keyword_audit/`, `src/sga/keyword_research_v2/`; keyword routes | `tests/test_keyword_audit.py`, `tests/test_keyword_research_v2.py`, `tests/test_keyword_research_v21.py`, worker/API tests | PARTIAL | No authorized SERP/search-volume provider adapter was found. Preserve estimates vs observed values; provider choice/credentials are unresolved. |
| M05 | Evidence-first semantic/content intelligence | `src/sga/advanced_content/`, `src/sga/keyword_research_v2/`; relevant routes | `uv run pytest -q tests/test_advanced_content.py`: **54 passed**; credential-rejection regressions cover request/page, sitemap, site-discovery, canonical, and raw-href evidence | PARTIAL | Advanced-content crawl URL credentials are rejected before evidence integration/model use. Continue auditing expert-evidence approval, claim handling, and keyword-research integration. |
| M06 | Comparable competitor analysis with source limitations | `src/sga/competitor_intelligence/`; `/api/v1/seo/competitor-audit` | `tests/test_competitor_intelligence.py` | PARTIAL | No live provider/discovery integration; report paths and provenance need end-to-end review. |
| M07 | Structured data checks and evidence references | `src/sga/structured_data/`; `/api/v1/seo/structured-data-audit` | `tests/test_structured_data.py`, `tests/test_structured_data_agent.py` | PARTIAL | Verify every supported syntax/vocabulary and the complete requirement matrix; no rich-result guarantee. |
| M08 | Performance evidence and trust analysis | `src/sga/performance/`; `/api/v1/seo/performance-evidence-audit` | `tests/test_performance_evidence.py`; performance documentation/baseline | PARTIAL | Supplied-data analysis exists; no live PageSpeed/Search Console integration verified. Separate lab/field data and freshness across all results. |
| M09 | Search Console metrics, history, change detection, alerts | No verified Search Console adapter; performance schemas handle caller-supplied evidence | Offline performance tests only | BLOCKED | No approved credentials/property access/provider contract. Implement/mock an adapter only after provider authorization and contract are agreed; live verification requires credentials. |
| M10 | Research-only off-page/backlink intelligence; never outreach or placement | `src/sga/backlink_audit/`, keyword-research worker; backlink/keyword routes | `tests/test_backlink_audit.py`, `tests/test_keyword_research_worker.py` | PARTIAL | No backlink provider integration verified. Linux/systemd enforcement not verified on this macOS host. No outreach/link placement. |
| C-01 | Claude routing, schemas, retries, cost/token limits, telemetry | `src/sga/llm/`, `src/sga/agents/`; selected API flows | `uv run pytest -q tests/test_model_router.py tests/test_claude_client.py tests/test_claude_budget.py`: **35 passed** after fixing large-prompt output pricing and conservative cache-read reservation | PARTIAL | Mocked route/client evidence exists; reconcile every requirement against current Anthropic docs and actual responses. Live API and billed usage not exercised. |
| C-02 | Main Agent coordinates all requested modules deterministically | `src/sga/agents/main_agent.py`, `src/sga/api.py` | Main SEO graph and individual module API tests | PARTIAL | No unified SEO/GEO/AEO top-level orchestration or common module-result contract. GEO/AEO must remain explicitly unavailable. |
| DB-01 | PostgreSQL schema, migrations, and transactional service | `src/sga/database/`, `migrations/`, `tests/test_database.py`, `tests/test_database_postgres.py` | Models/configuration tests; Alembic history/offline render | BLOCKED | No safe disposable DB available. Operator must provide local `sga_test_*` DB, set `SGA_TEST_DATABASE_URL` and `SGA_TEST_DATABASE_DISPOSABLE=1`, and allow temporary-schema create/drop. |
| AUTH-01 | Bootstrap, Argon2id, session APIs, throttling, audit, admin accounts | `src/sga/auth/`, `/api/v1/auth/*`, `/api/v1/admin/accounts*` | `tests/test_auth.py`, `tests/test_auth_cli.py`; mocked ASGI path tests | PARTIAL | All persisted lifecycle, concurrency, rollback, failure, and audit atomicity tests require DB-01. |
| AUTH-02 | Authentication and property authorization before all protected side effects | `src/sga/api.py`, `src/sga/auth/property_access.py`, `tests/test_auth.py` | Mocked ASGI tests cover unassigned/disabled-property denial before crawler, Claude, report-writer, and worker calls | PARTIAL | Application guards and self-assignment/revocation CLI workflows exist; PostgreSQL persistence/concurrency and full lifecycle acceptance remain blocked by DB-01. No real browser/TLS verification. |
| RUN-01 | Durable run lifecycle, idempotency, cancellation, recovery, status | No unified run persistence/coordinator found | No end-to-end lifecycle tests found | BLOCKED | Depends on DB-01 and approved run semantics. Do not promise exactly-once execution. |
| UI-01 | Same-origin functional dashboard using real APIs | No frontend/dashboard assets found | No browser UI tests found | BLOCKED | Depends on stable authenticated/property-authorized APIs; no mock-only dashboard as completion. |
| REP-01 | Consolidated report, evidence, artifact history | `src/sga/reporting.py`, module-specific report renderers | Module report/security tests | PARTIAL | No unified run report, durable artifact references, or authorized artifact retrieval path found. |
| DEL-01 | Slack delivery with failure/idempotency handling | No Slack adapter found | No Slack integration tests found | BLOCKED | Requires approved Slack credentials, channel/authorization contract, and durable report/run status. No Slack calls made. |
| OPS-01 | Private loopback operation, health/readiness, recovery, resource bounds | `src/sga/process_coordination.py`, API lifespan/config, crawler/worker controls | Process coordination and route tests | PARTIAL | No actual TLS deployment, PostgreSQL backup/restore, Linux systemd enforcement, or production hosting tested. `/health` is liveness, not end-to-end readiness. |
| PERF-01 | Measured performance against explicit acceptance targets | `docs/PERFORMANCE_BASELINE.md`, `docs/CLAUDE_PERFORMANCE_BASELINE.md`, M9 baseline | Existing offline benchmark/test artifacts | PARTIAL | Targets and measured results must be reconciled to current implementations; no new benchmark was executed for this inventory. |

## Current verification evidence

Recorded during the Phase 2C.2 verification:

- `uv run pytest -q`: **796 passed, 3 skipped**. This is regression evidence
  for that run, not proof of untested requirements.
- `uv run ruff check .`: passed.
- Ruff formatting check for 27 modified/added Python paths: passed.
- `uv lock --check`: passed.
- `uv run alembic history`: linear history ends at
  `0002_auth_sessions_limits`.
- Offline `alembic upgrade head --sql` rendered successfully; it did not
  connect to or migrate a database.
- PostgreSQL integration test: **SKIP/BLOCKED**, because no disposable local
  database or explicit confirmation was configured.
- Pyright/basedpyright: unavailable in the environment.
- Crawler SSRF/TLS tests: **58 passed**.
- Current `uv run pytest -q tests/test_crawler.py tests/test_crawler_urls.py tests/test_crawler_tls.py`:
  **67 passed**, including robots-declared sitemap parsing, sitemap index
  traversal, global file limits, allowlist filtering, UTF-8/UTF-16 DTD/entity
  rejection, and robots precedence/denial checks.
- `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-3.lock uv run pytest -q -rs`:
  **804 passed, 3 skipped**. This run includes the sitemap-discovery and
  large-prompt pricing corrections, but predates the later robots precedence
  correction. The skips are the PostgreSQL integration test
  (no explicitly disposable DB), and two opt-in live Claude tests (no live
  credentials/authorization). The default lock was held by an already-running
  Uvicorn process (PID 29173); the full suite was rerun with a dedicated lock
  path. That server was not stopped, and the temporary test lock file was
  removed after verification.
- `uv run ruff check .`: passed. `uv run ruff format --check
  src/sga/crawler/service.py src/sga/crawler/schemas.py tests/test_crawler.py
  src/sga/llm/model_registry.py tests/test_model_router.py`: passed. Scoped
  `git diff --check` for the crawler and pricing changes: passed.
- Focused Claude routing/client/budget tests after pricing correction:
  `uv run pytest -q tests/test_model_router.py tests/test_claude_client.py tests/test_claude_budget.py` — **35 passed**.
- After adding robots sitemap denial and rule-precedence coverage, the final
  crawler suite `uv run pytest -q tests/test_crawler.py tests/test_crawler_urls.py tests/test_crawler_tls.py` passed: **67 passed**.
- Final full regression after both the robots and pricing changes:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-4.lock uv run pytest -q -rs`
  — **807 passed, 3 skipped**. Skips remain PostgreSQL integration and two
  expressly opt-in live Claude tests.
- Sitemap evidence integration focused run:
  `uv run pytest -q tests/test_crawler.py tests/test_crawler_urls.py tests/test_crawler_tls.py tests/test_technical_audit.py`
  — **89 passed**.
- Latest complete regression after crawler-to-technical-audit sitemap evidence:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-5.lock uv run pytest -q -rs`
  — **810 passed, 3 skipped**. PostgreSQL and both live Claude integrations
  remain skipped for the documented external prerequisites.
- Latest complete regression after sitemap-evidence credential validation:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-6.lock uv run pytest -q -rs`
  — **811 passed, 3 skipped**. PostgreSQL integration and both explicitly
  opt-in live Claude integrations remain skipped. The focused credential test
  also passed independently (**1 passed**).
- Latest complete regression after on-page and link-audit sitemap-evidence
  credential validation:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-7.lock uv run pytest -q -rs`
  — **812 passed, 3 skipped**. Each focused credential regression passed
  independently (**1 passed each**); PostgreSQL and both live Claude
  integrations remain skipped for the documented external prerequisites.
- Latest complete regression after expanding URL credential validation across
  on-page and link-audit crawl evidence:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-8.lock uv run pytest -q -rs`
  — **821 passed, 3 skipped**. The complete on-page and link-audit suites
  passed (**65 passed**); PostgreSQL and both explicitly opt-in live Claude
  integrations remain skipped.
- Following that stage, `uv run ruff check .`, the scoped Ruff formatting
  check for 11 changed Python files, and scoped `git diff --check` all passed.
- The full advanced-content suite passed after adding crawl URL credential
  rejection: `uv run pytest -q tests/test_advanced_content.py` — **54 passed**.
- Latest complete regression after the advanced-content request-boundary fix:
  `SGA_COORDINATION_LOCK_FILE=/tmp/sga-v9-verification-stage-9.lock uv run pytest -q -rs`
  — **827 passed, 3 skipped**. PostgreSQL integration and both live Claude
  tests remain skipped for their explicit external prerequisites.
- Latest lint/format/diff checks passed: `uv run ruff check .`; Ruff formatting
  check for 13 mission-stage Python files; scoped `git diff --check`.
- Final repository lint and changed-file formatting checks passed:
  `uv run ruff check .`; `uv run ruff format --check src/sga/crawler/schemas.py
  src/sga/crawler/service.py src/sga/technical_audit/engine.py
  src/sga/link_audit/schemas.py tests/test_crawler.py
  tests/test_technical_audit.py tests/test_link_audit.py
  src/sga/llm/model_registry.py tests/test_model_router.py`. The scoped diff
  whitespace check passed. The dedicated test lock was removed afterward.
- HTTPS cookie/CSRF/Host/Origin checks are synthetic ASGI tests, not browser
  tests against a deployed TLS listener.
- `git diff --check` reports a pre-existing trailing whitespace at
  `src/sga/llm/model_router.py:69`; preserve unless separately authorized.

This status file is a tracked-worktree snapshot, not a substitute for re-running
the commands for a later implementation stage. Update counts and statuses only
with actual command output.

## Dependency order and next executable stages

1. **Complete evidence-backed module and Claude audit.** Trace the named
   acceptance requirements to source and tests; capture gaps without assuming
   provider behavior or changing module contracts.
2. **Unblock DB-01 externally.** Operator provisions an explicitly disposable
   local PostgreSQL database and supplies the environment variables above.
   Then run migration and auth lifecycle tests and fix only demonstrated
   failures.
3. **Complete local-beta authorization acceptance.** The application-layer
   session and property-assignment guards are implemented, with mocked ASGI
   coverage for anonymous-route rejection, assigned-property deterministic
   analysis, unassigned-crawl denial before crawler execution, and safe
   database-failure handling. Re-run the current focused/full suites; actual
   PostgreSQL verification remains blocked until an explicitly disposable
   database is available. Property enrollment/assignment provisioning and
   transactionally coordinated revocation remain separate prerequisites.
4. **Build the persistent run layer and common result/evidence adapters.**
   Prerequisite: verified DB-01 and AUTH-02. Specify idempotency, deadlines,
   failure, and recovery before implementation.
5. **Add the real dashboard on stable authenticated APIs.** Browser tests must
   cover the actual same-origin flow and authorization boundaries.
6. **Add consolidated reports and artifacts.** Keep generation separate from
   delivery and link each artifact to an authorized run.
7. **Add scheduled triggers and Slack only after persistence, authorization,
   and reporting.** Live integration remains gated by explicit credentials and
   operator approval.
8. **Run operational/performance acceptance.** Include supported-host
   systemd/TLS/database recovery checks only in approved, controlled
   environments; do not describe macOS mocks as Linux enforcement.

No phase after the current inventory is declared complete by this register.
Continue independent, safe work while DB-01 is blocked, but do not build
transactional authorization or durable orchestration on mock-only assumptions.

## Local-beta API authorization gate

- The main API router requires the browser-request policy and an authenticated
  session; `/health` is intentionally public, while system status is protected.
- All registered SEO, crawl, competitor, backlink, keyword, and keyword
  research operations check that their submitted first-party hosts resolve to
  one active property with an active account assignment before route work.
  An administrator-only local CLI workflow provisions one exact hostname and
  self-assignment. It is not available as an API operation and does not
  establish website ownership.
- Focused ASGI authentication/property tests cover all main operational routes
  for missing sessions, administrator-only account APIs, CSRF, safe
  database-failure handling, assigned-property deterministic analysis, and
  unassigned-property denial before crawler, Claude, report-writer, and
  isolated-worker execution.
- Earlier complete offline regression, before the provisioning workflow:
  `uv run pytest -q -rs` — **847 passed, 3 skipped**. Skips are the explicitly
  gated PostgreSQL integration test and two opt-in live Claude tests; none was
  executed against an external service or database.
- Earlier focused authorization and crawler SSRF/TLS regression:
  `uv run pytest -q tests/test_auth.py tests/test_crawler.py tests/test_crawler_urls.py tests/test_crawler_tls.py`
  — **100 passed**.
- Ruff and formatting checks recorded above predate the current
  property-provisioning changes and must not be used as evidence for those
  changes.
- No disposable PostgreSQL instance was configured, so actual database-backed
  session, property, migration, and transactional authorization acceptance is
  still **BLOCKED**. ASGI tests are synthetic and do not verify a real browser
  or deployed TLS listener. Do not start a beta audit until PostgreSQL
  acceptance has passed and the operator has explicitly approved hostname
  enrollment through the CLI.

## Property provisioning, revocation, and test-override review

- `sga auth provision-property --login ... --display-name ... --hostname ...`
  uses the existing login/session service, revalidates the current
  administrator and session in the transaction, then atomically creates an
  active property, exact hostname, self-assignment, and audit event. It does
  not create an administrator, grant another account access, resolve DNS,
  contact the website, or crawl it. The operator must independently establish
  authority over the hostname.
- `sga auth revoke-property --login ... --hostname ...` requires an exact
  hostname confirmation and current administrator login. In one transaction,
  it revalidates the actor/session, disables exactly the property selected by
  the registered hostname, revokes all active assignments for that property,
  preserves the host row, and writes an audit event. A repeat is recorded as
  `already_revoked`; missing or ambiguous matches fail without changing target
  records. Database commit errors are reported as potentially uncertain, with
  instructions to inspect audit history before retrying. No external activity
  is performed.
- The autouse `authorize_existing_api_behavior_tests` fixture in
  `tests/conftest.py` applies only to modules named in
  `_API_BEHAVIOR_TEST_MODULES`: `test_advanced_content.py`,
  `test_backlink_audit.py`, `test_competitor_intelligence.py`,
  `test_crawler.py`, `test_keyword_audit.py`, `test_keyword_research_api.py`,
  `test_link_audit.py`, `test_live_claude.py`, `test_onpage_audit.py`,
  `test_performance_evidence.py`, `test_structured_data.py`,
  `test_structured_data_agent.py`, and `test_technical_audit.py`.
  In those files it replaces auth and browser dependencies and makes
  `sga.api.require_property_assignment` a no-op; those tests validate route
  behavior, not security boundaries.
- `tests/test_api.py` has a module-local app wrapper that overrides
  `get_authenticated_account` and `validate_browser_request`, plus an
  autouse fixture that bypasses property authorization for its API-engine
  behavior tests.
- `tests/test_auth.py` is outside that allowlist and has no test-local auth or
  property bypass. Its dedicated check asserts an empty
  `app.dependency_overrides` mapping and verifies that the API points at the
  real `require_property_assignment` helper. Its side-effect denial cases
  assert crawler, Claude, report-writer, and worker fakes are not invoked.
- The separate autouse network-isolation fixture applies to all tests. It
  blocks external network access and replaces Anthropic with an offline stub
  except when one exact live-test node is explicitly selected with its
  opt-in flag and API key. No live test is part of ordinary offline validation.
- Verification for the previous provisioning stage:
  - `uv run pytest -q tests/test_auth.py tests/test_property_cli.py` —
    **PASS**, exit 0, 58 passed.
  - `uv run pytest -q -rs` — **PASS**, exit 0, 872 passed and 3 skipped.
    The skipped checks are the PostgreSQL integration test and the two
    explicitly opt-in live Claude tests; none was executed.
  - `uv run ruff check .` — **PASS**, exit 0.
  - `uv run ruff format --check` on the nine auth/API Python files —
    **PASS**, exit 0. Repository-wide `uv run ruff format --check .` reports
    157 formatted files and the pre-existing formatting discrepancy in
    `src/sga/llm/model_router.py:69`; it was preserved as previously directed.
  - `git diff --check -- . ':!src/sga/llm/model_router.py'` — **PASS**, exit
    0. Unscoped `git diff --check` reports the same preserved trailing
    whitespace at `src/sga/llm/model_router.py:69`.
  - `pyright` and `basedpyright` are unavailable; no configured type checker
    was found. The `tests/test_database_postgres.py` opt-in guard was verified:
    `SGA_TEST_DATABASE_URL` was unset and
    `SGA_TEST_DATABASE_DISPOSABLE` was not confirmed, so no database was
    contacted.

### Property revocation stage verification

- `uv run pytest -q tests/test_auth.py tests/test_property_cli.py` — **PASS**,
  exit 0, 68 passed.
- `uv run pytest -q -rs` — **PASS**, exit 0, 882 passed and 3 skipped. Skips
  are the PostgreSQL integration test and two opt-in live Claude tests; no
  external or database request was made.
- `uv run ruff check .` — **PASS**, exit 0.
- `uv run ruff format --check src/sga/auth/service.py src/sga/auth/cli.py tests/test_auth.py tests/test_property_cli.py`
  — **PASS**, exit 0; all four changed Python files are formatted.
- `git diff --check -- . ':!src/sga/llm/model_router.py'` — **PASS**, exit 0.
- PostgreSQL acceptance remains **BLOCKED**: `SGA_TEST_DATABASE_URL` is unset
  and `SGA_TEST_DATABASE_DISPOSABLE` is not confirmed. Mocked tests do not
  establish PostgreSQL transaction, persistence, or concurrency acceptance.
  No browser or deployed TLS listener has been tested.