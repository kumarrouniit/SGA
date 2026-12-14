from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import sga.api as api_module
from sga.api import create_app
from sga.auth import property_access
from sga.auth.schemas import LoginRequest
from sga.auth.security import (
    PasswordHashCapacityError,
    check_password,
    digest_token,
    hash_password,
    validate_password,
)
from sga.auth.service import (
    AuthenticatedAccount,
    AuthenticationRejected,
    AuthService,
    LoginResult,
    PropertyProvisioningConflict,
    PropertyRevocationTargetAmbiguous,
    PropertyRevocationTargetNotFound,
    normalize_property_hostname,
)
from sga.config import Settings
from sga.database import DatabaseConfigurationError, DatabaseOperationError
from sga.database.models import (
    Account,
    AccountPropertyAssignment,
    Property,
    PropertyHost,
    SecurityAuditEvent,
    Session,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        auth_cookie_secure=False,
        auth_allow_insecure_dev=True,
        auth_allowed_hosts=["testserver"],
        auth_allowed_origins=["http://testserver"],
    )


def _account():
    return SimpleNamespace(
        account_id=uuid4(),
        login_name="operator",
        display_name="SEO Operator",
        is_enabled=True,
        password_reset_required=False,
        created_at=datetime.now(UTC),
    )


def _principal(role: str = "administrator", csrf_token: str = "csrf-value"):
    account = _account()
    principal = AuthenticatedAccount(
        account=account,
        roles=(role,),
        session_id=uuid4(),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        csrf_digest=digest_token(csrf_token),
    )
    return principal


def _property_test_app(rows: list[tuple[str, object]]):
    app = create_app(_settings())
    principal = _principal("operator")

    class FakeAuthService:
        async def authenticate(self, _token):
            return principal

        async def record_authorization_denial(self, _route):
            return None

    class FakeSession:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: rows)

    class FakeDatabase:
        @asynccontextmanager
        async def transaction(self):
            yield FakeSession()

    app.state.auth_service = FakeAuthService()
    app.state.database = FakeDatabase()
    return app


def test_password_hashing_uses_argon2id_and_verifies_without_logging_secrets() -> None:
    slots = BoundedSemaphore(1)
    encoded, parameters = hash_password(
        "correct-horse-12",
        12,
        slots,
    )

    assert encoded.startswith("$argon2id$")
    assert parameters["algorithm"] == "argon2id"
    assert check_password(encoded, "correct-horse-12", slots).valid
    assert not check_password(encoded, "wrong-password", slots).valid


def test_dedicated_security_tests_keep_real_auth_and_property_dependencies() -> None:
    app = create_app(_settings())

    assert app.dependency_overrides == {}
    assert api_module.require_property_assignment is (
        property_access.require_property_assignment
    )


@pytest.mark.parametrize(
    ("hostname", "expected"),
    [
        (" Example.COM. ", "example.com"),
        ("www.example.co.uk", "www.example.co.uk"),
    ],
)
def test_property_hostname_normalization(hostname: str, expected: str) -> None:
    assert normalize_property_hostname(hostname) == expected


@pytest.mark.parametrize(
    "hostname",
    [
        "https://example.com",
        "user@example.com",
        "example.com/path",
        "example.com:443",
        "example..com",
        "*.example.com",
        "127.0.0.1",
        "localhost",
        "host.local",
        "exämple.com",
        "-bad.example.com",
        "a" * 64 + ".example.com",
    ],
)
def test_property_hostname_validation_rejects_non_exact_or_local_hosts(
    hostname: str,
) -> None:
    with pytest.raises(ValueError):
        normalize_property_hostname(hostname)


def _provisioning_fixture(
    *,
    roles: list[str] | None = None,
    host_exists: bool = False,
    revoked: bool = False,
    fail_transaction: bool = False,
):
    account_id = uuid4()
    session_id = uuid4()
    account = Account(
        account_id=account_id,
        login_name="operator",
        display_name="SEO Operator",
        is_enabled=True,
        password_reset_required=False,
        auth_version=1,
    )
    auth_session = Session(
        session_id=session_id,
        account_id=account_id,
        revoked_at=datetime.now(UTC) if revoked else None,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        auth_version_snapshot=1,
    )
    principal = AuthenticatedAccount(
        account=account,
        roles=("administrator",),
        session_id=session_id,
        expires_at=auth_session.expires_at,
        csrf_digest=digest_token("csrf-value"),
    )

    class FakeResult:
        def all(self):
            return roles if roles is not None else ["administrator"]

    class FakeSession:
        def __init__(self):
            self.added = []
            self.statements = []

        async def execute(self, statement):
            self.statements.append(str(statement))

        async def scalar(self, statement):
            query = str(statement)
            if "FROM accounts" in query:
                return account
            if "FROM sessions" in query:
                return auth_session
            if "FROM property_hosts" in query:
                return uuid4() if host_exists else None
            raise AssertionError(f"unexpected scalar query: {query}")

        async def scalars(self, _statement):
            return FakeResult()

        async def flush(self):
            pass

        def add(self, value):
            self.added.append(value)

    class FakeDatabase:
        def __init__(self):
            self.session = FakeSession()
            self.transaction_events = []

        @asynccontextmanager
        async def transaction(self):
            self.transaction_events.append("begin")
            if fail_transaction:
                raise DatabaseOperationError("synthetic transaction failure")
            try:
                yield self.session
            except BaseException:
                self.transaction_events.append("rollback")
                self.session.added.clear()
                raise
            else:
                self.transaction_events.append("commit")

    database = FakeDatabase()
    service = AuthService(database, _settings(), BoundedSemaphore(1))
    return service, database, principal, account_id


