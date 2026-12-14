# Database and authentication acceptance — 30 October 2026

Status: targeted PostgreSQL/authentication acceptance passed. This closes the
missing fresh database execution evidence for the tested contracts; it is not
production or full multi-operator certification.

## Environment and isolation

- The configured local beta database was queried read-only to confirm
  connectivity and that its application role cannot create databases.
- No beta accounts, credentials, properties, migrations, or assignments were
  changed.
- A new temporary PostgreSQL cluster was initialized under a private temporary
  directory, with TCP disabled and a Unix socket inside that directory.
- Acceptance used only `sga_test_auth_acceptance`, with the existing disposable
  test opt-in and a unique temporary schema. Test authentication used synthetic
  credentials. The cluster's test-only owner is not a runtime-role acceptance
  test; least-privilege migration/runtime separation remains to be verified.
- A post-test catalog query confirmed zero remaining `sga_test_*` schemas.
- No website crawl or Claude request was made.

## Changes and verified behavior

Extended `tests/test_database_postgres.py` to exercise the actual property
authorization dependency against committed PostgreSQL state, without API-test
authorization overrides:

- Assigned administrator access succeeds.
- An unassigned operator and an unregistered hostname receive HTTP 403.
- Property revocation removes access immediately on the next authorization
  check, persists assignment revocation metadata, and records an audit event.
- Repeated revocation returns `already_revoked` and records that outcome.
- Password reset rejects the old password and invalidates the existing session.
- Setting a replacement password does not restore the old session.

The existing integration flow also verifies migration/seed creation, hostname
constraints, concurrent administrator bootstrap, password hashing/login,
failed-login tracking, account creation/reset, last-administrator protection,
logout, and refusal of destructive downgrade.

## Results

- Targeted database/auth suite: **99 passed**, 9.28 seconds.
- Ruff lint: **passed**.
- Changed test formatting: **passed**.
- `git diff --check`: **passed**.

The suite comprised `test_database_postgres.py`, `test_auth.py`,
`test_auth_cli.py`, `test_property_cli.py`, `test_database.py`, and
`test_auth_cache_middleware.py`. The database test ran with
`SGA_TEST_DATABASE_URL` pointing only to the isolated test database and
`SGA_TEST_DATABASE_DISPOSABLE=1`.

## Remaining acceptance scope

- Real browser cookie/CSRF behavior and complete HTTPS login-to-audit workflow.
- Least-privilege runtime database role and backup/restore acceptance.
- Broader concurrent lifecycle changes, transaction fault injection, and
  in-flight operation behavior during revocation.
- General multi-property crawling: the crawler still has a Guava Trees-only
  host allowlist. Property enrollment alone does not expand that allowlist.

Older status documents describe historical blockers. This dated result
supersedes their lack of fresh PostgreSQL execution evidence only for the
contracts listed above.
