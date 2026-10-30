# SGA Local Beta Verification Record

**Verification date:** 28 October 2026<br>
**Scope:** Local beta verification only<br>
**Status:** Automated regression and selected local HTTPS checks passed. This is not production-readiness certification.

## 1. Automated test evidence

### Latest full-suite result

- **Passed:** 889
- **Skipped:** 3
- **Failed:** 0
- **Duration:** 88.72 seconds
- **Command:** `pytest -q -rs`

A separate full-suite run also passed with 889 passed and 3 skipped in 45.54 seconds.

### Focused regression results

- Auth cache middleware tests: **4 passed** in 0.11 seconds.
- Focused authentication/API regression: **83 passed** in 9.17 seconds.

### Skipped tests and reasons

1. `tests/test_database_postgres.py:26`
   - Requires an explicitly configured disposable local PostgreSQL test database and `SGA_TEST_DATABASE_DISPOSABLE=1`.
   - This test was skipped in the latest full-suite run.

2. `tests/test_live_claude.py:12`
   - Requires `SGA_RUN_CLAUDE_INTEGRATION=1` and `ANTHROPIC_API_KEY`.
   - Not run because live Claude integration may incur charges.

3. `tests/test_live_claude_haiku.py:240`
   - Requires `SGA_RUN_CLAUDE_HAIKU_LIVE=1` and `ANTHROPIC_API_KEY`.
   - Not run because live Claude integration may incur charges.

**Policy:** Keep live Claude tests disabled unless the user explicitly authorizes billable API usage.

A previous separate PostgreSQL integration-test run was reported as passing against a disposable test database, with its temporary schema cleaned up. That prior result does not replace a fresh run when PostgreSQL integration coverage is required for a new release decision.

## 2. Local HTTPS smoke checks

The local HTTPS server was tested on `https://127.0.0.1:8443`. The self-signed certificate is for local verification only; browser trust warnings are expected.

| Probe | Observed result | Assessment |
|---|---|---|
| `GET /api/v1/auth/session` without credentials | 401 Unauthorized; `Cache-Control: no-store` | Expected unauthenticated response |
| `GET /api/v1/admin/accounts` without credentials | 401 Unauthorized; `Cache-Control: no-store` | Expected unauthenticated response |
| `GET /health` | 200 OK | Health endpoint responded successfully |
| Auth request with a blocked host value | 400 Bad Request; `Cache-Control: no-store` | Host validation rejected the request |

The server logs confirmed the observed statuses. The server was stopped cleanly after these probes.

These checks cover only the listed requests and do not establish comprehensive security or authorization correctness.

## 3. Auth response cache-control change

The following source and test files were changed:

- `src/sga/auth/cache_middleware.py`
- `tests/test_auth_cache_middleware.py`
- `src/sga/api.py`

The API registers `AuthNoStoreMiddleware`. Responses under `/api/v1/auth/` and `/api/v1/admin/` receive `Cache-Control: no-store`, including error responses. The middleware does not add this header to `/health`.

Evidence recorded:

- Focused middleware tests: 4 passed.
- Focused authentication/API regression: 83 passed.
- Full regression after the middleware change: 889 passed, 3 skipped.
- Live HTTPS smoke checks: the listed responses matched expectations.

## 4. TLS and local configuration notes

Previously checked local TLS details:

- Certificate and private key are stored under `$HOME/.config/sga/local-tls/`.
- The directory has restrictive permissions; the private key is mode 600 and the certificate is mode 644.
- The certificate uses RSA 3072 and SHA-256, includes localhost, `127.0.0.1`, and `::1` SANs, and has server-authentication EKU.
- The certificate and private key public hashes matched.
- The certificate validity window is 28 October through 27 November 2026.
- No Keychain trust changes were made.
- Local test configuration restricts allowed hosts and origins to the configured loopback HTTPS endpoints, uses secure auth cookies, and disables insecure development authentication.

These are recorded local checks, not a substitute for validating certificate lifecycle, deployment secrets, reverse-proxy behavior, and production TLS configuration.