def _property_revocation_fixture(
    *,
    roles: list[str] | None = None,
    targets: list[tuple[str, Property]] | None = None,
    assignments: list[AccountPropertyAssignment] | None = None,
    revoked_session: bool = False,
    fail_transaction: bool = False,
):
    account_id = uuid4()
    session_id = uuid4()
    account = Account(
        account_id=account_id,
        login_name="operator",
        display_name="SEO Operator",
        is_enabled=True,
        password_reset_required=False,
        auth_version=1,
    )
    auth_session = Session(
        session_id=session_id,
        account_id=account_id,
        revoked_at=datetime.now(UTC) if revoked_session else None,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        auth_version_snapshot=1,
    )
    principal = AuthenticatedAccount(
        account=account,
        roles=("administrator",),
        session_id=session_id,
        expires_at=auth_session.expires_at,
        csrf_digest=digest_token("csrf-value"),
    )
    target_property = Property(
        property_id=uuid4(),
        display_name="Example Property",
        state="active",
        registered_by_account_id=account_id,
        approved_by_account_id=account_id,
        approved_at=datetime.now(UTC),
    )
    if targets is None:
        targets = [("www.example.com", target_property)]
    if assignments is None:
        assignments = [
            AccountPropertyAssignment(
                account_id=account_id,
                property_id=target_property.property_id,
                state="active",
                granted_by_account_id=account_id,
            )
        ]

    class FakeRows:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class FakeScalars:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class FakeSession:
        def __init__(self):
            self.added = []
            self.statements = []

        async def execute(self, statement):
            query = str(statement)
            self.statements.append(query)
            if "FROM property_hosts" in query:
                return FakeRows(targets)
            return FakeRows([])

        async def scalar(self, statement):
            query = str(statement)
            self.statements.append(query)
            if "FROM accounts" in query:
                return account
            if "FROM sessions" in query:
                return auth_session
            raise AssertionError(f"unexpected scalar query: {query}")

        async def scalars(self, statement):
            query = str(statement)
            self.statements.append(query)
            if "FROM account_roles" in query:
                return FakeScalars(roles or ["administrator"])
            if "FROM account_property_assignments" in query:
                target_id = targets[0][1].property_id if len(targets) == 1 else None
                return FakeScalars(
                    [
                        assignment
                        for assignment in assignments
                        if assignment.property_id == target_id
                        and assignment.state == "active"
                    ]
                )
            raise AssertionError(f"unexpected scalars query: {query}")

        async def flush(self):
            pass

        def add(self, value):
            self.added.append(value)

    class FakeDatabase:
        def __init__(self):
            self.session = FakeSession()
            self.transaction_events = []

        @asynccontextmanager
        async def transaction(self):
            self.transaction_events.append("begin")
            if fail_transaction:
                raise DatabaseOperationError("synthetic transaction failure")
            try:
                yield self.session
            except BaseException:
                self.transaction_events.append("rollback")
                raise
            else:
                self.transaction_events.append("commit")

    database = FakeDatabase()
    service = AuthService(database, _settings(), BoundedSemaphore(1))
    return (
        service,
        database,
        principal,
        account_id,
        target_property,
        assignments,
    )


def test_property_provisioning_is_atomic_audited_and_self_assigned() -> None:
    service, database, principal, account_id = _provisioning_fixture()

    property_id = asyncio.run(
        service.provision_property(
            principal,
            " Example Property ",
            "WWW.Example.COM.",
        )
    )
    added = database.session.added
    property_record = next(item for item in added if isinstance(item, Property))
    host_record = next(item for item in added if isinstance(item, PropertyHost))
    assignment = next(
        item for item in added if isinstance(item, AccountPropertyAssignment)
    )
    audit = next(item for item in added if isinstance(item, SecurityAuditEvent))

    assert database.transaction_events == ["begin", "commit"]
    assert property_record.property_id == property_id
    assert property_record.display_name == "Example Property"
    assert property_record.state == "active"
    assert property_record.registered_by_account_id == account_id
    assert property_record.approved_by_account_id == account_id
    assert property_record.approved_at is not None
    assert host_record.property_id == property_id
    assert host_record.hostname == "www.example.com"
    assert assignment.account_id == account_id
    assert assignment.property_id == property_id
    assert assignment.state == "active"
    assert assignment.granted_by_account_id == account_id
    assert audit.event_type == "property_provisioned"
    assert audit.outcome == "succeeded"
    assert audit.actor_account_id == account_id
    assert audit.target_account_id == account_id
    assert audit.property_id == property_id
    assert audit.metadata_json == {
        "hostname": "www.example.com",
        "assignment_scope": "administrator_self",
    }


