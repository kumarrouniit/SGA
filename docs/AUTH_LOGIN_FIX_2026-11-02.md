# Login cleanup regression — 2 November 2026

An existing operator received HTTP 503 from login despite an available database
and initialized rate-limit state. Diagnostic preflight raised SQLAlchemy
`StaleDataError`.

`reserve_login_attempt()` updates an existing identity bucket in a session with
autoflush disabled. If the stored `updated_at` is more than 24 hours old, the
cleanup DELETE could remove that same bucket before its pending update was
flushed. The transaction then attempted to update a deleted row and rolled back.

The cleanup now excludes both the global bucket and the current identity key.
Other stale identities remain eligible for cleanup. No throttling limit,
password check, CSRF rule, or property authorization is bypassed.

PostgreSQL regression coverage now ages an identity bucket by two days and
verifies successful login/logout afterward. Targeted authentication/database
suite: **70 passed**. Ruff and diff whitespace checks passed. The disposable
cluster was stopped and removed, and the private service restarted with the fix.

The operator's password was not inspected or changed as part of this fix.