## 5. Test execution caveat

An intermediate full-suite run while Uvicorn was still running produced 887 passed, 2 failed, and 3 skipped. The failures were in:

- `tests/test_link_audit.py::test_api_offline_mode_uses_no_crawler_network_or_claude`
- `tests/test_link_audit.py::test_crawl_request_mode_keeps_crawler_flag_and_loopback_guards`

Both failures were caused by the coordination lock reporting that another service worker was active. After the server was stopped, the subsequent full-suite run passed.

**Operational rule:** Stop the local Uvicorn server before running the full test suite because the application supports only one service worker under this coordination lock.

## 6. Outstanding work and limitations

Previously identified M9.1 items remain open unless separately verified as resolved:

- Historical repository formatting debt.
- Larger-batch performance optimization follow-up.
- Nine Pyright typing errors in the link-audit area: eight `str` to `AnyHttpUrl` field mismatches and one async callback mapping issue.
- Forty-seven formatting diffs remained after three files were formatted; AST equivalence was checked for those formatting changes.
- Git had been initialized, but there were no tracked files or commits at the time of the earlier check.
- A SHA-256 manifest covered 114 source/configuration/test files, but repository history, rollback capability, and off-device backup were not established by that manifest.

Recheck each item before deciding whether it remains open; this record does not claim that later changes have been inspected.

## 7. Recommended next checks

1. Confirm the current working tree and inspect the existing diff before making further changes.
2. If PostgreSQL integration coverage is needed, verify the target is a disposable local test database with the expected `sga_test_` name before enabling the gated test.
3. Keep live Claude integration tests skipped unless billable usage is explicitly approved.
4. Resolve or formally defer outstanding typing and performance work with evidence.
5. Establish safe Git tracking, rollback, and off-device backup practices without staging secrets or overwriting existing work.
6. Repeat relevant focused tests and the full suite with the application server stopped before closing the milestone.

## 8. Conclusion

The recorded local-beta evidence supports a passing automated regression run and successful selected HTTPS smoke checks. Three tests were skipped for explicit environmental or billing-related reasons. Remaining engineering, repository-management, and production-hardening items must be assessed separately.

**No production-readiness claim is made by this report.**

## 9. Supplemental verification evidence reported for 29 October 2026

The following newer results were supplied for this record on 29 October. They
are supplemental to, and do not replace or rewrite, the historical 28 October
results above. The underlying command transcripts were not supplied here, so
these are recorded as reported evidence rather than as commands independently
executed during the website-audit attempt.

| Check | Reported result | Evidence qualification |
|---|---|---|
| Full regression | **893 passed, 2 skipped, 0 failed** | The exact invocation and duration were not included with the supplied result. |
| PostgreSQL integration test | **PASS** | Reported as passed. The execution transcript and database target are not included here; this report did not connect to a database. |
| Ruff lint | **PASS** | Reported as passed; exact invocation was not supplied. |
| Ruff format check | **PASS**, 162 files already formatted | Reported as passed; exact invocation/scope was not supplied. |
| `git diff --check` | **PASS** | Reported as passed; the checked diff scope was not supplied. |
| Live Claude tests | **2 skipped** | They require explicit per-test opt-in and may incur API charges. No Claude request was made for this report. |

These reported results do not establish that the database target used for the
PostgreSQL test was disposable unless its test output/configuration is
independently reviewed. No TLS test is represented as rerun on 29 October.
The local HTTPS checks in section 2 remain historical 28 October evidence.

## 10. Guava Trees read-only beta audit — 29 October 2026

### Supported workflow and safety gates inspected

The documented crawl workflow is the authenticated local API endpoint
`POST /api/v1/crawl`, followed by deterministic audit endpoints using the
returned crawl evidence. Relevant documented endpoints include:

- `POST /api/v1/seo/technical-audit`
- `POST /api/v1/seo/onpage-audit`
- `POST /api/v1/seo/link-audit`
- `POST /api/v1/seo/keyword-audit`