def test_property_provisioning_adds_aliases_atomically_and_records_them():
    service, database, principal, _ = _provisioning_fixture()
    property_id = asyncio.run(
        service.provision_property(
            principal,
            "New site",
            "example.com",
            include_www_alias=True,
        )
    )
    hosts = [row for row in database.session.added if isinstance(row, PropertyHost)]
    assert {row.hostname for row in hosts} == {"example.com", "www.example.com"}
    assert all(row.property_id == property_id for row in hosts)
    audit = next(
        row for row in database.session.added if isinstance(row, SecurityAuditEvent)
    )
    assert audit.metadata_json["hosts"] == ["example.com", "www.example.com"]
    service, database, principal, _ = _provisioning_fixture(host_exists=True)
    with pytest.raises(PropertyProvisioningConflict):
        asyncio.run(
            service.provision_property(
                principal, "Conflict", "example.com", include_www_alias=True
            )
        )
    assert not any(
        isinstance(row, (PropertyHost, Property, AccountPropertyAssignment))
        for row in database.session.added
    )


def test_property_provisioning_audits_duplicate_host_without_partial_writes() -> None:
    service, database, principal, _account_id = _provisioning_fixture(host_exists=True)

    with pytest.raises(PropertyProvisioningConflict, match="already registered"):
        asyncio.run(
            service.provision_property(
                principal,
                "Example Property",
                "www.example.com",
            )
        )

    assert database.transaction_events == ["begin", "commit"]
    assert len(database.session.added) == 1
    denial_audit = database.session.added[0]
    assert isinstance(denial_audit, SecurityAuditEvent)
    assert denial_audit.event_type == "property_provisioning_denied"
    assert denial_audit.outcome == "denied"
    assert denial_audit.metadata_json == {
        "hostname": "www.example.com",
        "reason": "hostname_already_registered",
    }


def test_property_provisioning_fails_closed_on_database_error() -> None:
    service, database, principal, _account_id = _provisioning_fixture(
        fail_transaction=True
    )

    with pytest.raises(DatabaseOperationError, match="synthetic transaction failure"):
        asyncio.run(
            service.provision_property(
                principal,
                "Example Property",
                "www.example.com",
            )
        )

    assert database.transaction_events == ["begin"]
    assert database.session.added == []


def test_property_provisioning_revalidates_current_admin_role() -> None:
    service, database, principal, _account_id = _provisioning_fixture(
        roles=["operator"]
    )

    with pytest.raises(AuthenticationRejected):
        asyncio.run(
            service.provision_property(
                principal,
                "Example Property",
                "www.example.com",
            )
        )

    assert database.transaction_events == ["begin", "rollback"]
    assert database.session.added == []


def test_property_provisioning_rejects_revoked_admin_session() -> None:
    service, database, principal, _account_id = _provisioning_fixture(revoked=True)

    with pytest.raises(AuthenticationRejected):
        asyncio.run(
            service.provision_property(
                principal,
                "Example Property",
                "www.example.com",
            )
        )

    assert database.transaction_events == ["begin", "rollback"]
    assert database.session.added == []


def test_property_revocation_disables_target_and_revokes_only_its_assignments() -> None:
    (
        service,
        database,
        principal,
        account_id,
        target_property,
        assignments,
    ) = _property_revocation_fixture()
    unrelated = AccountPropertyAssignment(
        account_id=uuid4(),
        property_id=uuid4(),
        state="active",
        granted_by_account_id=account_id,
    )
    assignments.append(unrelated)

    outcome = asyncio.run(service.revoke_property(principal, "WWW.Example.COM."))

    assert outcome == "succeeded"
    assert database.transaction_events == ["begin", "commit"]
    assert target_property.state == "disabled"
    revoked_assignment = assignments[0]
    assert revoked_assignment.state == "revoked"
    assert revoked_assignment.revoked_by_account_id == account_id
    assert revoked_assignment.revoked_at is not None
    assert unrelated.state == "active"
    audit = database.session.added[0]
    assert audit.event_type == "property_revoked"
    assert audit.outcome == "succeeded"
    assert audit.actor_account_id == account_id
    assert audit.target_account_id == account_id
    assert audit.property_id == target_property.property_id
    assert audit.metadata_json == {
        "hostname": "www.example.com",
        "previous_state": "active",
        "assignments_revoked": 1,
    }


