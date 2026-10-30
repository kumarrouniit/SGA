from contextlib import AbstractAsyncContextManager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import TracebackType
from typing import Self

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateTable

from sga.api import create_app
from sga.config import Settings, get_migration_database_url
from sga.database import Database, DatabaseConfigurationError, DatabaseOperationError
from sga.database.models import (
    Account,
    AccountPropertyAssignment,
    AccountRole,
    Base,
    BootstrapState,
    LoginRateLimit,
    PasswordCredential,
    Property,
    PropertyHost,
    Role,
    SecurityAuditEvent,
    Session,
    validate_audit_metadata,
)

LOCAL_DATABASE_URL = "postgresql+psycopg://sga_app:placeholder@localhost/sga_local"


def test_database_configuration_is_optional_but_never_falls_back() -> None:
    database = Database(Settings(_env_file=None))

    assert not database.configured
    with pytest.raises(
        DatabaseConfigurationError, match="PostgreSQL is not configured"
    ):
        database.require_configured()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:password@localhost/sga",
        "postgresql+psycopg:///sga",
        "postgresql+psycopg://user:password@example.com/sga",
        "postgresql+psycopg://user:password@localhost/sga?hostaddr=203.0.113.8",
        "postgresql+psycopg://user:password@localhost/sga?options=-c%20statement_timeout%3D0",
        "not a url",
    ],
)
def test_database_configuration_rejects_malformed_or_nonlocal_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=url)


def test_database_configuration_errors_do_not_reveal_passwords() -> None:
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://sga_app:synthetic-secret@example.com/sga",
        )

    assert "synthetic-secret" not in str(exc.value)


def test_migration_database_url_is_preferred_over_runtime_url() -> None:
    settings = Settings(
        _env_file=None,
        database_url=LOCAL_DATABASE_URL,
        migration_database_url=(
            "postgresql+psycopg://sga_owner:placeholder@127.0.0.1/sga_local"
        ),
    )

    selected = get_migration_database_url(settings)
    assert selected is not None
    assert selected.get_secret_value().startswith("postgresql+psycopg://sga_owner:")


def test_migration_database_url_falls_back_to_legacy_runtime_url() -> None:
    settings = Settings(_env_file=None, database_url=LOCAL_DATABASE_URL)

    assert get_migration_database_url(settings) is settings.database_url
    assert get_migration_database_url(Settings(_env_file=None)) is None


def test_migration_database_url_rejects_nonlocal_hosts_and_hides_password() -> None:
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            migration_database_url=(
                "postgresql+psycopg://sga_owner:synthetic-secret@example.com/sga"
            ),
        )

    assert "synthetic-secret" not in str(exc.value)


def test_database_engine_is_lazy_bounded_and_hides_credentials() -> None:
    database = Database(
        Settings(
            _env_file=None,
            database_url=LOCAL_DATABASE_URL,
            database_pool_size=3,
            database_max_overflow=1,
        )
    )

    assert database.configured
    assert database._engine is not None
    assert database._engine.pool.checkedout() == 0
    assert "placeholder" not in str(database._engine.url)
    assert database._engine.pool.size() == 3

    import asyncio

    asyncio.run(database.dispose())


def test_application_startup_neither_connects_nor_migrates(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        database_url=LOCAL_DATABASE_URL,
        coordination_lock_file=tmp_path / "service.lock",
    )
    app = create_app(settings)

    with TestClient(app):
        database = app.state.database
        assert database.configured
        assert database._engine is not None
        assert database._engine.pool.checkedout() == 0


def test_database_session_factory_is_not_available_when_unconfigured() -> None:
    database = Database(Settings(_env_file=None))

    with pytest.raises(DatabaseConfigurationError):
        database.require_configured()


def test_models_have_expected_keys_foreign_keys_constraints_and_indexes() -> None:
    account = inspect(Account)
    role = inspect(Role)
    credential = inspect(PasswordCredential)
    session = inspect(Session)
    property_model = inspect(Property)
    host = inspect(PropertyHost)
    assignment = inspect(AccountPropertyAssignment)
    bootstrap = inspect(BootstrapState)

    assert [item.name for item in account.primary_key] == ["account_id"]
    assert [item.name for item in role.primary_key] == ["role_name"]
    assert [item.name for item in credential.primary_key] == ["account_id"]
    assert [item.name for item in session.primary_key] == ["session_id"]
    assert [item.name for item in property_model.primary_key] == ["property_id"]
    assert [item.name for item in host.primary_key] == ["property_host_id"]
    assert {item.name for item in assignment.primary_key} == {
        "account_id",
        "property_id",
    }
    assert [item.name for item in bootstrap.primary_key] == ["singleton_id"]
    assert [item.name for item in inspect(LoginRateLimit).primary_key] == ["bucket_key"]

    assert any(
        constraint.name == "uq_accounts_login_name"
        for constraint in Account.__table__.constraints
    )
    assert any(
        fk.target_fullname == "accounts.account_id"
        for fk in AccountPropertyAssignment.__table__.foreign_keys
    )
    assert {index.name for index in Session.__table__.indexes} >= {
        "ix_sessions_account_expiry",
        "ix_sessions_expiry",
    }
    assert any(
        constraint.name == "ck_bootstrap_state_single_row_only"
        for constraint in BootstrapState.__table__.constraints
    )


