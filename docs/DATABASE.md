# PostgreSQL database foundation

Fresh targeted PostgreSQL/authentication acceptance passed on 30 October 2026:
**99 tests passed**, including the disposable PostgreSQL integration test.
See [the dated verification record](DATABASE_AUTH_VERIFICATION_2026-10-30.md)
for isolation, coverage, and remaining acceptance scope. Historical blocker
statements below do not supersede that evidence.

The database foundation provides PostgreSQL-backed schema models, an
asynchronous SQLAlchemy engine/session factory, and explicit Alembic
migrations. Phase 2C.2 adds local account authentication, browser sessions,
bootstrap, login throttling, audit events, and administrator account APIs.
An authenticated administrator can enroll one exact hostname and assign it to
their own account through the local `sga auth provision-property` CLI command;
property enrollment and assignment management are not exposed through the API.
The authenticated browser dashboard and property-scoped audit history are
implemented; see [dashboard and history](DASHBOARD_AND_HISTORY.md).

## Local connection configuration

Set `SGA_DATABASE_URL` in the service's protected environment or an approved
secret store. The URL must use `postgresql+psycopg`, include a user and
database name, and explicitly select a local host (`localhost`, `127.0.0.1`,
`::1`) or an absolute Unix socket path in the `host` query parameter. Remote
database hosts are rejected.

Example shape only; replace the placeholder and never commit real credentials:

```text
SGA_DATABASE_URL=postgresql+psycopg://sga_app:REPLACE_ME@localhost/sga_local
```

The service process must have access only to the least-privilege runtime
database role. Use a separate schema-owner/migration role for schema changes.
Do not use a PostgreSQL superuser for the application. PostgreSQL should listen
only on local IPC/loopback; this application does not configure PostgreSQL or
create database roles.

The database URL is optional to start the application and serve public
`/health`. Authenticated API operations require PostgreSQL for session and
property-assignment checks and fail closed with a service-unavailable response
if it is not configured. No in-memory persistence fallback exists. Configured
engines are created without opening a connection and disposed at application
shutdown. Connection and statement timeouts and pool bounds are configurable
through `SGA_DATABASE_*` settings.

## Schema and migration workflow

The identity migrations create accounts, stable administrator/operator roles,
Argon2id credential metadata, opaque-session token digests, CSRF digests,
registered properties and exact hosts, account-property assignments,
security audit events, a singleton bootstrap-state row, and persistent login
rate-limit buckets. They seed roles, bootstrap state, and the global login
throttle bucket; they do not create accounts or credentials.

Review the configured local target before running a migration:

```sh
uv run alembic history
uv run alembic current
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "describe schema change"
```

Migrations are never run automatically by application startup. Downgrade is
intentionally disabled because dropping identity, assignment, session, and
audit data is destructive. Recover by restoring a verified backup or by
applying a reviewed forward migration. Do not point migration commands at a
production or existing user database during tests.

## Bootstrap, login, and account administration

Apply reviewed migrations, provide the runtime database URL through the
protected service environment, and create the first administrator from a
trusted local terminal:

```sh
sga auth bootstrap-admin --login <operator-login> --display-name "<display name>"
```

The command prompts twice for the password without echoing it. Passwords are
never command-line arguments, printed, or included in audit metadata. The
command uses the singleton bootstrap row with a row lock and creates the
account, Argon2id credential, administrator grant, bootstrap marker, and audit
event in one PostgreSQL transaction. It fails if migrations are absent, an
administrator already exists, or bootstrap has completed. It creates no
default account/password and does not run migrations.

The FastAPI auth routes are:

| Method | Path | Access |
|---|---|---|
| POST | `/api/v1/auth/login` | Public, exact configured Host and Origin required |
| POST | `/api/v1/auth/logout` | Authenticated session, CSRF token required |
| GET | `/api/v1/auth/session` | Authenticated session |
| GET | `/api/v1/admin/accounts` | Administrator, bounded pagination |
| POST | `/api/v1/admin/accounts` | Administrator, CSRF token required |
| PATCH | `/api/v1/admin/accounts/{account_id}` | Administrator, CSRF token required |
| PUT | `/api/v1/admin/accounts/{account_id}/role` | Administrator, CSRF token required |
| POST | `/api/v1/admin/accounts/{account_id}/password-reset` | Administrator, CSRF token required |

Login uses a generic invalid-credentials response and persistent PostgreSQL
rate-limit buckets. Password hashes use Argon2id with a two-hash default
concurrency bound. Session bearer values are 256-bit random tokens stored only
as SHA-256 digests. The session cookie is HttpOnly, SameSite=Strict, and
Secure by default. A separate random CSRF cookie is readable by the browser
and must match the `X-CSRF-Token` header and the digest bound to that session.
Session validity, expiry, revocation, enabled status, and account auth version
are checked against PostgreSQL on each protected request. Database failure
returns an error; no in-memory authentication fallback exists.
Auth and account-administration request bodies are limited to 64 KiB, and
password values are limited to 128 characters.