@pytest.mark.parametrize(
    ("targets", "error", "reason"),
    [
        ([], PropertyRevocationTargetNotFound, "hostname_not_registered"),
        (
            [
                ("www.example.com", Property(property_id=uuid4())),
                ("www.example.com", Property(property_id=uuid4())),
            ],
            PropertyRevocationTargetAmbiguous,
            "ambiguous_host",
        ),
    ],
)
def test_property_revocation_rejects_missing_or_ambiguous_targets(
    targets: list[tuple[str, Property]],
    error: type[Exception],
    reason: str,
) -> None:
    (
        service,
        database,
        principal,
        _account_id,
        target_property,
        assignments,
    ) = _property_revocation_fixture(targets=targets)

    with pytest.raises(error):
        asyncio.run(service.revoke_property(principal, "www.example.com"))

    assert database.transaction_events == ["begin", "commit"]
    assert target_property.state == "active"
    assert assignments[0].state == "active"
    denial_audit = database.session.added[0]
    assert denial_audit.event_type == "property_revocation_denied"
    assert denial_audit.outcome == "denied"
    assert denial_audit.metadata_json == {
        "hostname": "www.example.com",
        "reason": reason,
    }


def test_property_revocation_requires_current_administrator() -> None:
    service, database, principal, _, target_property, assignments = (
        _property_revocation_fixture(roles=["operator"])
    )

    with pytest.raises(AuthenticationRejected):
        asyncio.run(service.revoke_property(principal, "www.example.com"))

    assert database.transaction_events == ["begin", "rollback"]
    assert target_property.state == "active"
    assert assignments[0].state == "active"
    assert database.session.added == []


def test_property_revocation_rejects_revoked_administrator_session() -> None:
    service, database, principal, _, target_property, assignments = (
        _property_revocation_fixture(revoked_session=True)
    )

    with pytest.raises(AuthenticationRejected):
        asyncio.run(service.revoke_property(principal, "www.example.com"))

    assert database.transaction_events == ["begin", "rollback"]
    assert target_property.state == "active"
    assert assignments[0].state == "active"
    assert database.session.added == []


def test_property_revocation_is_idempotent_and_audits_repeat_attempt() -> None:
    (
        service,
        database,
        principal,
        account_id,
        target_property,
        assignments,
    ) = _property_revocation_fixture()
    target_property.state = "disabled"
    assignments[0].state = "revoked"
    assignments[0].revoked_by_account_id = account_id
    assignments[0].revoked_at = datetime.now(UTC)

    outcome = asyncio.run(service.revoke_property(principal, "www.example.com"))

    assert outcome == "already_revoked"
    assert database.transaction_events == ["begin", "commit"]
    assert target_property.state == "disabled"
    assert assignments[0].state == "revoked"
    audit = database.session.added[0]
    assert audit.event_type == "property_revoked"
    assert audit.outcome == "already_revoked"
    assert audit.metadata_json["assignments_revoked"] == 0


def test_property_revocation_fails_closed_on_database_failure() -> None:
    service, database, principal, _, target_property, assignments = (
        _property_revocation_fixture(fail_transaction=True)
    )

    with pytest.raises(DatabaseOperationError, match="synthetic transaction failure"):
        asyncio.run(service.revoke_property(principal, "www.example.com"))

    assert database.transaction_events == ["begin"]
    assert target_property.state == "active"
    assert assignments[0].state == "active"
    assert database.session.added == []


def test_password_length_policy_and_capacity_are_explicit() -> None:
    with pytest.raises(ValueError, match="12 to 128"):
        validate_password("too-short", 12)
    with pytest.raises(ValueError, match="12 to 128"):
        validate_password("x" * 129, 12)

    slots = BoundedSemaphore(1)
    assert slots.acquire(blocking=False)
    try:
        with pytest.raises(PasswordHashCapacityError):
            hash_password("correct-horse-12", 12, slots)
    finally:
        slots.release()


def test_login_schema_normalizes_identity_and_hides_password_from_repr() -> None:
    payload = LoginRequest(login_name="  Operator  ", password="password-secret")

    assert payload.login_name == "operator"
    assert "password-secret" not in repr(payload)

    with pytest.raises(ValidationError):
        LoginRequest(login_name="operator", password="x" * 129)


def test_auth_cookie_and_origin_settings_fail_closed() -> None:
    with pytest.raises(ValidationError, match="insecure auth cookies"):
        Settings(_env_file=None, auth_cookie_secure=False)
    with pytest.raises(ValidationError, match="HTTP auth origins"):
        Settings(_env_file=None, auth_allowed_origins=["http://localhost:8000"])

    settings = _settings()
    assert not settings.auth_cookie_secure
    assert settings.auth_allow_insecure_dev