def test_model_metadata_compiles_for_postgresql_without_connecting() -> None:
    for table in Base.metadata.sorted_tables:
        statement = str(CreateTable(table).compile(dialect=postgresql.dialect()))
        assert f"CREATE TABLE {table.name}" in statement


def test_account_login_and_property_hostname_normalize_exact_values() -> None:
    account = Account(login_name="  OPERATOR.Name  ", display_name="Operator")
    host = PropertyHost(hostname="WWW.Example.COM.")

    assert account.login_name == "operator.name"
    assert host.hostname == "www.example.com"
    with pytest.raises(ValueError, match="exact DNS hostname"):
        PropertyHost(hostname="*.example.com")


def test_audit_metadata_rejects_secrets_and_is_size_bounded() -> None:
    assert validate_audit_metadata({"route": "/api/v1/auth/login"}) == {
        "route": "/api/v1/auth/login"
    }

    for unsafe in (
        {"session_token": "not-a-real-token"},
        {"nested": {"api_key": "not-a-real-key"}},
        {"detail": "x" * 501},
        {"values": [None] * 51},
        {"detail": float("inf")},
        {"detail": "x" * 4097},
    ):
        with pytest.raises(ValueError):
            SecurityAuditEvent(
                event_type="login",
                outcome="failure",
                metadata_json=unsafe,
            )


class _FakeBegin(AbstractAsyncContextManager[None]):
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def __aenter__(self) -> None:
        self.events.append("begin")

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        self.events.append("rollback" if exc_type else "commit")
        return False


class _FakeSession(AbstractAsyncContextManager[Self]):
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def __aenter__(self) -> Self:
        self.events.append("session_open")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        self.events.append("session_close")
        return False

    def begin(self) -> _FakeBegin:
        return _FakeBegin(self.events)


@pytest.mark.asyncio
async def test_transaction_rolls_back_and_surfaces_safe_database_error() -> None:
    database = Database(Settings(_env_file=None))
    events: list[str] = []
    database._sessions = lambda: _FakeSession(events)  # type: ignore[assignment]

    with pytest.raises(
        DatabaseOperationError, match="PostgreSQL transaction failed"
    ) as exc:
        async with database.transaction():
            raise OperationalError(
                "statement failed",
                {},
                RuntimeError("synthetic connection detail"),
            )

    assert events == ["session_open", "begin", "rollback", "session_close"]
    assert "synthetic connection detail" not in str(exc.value)


def test_password_credential_schema_stores_argon2id_metadata() -> None:
    columns = PasswordCredential.__table__.columns

    assert "password_hash" in columns
    assert "algorithm" in columns
    assert "parameters" in columns
    assert any(
        constraint.name == "ck_password_credentials_argon2id_only"
        for constraint in PasswordCredential.__table__.constraints
    )


def test_session_schema_stores_only_unique_digest_not_raw_token() -> None:
    columns = Session.__table__.columns

    assert "token_digest" in columns
    assert "token" not in columns
    assert columns.token_digest.unique is True
    assert any(
        constraint.name == "ck_sessions_token_digest_sha256_hex"
        for constraint in Session.__table__.constraints
    )


def test_account_role_and_property_assignment_tables_are_normalized() -> None:
    assert {column.name for column in AccountRole.__table__.primary_key} == {
        "account_id",
        "role_name",
    }
    assert {
        column.name for column in AccountPropertyAssignment.__table__.primary_key
    } == {
        "account_id",
        "property_id",
    }
    assert any(
        constraint.name == "ck_account_property_assignments_revocation_state_consistent"
        for constraint in AccountPropertyAssignment.__table__.constraints
    )


def test_initial_migration_refuses_destructive_downgrade() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "0001_initial_identity_schema.py"
    )
    spec = spec_from_file_location("initial_identity_schema", migration_path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)

    with pytest.raises(RuntimeError, match="not safely reversible"):
        migration.downgrade()