For the approved HTTPS origin, use a TLS-enabled loopback ASGI listener (for
example, Uvicorn with locally managed certificate/key files) and keep the
application bound to loopback. The auth API requires an HTTPS ASGI request
scheme in secure mode; a proxy must not downgrade its upstream request to
plain HTTP or rely on an untrusted forwarded-proto header. Configure exact
`SGA_AUTH_ALLOWED_HOSTS` and `SGA_AUTH_ALLOWED_ORIGINS` values for the chosen
local HTTPS host and port. The application rejects forwarded identity/origin
headers, unapproved Host/Origin values, and cross-origin browser metadata.
The default `sga` server remains plain HTTP on loopback; secure cookies will
not be sent over that HTTP endpoint. An insecure HTTP development mode is
available only when both `SGA_AUTH_COOKIE_SECURE=false` and
`SGA_AUTH_ALLOW_INSECURE_DEV=true` are explicitly configured, and it must not
be used for multi-operator deployment.

Example values for a loopback HTTPS terminator on port 8443:

```text
SGA_AUTH_COOKIE_SECURE=true
SGA_AUTH_ALLOWED_HOSTS=["localhost:8443","127.0.0.1:8443"]
SGA_AUTH_ALLOWED_ORIGINS=["https://localhost:8443","https://127.0.0.1:8443"]
SGA_AUTH_SESSION_LIFETIME_MINUTES=480
SGA_AUTH_HASH_CONCURRENCY=2
SGA_AUTH_LOGIN_MAX_FAILURES=5
SGA_AUTH_LOGIN_LOCKOUT_SECONDS=900
SGA_AUTH_GLOBAL_LOGIN_MAX_ATTEMPTS=120
```

Use exact host and origin values for the actual local HTTPS endpoint. The
defaults allow only `localhost:8000` and `127.0.0.1:8000`; do not use wildcard
origins, public hosts, or forwarded identity headers.

An administrator-initiated reset disables login and revokes all account
sessions. Complete that reset from a trusted local terminal using
`sga auth set-password --login <operator-login>`; the command prompts twice
without echoing the password, writes the new Argon2id hash and audit event
atomically, and clears the reset-required flag. Initial account passwords are
submitted only in the authenticated account-creation request and are omitted
from the response; administrators must convey them to users through an
approved separate channel. If no administrator can sign in, a person with
authorized access to the designated machine and its protected database
configuration can use `sga auth recover-admin-password --login <admin-login>`.
That local break-glass command only targets an existing administrator,
re-enables it, revokes all sessions, and records an audit event. Protect OS
access and database credentials accordingly.

## API authorization boundary

`/health` is intentionally public and returns only a liveness result.
`/api/v1/system/status` requires an authenticated session. Login is public;
logout and session inspection require a valid session, and all unsafe
authenticated browser requests require the session-bound CSRF cookie/header
pair. Account administration requires an administrator session.

All SEO, crawl, keyword, and research routes require an authenticated session
and an active property assignment. The request's HTTPS/HTTP URL evidence is
resolved by exact hostname against active property hosts and active
account-property assignments; evidence spanning multiple properties or
unregistered hosts is rejected. Crawl checks run before crawler, Claude,
worker, audit-engine, or report-writer work. The crawler retains its separate
loopback-caller, HTTPS-only, host-allowlist, and SSRF checks. System status and
other non-property endpoints require authentication but do not require a
property assignment.

| Method | Path | Access |
|---|---|---|
| GET | `/openapi.json` | Public FastAPI-generated API schema; no operation |
| GET | `/docs` | Public FastAPI Swagger UI |
| GET | `/docs/oauth2-redirect` | Public FastAPI documentation callback |
| GET | `/redoc` | Public FastAPI ReDoc UI |
| GET | `/health` | Public liveness only |
| GET | `/api/v1/system/status` | Authenticated session |
| POST | `/api/v1/seo/analyze` | Authenticated session + assigned property |
| POST | `/api/v1/crawl` | Authenticated session + assigned property + loopback caller |
| POST | `/api/v1/seo/technical-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/performance-evidence-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/structured-data-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/onpage-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/advanced-content-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/competitor-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/link-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/backlink-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/keyword-audit` | Authenticated session + assigned property |
| POST | `/api/v1/seo/keyword-research/v2.3` | Authenticated session + assigned property |

Auth and account-administration routes retain their route-specific access
requirements listed above. Property enrollment and assignment are not exposed
through the API. Use the explicit local CLI workflow below after PostgreSQL
migrations and administrator bootstrap have already been completed:

```sh
uv run sga auth provision-property \
  --login <administrator-login> \
  --display-name "Example Property" \
  --hostname www.example.com
```

The command prompts for the current administrator password without echoing it,
authenticates through the existing login service, then rechecks the active
administrator role and session inside the provisioning transaction. It accepts
only a bare fully qualified DNS hostname (no scheme, path, credentials, port,
wildcard, IP literal, or local-only hostname); it lowercases the name and
removes one final DNS root dot. It creates and approves an active property,
registers its exact host, and creates an active assignment **only for that
authenticated administrator**, in one transaction. A security audit event is
written in that same transaction. An already-registered hostname is rejected
and its denial is audited; database errors abort the transaction. Provisioning
does not resolve DNS, fetch the website, crawl it, or call external services.