def test_browser_auth_routes_reject_unapproved_host_origin_and_forwarded_identity() -> (
    None
):
    app = create_app(_settings())
    client = TestClient(app)

    bad_host = client.get(
        "/api/v1/auth/session",
        headers={"host": "attacker.invalid"},
    )
    bad_origin = client.post(
        "/api/v1/auth/login",
        headers={"origin": "http://attacker.invalid"},
        json={"login_name": "operator", "password": "correct-horse-12"},
    )
    forwarded = client.get(
        "/api/v1/admin/accounts",
        headers={"x-forwarded-host": "testserver"},
    )
    oversized = client.post(
        "/api/v1/auth/login",
        headers={"origin": "http://testserver"},
        content=b'{"login_name":"operator","password":"' + b"x" * 70_000 + b'"}',
    )

    assert bad_host.status_code == 400
    assert bad_origin.status_code == 403
    assert forwarded.status_code == 400
    assert oversized.status_code == 413
    assert oversized.json()["detail"] == (
        "Authentication request body exceeds the 64 KB limit"
    )


def test_secure_auth_mode_rejects_plain_http_even_with_an_allowed_host() -> None:
    response = TestClient(create_app(Settings(_env_file=None))).get(
        "/api/v1/auth/session",
        headers={"host": "127.0.0.1:8000"},
    )

    assert response.status_code == 403, response.text


def test_admin_routes_require_an_authenticated_administrator_and_csrf() -> None:
    app = create_app(_settings())

    class FakeAuthService:
        def __init__(self):
            self.principal = None
            self.denials: list[str] = []

        async def authenticate(self, token):
            if self.principal is None or token != "session-value":
                raise AuthenticationRejected
            return self.principal

        async def record_authorization_denial(self, route):
            self.denials.append(route)

    service = FakeAuthService()
    app.state.auth_service = service
    client = TestClient(app)
    origin = {"origin": "http://testserver"}

    unauthenticated = client.get("/api/v1/admin/accounts", headers=origin)
    assert unauthenticated.status_code == 401
    assert service.denials == ["/api/v1/admin/accounts"]

    service.principal = _principal("operator")
    client.cookies.set("sga_session_dev", "session-value")
    non_admin = client.get("/api/v1/admin/accounts", headers=origin)
    assert non_admin.status_code == 403
    assert service.denials[-1] == "/api/v1/admin/accounts"

    service.principal = _principal()
    missing_csrf = client.post(
        "/api/v1/admin/accounts",
        headers=origin,
        json={
            "login_name": "new-operator",
            "display_name": "New Operator",
            "role": "operator",
            "initial_password": "correct-horse-12",
        },
    )
    assert missing_csrf.status_code == 403

    valid_csrf = "csrf-value"
    client.cookies.set("sga_csrf_dev", valid_csrf)
    invalid_header = client.post(
        "/api/v1/admin/accounts",
        headers={**origin, "x-csrf-token": "different"},
        json={
            "login_name": "new-operator",
            "display_name": "New Operator",
            "role": "operator",
            "initial_password": "correct-horse-12",
        },
    )
    assert invalid_header.status_code == 403


def test_login_sets_opaque_http_only_session_and_separate_csrf_cookie() -> None:
    app = create_app(_settings())
    principal = _principal()

    class FakeAuthService:
        async def login(self, login_name, password):
            return LoginResult(
                principal=principal,
                session_token="opaque-session-token",
                csrf_token="csrf-value",
            )

    app.state.auth_service = FakeAuthService()
    response = TestClient(app).post(
        "/api/v1/auth/login",
        headers={"origin": "http://testserver"},
        json={"login_name": "operator", "password": "correct-horse-12"},
    )

    assert response.status_code == 200
    assert response.json()["account"]["login_name"] == "operator"
    assert "password" not in response.json()
    assert response.headers["cache-control"] == "no-store"
    cookie_headers = response.headers.get_list("set-cookie")
    session_cookie = next(
        value for value in cookie_headers if "sga_session_dev=" in value
    )
    csrf_cookie = next(value for value in cookie_headers if "sga_csrf_dev=" in value)
    assert "HttpOnly" in session_cookie
    assert "HttpOnly" not in csrf_cookie
    assert "SameSite=strict" in session_cookie


def test_https_login_sets_secure_host_cookies_and_never_returns_bearer_values() -> None:
    settings = Settings(
        _env_file=None,
        auth_allowed_hosts=["testserver:8443"],
        auth_allowed_origins=["https://testserver:8443"],
    )
    app = create_app(settings)
    principal = _principal()
    session_token = "synthetic-session-bearer-must-not-leak"
    csrf_token = "synthetic-csrf-token"

    class FakeAuthService:
        async def login(self, _login_name, _password):
            return LoginResult(principal, session_token, csrf_token)

    app.state.auth_service = FakeAuthService()
    response = TestClient(app, base_url="https://testserver:8443").post(
        "/api/v1/auth/login",
        headers={"origin": "https://testserver:8443"},
        json={
            "login_name": "operator",
            "password": "synthetic-password-must-not-leak",
        },
    )

    assert response.status_code == 200
    assert session_token not in response.text
    assert csrf_token not in response.text
    assert "synthetic-password-must-not-leak" not in response.text
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(
        cookie for cookie in cookies if "__Host-sga_session=" in cookie
    )
    csrf_cookie = next(cookie for cookie in cookies if "__Host-sga_csrf=" in cookie)
    for cookie in (session_cookie, csrf_cookie):
        assert "Secure" in cookie
        assert "SameSite=strict" in cookie
        assert "Path=/" in cookie
        assert "Domain=" not in cookie
    assert "HttpOnly" in session_cookie
    assert "HttpOnly" not in csrf_cookie