The endpoints require an authenticated session and active property assignment.
The crawl endpoint additionally requires `SGA_CRAWLER_ENABLED=true` and a
loopback caller. The documentation and implementation inspected describe a
bounded HTTPS-only crawler restricted to `guavatrees.com` and
`www.guavatrees.com`, with DNS validation/pinning, redirect validation,
robots handling, request limits, and GET-only fetches. Technical, on-page,
link, and keyword analyses are deterministic on supplied crawl evidence and
do not require Claude. Search intent is based on configured indicators and is
not live SERP evidence. Markdown reports are generated by explicit offline
scripts from saved evidence; no report is automatically published.

### Readiness and execution decision

The audit was **BLOCKED before contacting the target website**:

- Effective local configuration inspection reported
  `crawler_enabled=false`, `auth_cookie_secure=true`,
  `anthropic_key_configured=true`, and
  `report_output_root_configured=false`. No credential value was printed.
  The read-only probe was:

  ```sh
  uv run python -c 'from sga.config import get_settings; s=get_settings(); print(f"database_configured={s.database_url is not None}"); print(f"crawler_enabled={s.crawler_enabled}"); print(f"anthropic_key_configured={s.anthropic_api_key is not None}"); print(f"report_output_root_configured={s.report_output_root is not None}"); print(f"auth_cookie_secure={s.auth_cookie_secure}"); print(f"allowed_hosts={len(s.auth_allowed_hosts)}"); print(f"fast_model={s.claude_fast_model}"); print(f"balanced_model={s.claude_balanced_model}"); print(f"advanced_model={s.claude_advanced_model}"); print(f"claude_output_limit={s.claude_max_output_tokens}"); print(f"request_cost_ceiling_usd={s.claude_request_cost_limit_usd}"); print(f"audit_cost_ceiling_usd={s.claude_audit_cost_limit_usd}")'
  ```

  It exited **0** and reported a configured database URL, crawler disabled,
  Anthropic key configured, reports root unset, secure cookies enabled, two
  allowed hosts, defaults `claude-haiku-5-5` / `claude-sonnet-5-5` /
  `claude-opus-5-5`, output cap 1,024 tokens, request ceiling `$0.10`, and
  audit ceiling `$0.50`. These are configuration observations only: no model
  was selected or used for the audit, and the database URL value/target was
  not printed or inspected.
- No local API server was running. The liveness probe
  `curl --silent --show-error --max-time 3 --include http://127.0.0.1:8000/health`
  exited **7** with “Failed to connect … port 8000”; this contacted only the
  local loopback address, not `guavatrees.com`.
- The database target was subsequently verified using a read-only connection:
  host `127.0.0.1`, database `sga_local_beta`, driver `postgresql+psycopg`,
  server address `127.0.0.1/32`. No URL, username, or password was printed.
  The transaction was explicitly read-only. It found one total and enabled
  account and one `administrator` role membership; no account login name or
  credential was retrieved. Neither `guavatrees.com` nor
  `www.guavatrees.com` has a registered host row, active property, or active
  assignment. The database name identifies a local beta database, but the
  database contents do not independently establish operator authorization.
- No authenticated session or current property assignment was supplied for
  the target. Although one administrator-role membership exists, its login
  identity and password were not inspected or supplied. No server was started,
  administrator bootstrapped, property provisioned, or authorization-denial
  request made.
- Because the Anthropic key is configured and live Claude use was not
  separately authorized, no Claude-capable request was sent.

Accordingly, `POST /api/v1/crawl` and every analysis endpoint listed above
were **not invoked**. Pages discovered/fetched/analyzed: **0** because no
crawl was started; skipped-page count, crawl runtime, and target fetch failures
are **not applicable/not measured**. No report files or output paths were
generated. No representative page findings or false-positive assessment can
be reported.