The trust boundary is the designated local OS account, its protected
`SGA_DATABASE_URL`, and the administrator's current password. The command does
not bootstrap an administrator or grant assignments to another account. The
operator must independently establish authority over the hostname before
provisioning it. Do not manually edit live database rows as a workaround.

To disable a mistakenly enrolled property and revoke every account assignment,
use the exact registered hostname and an authenticated administrator:

```sh
uv run sga auth revoke-property \
  --login <administrator-login> \
  --hostname www.example.com
```

The CLI requires the operator to type the normalized hostname exactly before
it prompts for the administrator password. In one transaction, the service
revalidates the enabled administrator, role, and current session; locks and
resolves the exact host; changes the property state to `disabled`; revokes each
active assignment with actor and timestamp; and writes a `property_revoked`
audit event. `PropertyHost` has no status column, so the exact host row is
retained for audit/history and to prevent conflicting re-enrollment. The
request-time authorization dependency requires an active property and active
assignment, so a disabled property is denied. A repeat operation is
idempotent and records the `already_revoked` outcome. Missing or ambiguous host
matches are denied and audited without changing property or assignment state.

If PostgreSQL reports a transaction error during revocation, the final commit
may be uncertain; inspect the property audit history and current state before
retrying. The command does not print credentials or session tokens and does not
contact or crawl the registered website. This remains a forward-only recovery
operation; it does not delete the property, host, assignments, or audit history.

Do not expose this service as a multi-operator deployment: transactional
revocation coordination and end-to-end PostgreSQL acceptance still require
verification.

## Authentication test instructions

Run focused offline authentication, model, API-boundary, and migration-chain
tests without credentials or external service calls:

```sh
uv run pytest -q tests/test_auth.py tests/test_database.py tests/test_database_postgres.py
uv run pytest -q tests/test_api.py
uv run ruff check .
```

The PostgreSQL integration test is skipped unless both
`SGA_TEST_DATABASE_URL` and `SGA_TEST_DATABASE_DISPOSABLE=1` identify an
explicit disposable local database. It migrates and exercises concurrent
bootstrap, Argon2id login, failed-login tracking, account creation/reset,
session authentication, logout, and safe downgrade refusal inside a uniquely
named temporary schema. It must not be pointed at an existing operator or
production database.

## PostgreSQL integration tests

Pure model/configuration tests run without PostgreSQL. Migration integration
tests are skipped unless both `SGA_TEST_DATABASE_URL` and
`SGA_TEST_DATABASE_DISPOSABLE=1` are explicitly set. The URL must use a local
PostgreSQL host and a database name beginning with `sga_test_`. The test creates
a uniquely named temporary schema, runs the migrations there, checks the role
seeds and schema, and drops only that schema. Use a newly created disposable
database, not a developer or production database:

```sh
createdb sga_test_phase_2c1
SGA_TEST_DATABASE_URL='postgresql+psycopg://test_user:REPLACE_ME@localhost/sga_test_phase_2c1' \
SGA_TEST_DATABASE_DISPOSABLE=1 \
  uv run pytest tests/test_database_postgres.py
```

The test role must be allowed to create and drop schemas in that disposable
database. After the test, the database itself can be removed by its owner.
Database installation, role provisioning, backups, and restore procedures
remain deployment responsibilities.

## Search Console history

Apply migration `0006_search_console_history` before using these endpoints.
They require an active account assignment to the selected property.

- `POST /api/v1/properties/{property_id}/search-console/import` accepts up to
  500 rows per request. Each row contains `day` (YYYY-MM-DD), `page_url`,
  `query`, `clicks`, `impressions`, and `average_position`.
- `GET /api/v1/properties/{property_id}/search-console/history` accepts
  inclusive `start_date` and `end_date`, plus optional `limit` and `offset`.
  Follow `next_offset` until it is null.

Supply daily web-search totals grouped by date, page, and query. Preserve the
source dates. Import whole daily rows without combining device, country, or
search-type slices. The same property, day, page, and query replace the
previous metrics on reimport. The history endpoints use supplied data and do
not connect to Google.

### Refresh from Google

Use the [property-specific offline grant](../README.md#offline-access-and-renewal)
shared with URL Inspection. SGA keeps OAuth credentials outside PostgreSQL.
Legacy access-token-only installations require manual renewal.

Call `POST /api/v1/properties/{property_id}/search-console/refresh` with
`site_url` (the exact Google property identifier, such as
`sc-domain:guavatrees.com`), `start_date`, and `end_date`. Each request fetches
up to 500 finalized daily web-search rows over up to 31 days. The response
reports the import count, exclusions, and whether the request hit the row cap.
Google may return a sample. An empty response leaves existing rows in place.

Automatic full-site audits read up to 100 rows from the 28 days ending on
the newest saved day. The Markdown records the date range. Refresh the history
before running an audit when you need current data.