def test_authentication_database_failures_return_generic_responses() -> None:
    app = create_app(_settings())
    secret_detail = "database-password-and-session-token-must-not-leak"

    class FakeAuthService:
        async def login(self, _login_name, _password):
            raise DatabaseOperationError(secret_detail)

        async def authenticate(self, _session_token):
            raise DatabaseOperationError(secret_detail)

    app.state.auth_service = FakeAuthService()
    client = TestClient(app)
    origin = {"origin": "http://testserver"}

    login_response = client.post(
        "/api/v1/auth/login",
        headers=origin,
        json={
            "login_name": "operator",
            "password": "synthetic-login-password",
        },
    )
    client.cookies.set("sga_session_dev", "synthetic-session-token")
    session_response = client.get(
        "/api/v1/admin/accounts",
        headers=origin,
    )

    assert login_response.status_code == 503
    assert session_response.status_code == 503
    for response in (login_response, session_response):
        assert response.json()["detail"] == (
            "Authentication service is temporarily unavailable"
        )
        assert secret_detail not in response.text
        assert "synthetic-login-password" not in response.text
        assert "synthetic-session-token" not in response.text


def test_legacy_health_and_status_contracts_remain_available() -> None:
    app = create_app(_settings())
    principal = _principal()

    class FakeAuthService:
        async def authenticate(self, token):
            if token != "session-value":
                raise AuthenticationRejected
            return principal

        async def record_authorization_denial(self, _route):
            return None

    app.state.auth_service = FakeAuthService()
    client = TestClient(app)

    assert client.get("/health").json() == {"status": "ok"}
    anonymous_status = client.get("/api/v1/system/status")
    client.cookies.set("sga_session_dev", "session-value")
    status_response = client.get("/api/v1/system/status")
    assert anonymous_status.status_code == 401
    assert status_response.status_code == 200
    assert status_response.json()["claude"]["status"] == "unconfigured"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/system/status"),
        ("POST", "/api/v1/seo/analyze"),
        ("POST", "/api/v1/crawl"),
        ("POST", "/api/v1/seo/technical-audit"),
        ("POST", "/api/v1/seo/performance-evidence-audit"),
        ("POST", "/api/v1/seo/structured-data-audit"),
        ("POST", "/api/v1/seo/onpage-audit"),
        ("POST", "/api/v1/seo/advanced-content-audit"),
        ("POST", "/api/v1/seo/competitor-audit"),
        ("POST", "/api/v1/seo/link-audit"),
        ("POST", "/api/v1/seo/backlink-audit"),
        ("POST", "/api/v1/seo/keyword-audit"),
        ("POST", "/api/v1/seo/keyword-research/v2.3"),
    ],
)
def test_operational_api_routes_reject_missing_sessions(
    method: str,
    path: str,
) -> None:
    app = create_app(_settings())

    class FakeAuthService:
        def __init__(self):
            self.authenticate_calls = 0
            self.denials: list[str] = []

        async def authenticate(self, _token):
            self.authenticate_calls += 1
            raise AuthenticationRejected

        async def record_authorization_denial(self, route):
            self.denials.append(route)

    service = FakeAuthService()
    app.state.auth_service = service
    response = TestClient(app).request(
        method,
        path,
        headers={"origin": "http://testserver"},
        json={} if method == "POST" else None,
    )

    assert response.status_code == 401
    assert service.authenticate_calls == 1
    assert service.denials == [path]


def test_session_authentication_query_rejects_expired_revoked_or_disabled_sessions() -> (
    None
):
    class FakeResult:
        def first(self):
            return None

    class FakeSession:
        statement = None

        async def execute(self, statement):
            self.statement = statement
            return FakeResult()

    class FakeDatabase:
        def __init__(self):
            self.session = FakeSession()

        @asynccontextmanager
        async def transaction(self):
            yield self.session

    database = FakeDatabase()
    service = AuthService(database, _settings(), BoundedSemaphore(1))

    async def reject_invalid_session() -> None:
        with pytest.raises(AuthenticationRejected):
            await service.authenticate("synthetic-session")

    asyncio.run(reject_invalid_session())
    query = str(database.session.statement)

    assert "sessions.revoked_at IS NULL" in query
    assert "sessions.expires_at >" in query
    assert "sessions.auth_version_snapshot = accounts.auth_version" in query
    assert "accounts.is_enabled IS true" in query
    assert "accounts.password_reset_required IS false" in query