| Capability / acceptance check | Result | Evidence or blocker |
|---|---|---|
| Website crawling and page discovery | **BLOCKED / NOT RUN** | Crawler disabled in effective configuration; API not running; no authenticated session/active property assignment. |
| Technical SEO checks | **BLOCKED / NOT RUN** | Deterministic endpoint exists, but no crawl evidence was collected. |
| Titles, meta descriptions, headings, and page structure | **BLOCKED / NOT RUN** | Crawler evidence and deterministic on-page endpoint exist; no target evidence was collected. |
| Internal/outbound link checks | **BLOCKED / NOT RUN** | Link-audit endpoint is evidence-driven; no target crawl was run. Outbound link destinations are not fetched by this analysis. |
| Keyword/content/search-intent recommendations | **BLOCKED / NOT RUN** | No crawl evidence or target keyword/intent inputs supplied. Live SERP metrics/intent are not implemented by this offline path. |
| Markdown report generation | **BLOCKED / NOT RUN** | No saved evidence exists from this audit; no output directory was selected, and no files were written. |
| No Claude charges | **PASS for this attempt** | No model call or Claude-capable route request was made; configured key remains unused. No model was selected or used. |
| No website writes, publishing, or outreach | **PASS for this attempt** | The audit did not contact the website. Inspected workflow is GET-only crawling and analysis/report generation; no publish or outreach action was invoked. |
| No repository commit or merge | **PASS for this attempt** | No commit or merge was performed. |
| SSRF/TLS/auth controls preserved | **PASS by inspection; runtime audit NOT RUN** | No control was bypassed; no crawler/TLS request was attempted. |

No findings, page counts, output paths, or content-safety conclusions are
invented. The only network probe in this section was the failed loopback
liveness check shown above. No request was sent to `https://guavatrees.com/`.

### Next safe step

The exact next action requiring operator approval is to confirm that
`sga_local_beta` is the dedicated authorized beta database, that the existing
administrator account is the intended test operator, and that this operator is
authorized to enroll `guavatrees.com`. Do not send the password in chat. The
operator can then run the documented provisioning command in a trusted local
terminal, where it prompts for the current administrator password:

```sh
uv run sga auth provision-property \
  --login <authorized-administrator-login> \
  --display-name "Guava Trees" \
  --hostname guavatrees.com
```

This is a persistent, audited database change; it was not run. After the
operator confirms the provisioning result, the current secure-auth settings
allow a one-worker HTTPS listener on port 8000 with the existing local
certificate:

```sh
SGA_CRAWLER_ENABLED=true uv run uvicorn sga.main:app \
  --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers \
  --ssl-certfile "$HOME/.config/sga/local-tls/localhost-cert.pem" \
  --ssl-keyfile "$HOME/.config/sga/local-tls/localhost-key.pem"
```

The relevant supported settings are `SGA_CRAWLER_ENABLED=true`,
`SGA_DATABASE_URL` (or its documented `DATABASE_URL` alias), and the exact
HTTPS `SGA_AUTH_ALLOWED_HOSTS` / `SGA_AUTH_ALLOWED_ORIGINS` values. Current
defaults already include `localhost:8000`, `127.0.0.1:8000`,
`https://localhost:8000`, and `https://127.0.0.1:8000`; secure cookies are
enabled. The local certificate exists with mode 0644 and key mode 0600; local
certificate inspection showed SANs for localhost, 127.0.0.1, and ::1 and a
validity window through 27 November 2026. This is file/certificate inspection,
not a TLS listener test.

After startup, log in through `/api/v1/auth/login` using the authorized
operator account and the exact same HTTPS host/origin; retain the session and
CSRF cookies locally. Then submit one bounded request to
`POST /api/v1/crawl` for `https://guavatrees.com/` (documented example:
`max_pages=10`, `max_depth=1`) with the session cookie, CSRF cookie/header, and
matching Origin. Do not set `use_claude_semantics`. Save the returned crawl
evidence locally and use the existing deterministic audit endpoints and
offline report scripts (`scripts/generate_technical_seo_reports.py`,
`scripts/generate_onpage_seo_reports.py`,
`scripts/generate_link_intelligence_reports.py`, and
`scripts/generate_keyword_reports.py`) to produce the requested analyses. This
plan has not been executed. No production-readiness claim is made.