def test_unassigned_property_is_rejected_before_crawler_execution() -> None:
    app = create_app(_settings().model_copy(update={"crawler_enabled": True}))
    principal = _principal("operator")

    class FakeAuthService:
        async def authenticate(self, _token):
            return principal

        async def record_authorization_denial(self, _route):
            return None

    class FakeSession:
        async def execute(self, _statement):
            return SimpleNamespace(all=list)

    class FakeDatabase:
        @asynccontextmanager
        async def transaction(self):
            yield FakeSession()

    class FakeCrawler:
        calls = 0

        async def crawl(self, _payload):
            self.calls += 1
            raise AssertionError("unauthorized crawl must not execute")

    crawler = FakeCrawler()
    app.state.auth_service = FakeAuthService()
    app.state.database = FakeDatabase()
    app.state.website_crawler = crawler
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/crawl",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={"url": "https://example.com"},
    )

    assert response.status_code == 403, response.text
    assert crawler.calls == 0


def test_unassigned_property_is_rejected_before_claude_execution() -> None:
    app = _property_test_app([])
    analyze = AsyncMock(side_effect=AssertionError("Claude path must not execute"))
    app.state.main_agent.analyze_async = analyze
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/analyze",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "url": "https://example.com/services",
            "http_status": 200,
            "page_title": "Services",
        },
    )

    assert response.status_code == 403
    analyze.assert_not_awaited()


def test_disabled_property_is_rejected_by_real_property_guard() -> None:
    app = _property_test_app([])
    statements: list[str] = []
    analyze = AsyncMock(side_effect=AssertionError("disabled property must be denied"))
    app.state.main_agent.analyze_async = analyze
    disabled_property = Property(
        property_id=uuid4(),
        display_name="Disabled Property",
        state="disabled",
    )
    assignment = AccountPropertyAssignment(
        account_id=uuid4(),
        property_id=disabled_property.property_id,
        state="active",
    )

    class FakeSession:
        async def execute(self, statement):
            statements.append(str(statement))
            rows = (
                [("www.example.com", disabled_property.property_id)]
                if disabled_property.state == "active" and assignment.state == "active"
                else []
            )
            return SimpleNamespace(all=lambda: rows)

    class FakeDatabase:
        @asynccontextmanager
        async def transaction(self):
            yield FakeSession()

    app.state.database = FakeDatabase()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/analyze",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={"url": "https://www.example.com/", "http_status": 200},
    )

    assert response.status_code == 403
    assert "properties.state =" in statements[0]
    analyze.assert_not_awaited()


def test_unauthenticated_analysis_is_rejected_before_claude_execution() -> None:
    app = create_app(_settings())
    analyze = AsyncMock(side_effect=AssertionError("Claude path must not execute"))
    app.state.main_agent.analyze_async = analyze

    class FakeAuthService:
        async def authenticate(self, token):
            assert token is None
            raise AuthenticationRejected

        async def record_authorization_denial(self, _route):
            return None

    app.state.auth_service = FakeAuthService()
    response = TestClient(app).post(
        "/api/v1/seo/analyze",
        headers={"origin": "http://testserver"},
        json={"url": "https://example.com/services", "http_status": 200},
    )

    assert response.status_code == 401
    analyze.assert_not_awaited()


def test_unassigned_property_is_rejected_before_report_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _property_test_app([])
    analyze = Mock(side_effect=AssertionError("performance analysis must not run"))
    app.state.main_agent.analyze_performance_evidence = analyze
    write_reports = Mock(side_effect=AssertionError("reports must not be written"))
    monkeypatch.setattr(api_module, "write_reports", write_reports)
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/performance-evidence-audit",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "requested_url": "https://guavatrees.com/services",
            "write_reports": True,
        },
    )

    assert response.status_code == 403, response.text
    analyze.assert_not_called()
    write_reports.assert_not_called()


def test_unassigned_property_is_rejected_before_keyword_worker_execution() -> None:
    app = _property_test_app([])

    class FakeSupervisor:
        def __init__(self):
            self.calls = 0

        def analyze(self, *_args, **_kwargs):
            self.calls += 1
            raise AssertionError("keyword worker must not execute")

    supervisor = FakeSupervisor()
    app.state.keyword_research_v23_supervisor = supervisor
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/keyword-research/v2.3",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "request": {
                "audit_id": "api-m103",
                "audited_at": "2026-10-26T12:00:00Z",
                "canonical_property_url": "https://guavatrees.com/",
                "authorized_target_pages": [],
            }
        },
    )

    assert response.status_code == 403, response.text
    assert supervisor.calls == 0


def test_property_database_failure_fails_closed_without_leaking_details() -> None:
    app = create_app(_settings())
    principal = _principal()
    secret_detail = "database-password-must-not-leak"

    class FakeAuthService:
        async def authenticate(self, _token):
            return principal

        async def record_authorization_denial(self, _route):
            return None

    class FakeDatabase:
        @asynccontextmanager
        async def transaction(self):
            raise DatabaseOperationError(secret_detail)
            yield  # pragma: no cover

    app.state.auth_service = FakeAuthService()
    app.state.database = FakeDatabase()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/analyze",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={"url": "https://example.com", "http_status": 200},
    )

    assert response.status_code == 503
    assert secret_detail not in response.text


def test_assigned_property_can_use_deterministic_analysis() -> None:
    app = create_app(_settings())
    principal = _principal("operator")
    property_id = uuid4()

    class FakeAuthService:
        async def authenticate(self, _token):
            return principal

        async def record_authorization_denial(self, _route):
            return None

    class FakeSession:
        async def execute(self, _statement):
            return SimpleNamespace(
                all=lambda: [("example.com", property_id, "Example Company")],
            )

    class FakeDatabase:
        @asynccontextmanager
        async def transaction(self):
            yield FakeSession()

    app.state.auth_service = FakeAuthService()
    app.state.database = FakeDatabase()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/seo/analyze",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={"url": "https://example.com/services", "http_status": 404},
    )

    assert response.status_code == 200


def test_logout_requires_session_bound_csrf_and_revokes_server_session() -> None:
    app = create_app(_settings())
    principal = _principal()

    class FakeAuthService:
        def __init__(self):
            self.logout_called = False

        async def authenticate(self, token):
            assert token == "session-value"
            return principal

        async def logout(self, _principal):
            self.logout_called = True

        async def record_authorization_denial(self, _route):
            return None

    service = FakeAuthService()
    app.state.auth_service = service
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    rejected = client.post(
        "/api/v1/auth/logout",
        headers={"origin": "http://testserver", "x-csrf-token": "wrong"},
    )
    assert rejected.status_code == 403
    assert not service.logout_called

    accepted = client.post(
        "/api/v1/auth/logout",
        headers={"origin": "http://testserver", "x-csrf-token": "csrf-value"},
    )
    assert accepted.status_code == 204
    assert service.logout_called


def test_admin_account_creation_never_returns_the_submitted_password() -> None:
    app = create_app(_settings())
    principal = _principal()

    class FakeAuthService:
        async def authenticate(self, token):
            assert token == "session-value"
            return principal

        async def create_account(
            self, _actor, login_name, display_name, role, initial_password
        ):
            assert initial_password == "correct-horse-battery-12"
            return {
                "account_id": uuid4(),
                "login_name": login_name,
                "display_name": display_name,
                "roles": [role],
                "is_enabled": True,
                "password_reset_required": False,
                "created_at": datetime.now(UTC),
            }

    app.state.auth_service = FakeAuthService()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")
    response = client.post(
        "/api/v1/admin/accounts",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "login_name": "new-operator",
            "display_name": "New Operator",
            "role": "operator",
            "initial_password": "correct-horse-battery-12",
        },
    )

    assert response.status_code == 201
    assert response.json()["login_name"] == "new-operator"
    assert "initial_password" not in response.json()
    assert "correct-horse-battery-12" not in response.text


def test_admin_account_creation_revalidates_admin_and_audits_denial() -> None:
    app = create_app(_settings())
    principal = _principal()
    denials: list[str] = []

    class FakeAuthService:
        async def authenticate(self, token):
            assert token == "session-value"
            return principal

        async def create_account(
            self,
            _actor,
            _login_name,
            _display_name,
            _role,
            _initial_password,
        ):
            # Simulate the service rejecting an administrator whose
            # authorization is no longer valid during transactional revalidation.
            raise AuthenticationRejected

        async def record_authorization_denial(self, route):
            denials.append(route)

    app.state.auth_service = FakeAuthService()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/admin/accounts",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "login_name": "new-operator",
            "display_name": "New Operator",
            "role": "operator",
            "initial_password": "correct-horse-battery-12",
        },
    )

    assert response.status_code == 401, response.text
    assert denials == ["/api/v1/admin/accounts"]


@pytest.mark.parametrize(
    "audit_error",
    [DatabaseConfigurationError, DatabaseOperationError],
)
def test_admin_account_creation_fails_closed_when_denial_audit_fails(
    audit_error: type[Exception],
) -> None:
    app = create_app(_settings())
    principal = _principal()
    secret_detail = "synthetic-database-secret-must-not-leak"

    class FakeAuthService:
        async def authenticate(self, token):
            assert token == "session-value"
            return principal

        async def create_account(
            self,
            _actor,
            _login_name,
            _display_name,
            _role,
            _initial_password,
        ):
            raise AuthenticationRejected

        async def record_authorization_denial(self, _route):
            raise audit_error(secret_detail)

    app.state.auth_service = FakeAuthService()
    client = TestClient(app)
    client.cookies.set("sga_session_dev", "session-value")
    client.cookies.set("sga_csrf_dev", "csrf-value")

    response = client.post(
        "/api/v1/admin/accounts",
        headers={
            "origin": "http://testserver",
            "x-csrf-token": "csrf-value",
        },
        json={
            "login_name": "new-operator",
            "display_name": "New Operator",
            "role": "operator",
            "initial_password": "correct-horse-battery-12",
        },
    )

    assert response.status_code == 503, response.text
    assert secret_detail not in response.text
