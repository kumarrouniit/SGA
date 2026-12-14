import asyncio
import os
from threading import BoundedSemaphore
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from sga.config import Settings, get_settings

_DATABASE_URL = os.environ.get("SGA_TEST_DATABASE_URL")
_DISPOSABLE_CONFIRMATION = os.environ.get("SGA_TEST_DATABASE_DISPOSABLE")
pytestmark = pytest.mark.skipif(
    not _DATABASE_URL or _DISPOSABLE_CONFIRMATION != "1",
    reason=(
        "requires an explicitly configured disposable local PostgreSQL database "
        "and SGA_TEST_DATABASE_DISPOSABLE=1"
    ),
)


def test_migration_upgrade_seed_and_safe_downgrade_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if _DATABASE_URL is None:
        pytest.skip("no disposable PostgreSQL URL was configured")

    settings = Settings(_env_file=None, database_url=_DATABASE_URL)
    url = make_url(settings.database_url.get_secret_value())
    hostname = url.host or dict(url.query).get("host", "")
    database_name = url.database or ""
    assert hostname in {"localhost", "127.0.0.1", "::1"} or str(hostname).startswith(
        "/"
    )
    assert database_name.startswith("sga_test_")

    schema = f"sga_test_{uuid4().hex}"
    engine = create_engine(
        url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=30000",
        },
    )
    schema_created = False
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            schema_created = True

        monkeypatch.setenv("SGA_DATABASE_URL", _DATABASE_URL)
        get_settings.cache_clear()
        with engine.connect() as connection:
            connection.execute(text(f'SET search_path TO "{schema}"'))
            connection.commit()

            alembic_config = Config("alembic.ini")
            alembic_config.attributes["connection"] = connection
            command.upgrade(alembic_config, "head")

            table_names = set(inspect(connection).get_table_names(schema=schema))
            expected_tables = {
                "accounts",
                "account_roles",
                "password_credentials",
                "sessions",
                "roles",
                "properties",
                "property_hosts",
                "account_property_assignments",
                "security_audit_events",
                "bootstrap_state",
                "login_rate_limits",
                "alembic_version",
            }
            assert expected_tables.issubset(table_names)
            assert connection.execute(
                text(f'SELECT role_name FROM "{schema}".roles ORDER BY role_name')
            ).scalars().all() == ["administrator", "operator"]
            assert (
                connection.execute(
                    text(f'SELECT singleton_id FROM "{schema}".bootstrap_state')
                ).scalar_one()
                == 1
            )
            assert (
                connection.execute(
                    text(
                        f'SELECT count(*) FROM "{schema}".login_rate_limits '
                        "WHERE bucket_key = "
                        "'f1b0b8208b3b73a68a5a0b4981df03cc06b4477ee51be0339c27c5c8d66d6d54'"
                    )
                ).scalar_one()
                == 1
            )

            # Verify the database-level DNS hostname constraint.
            property_id = uuid4()
            connection.execute(
                text(
                    f'INSERT INTO "{schema}".properties '
                    "(property_id, display_name, state) "
                    "VALUES (:property_id, :display_name, :state)"
                ),
                {
                    "property_id": property_id,
                    "display_name": "Hostname Constraint Test",
                    "state": "pending",
                },
            )
            connection.execute(
                text(
                    f'INSERT INTO "{schema}".property_hosts '
                    "(property_host_id, property_id, hostname) "
                    "VALUES (:host_id, :property_id, :hostname)"
                ),
                {
                    "host_id": uuid4(),
                    "property_id": property_id,
                    "hostname": "playtambola.live",
                },
            )
            assert (
                connection.execute(
                    text(
                        f'SELECT hostname FROM "{schema}".property_hosts '
                        "WHERE property_id = :property_id"
                    ),
                    {"property_id": property_id},
                ).scalar_one()
                == "playtambola.live"
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        f'INSERT INTO "{schema}".property_hosts '
                        "(property_host_id, property_id, hostname) "
                        "VALUES (:host_id, :property_id, :hostname)"
                    ),
                    {
                        "host_id": uuid4(),
                        "property_id": property_id,
                        "hostname": "bad..com",
                    },
                )

            connection.commit()
            from sga.auth.service import (
                AuthConflict,
                AuthenticatedAccount,
                AuthenticationRejected,
                AuthService,
                BootstrapRejected,
            )
            from sga.database import Database

            auth_settings = Settings(_env_file=None, database_url=_DATABASE_URL)
            database = Database(auth_settings)
            assert database._engine is not None

            def select_test_schema(dbapi_connection, _connection_record) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute(f'SET search_path TO "{schema}"')
                cursor.close()

            event.listen(database._engine.sync_engine, "connect", select_test_schema)
            service = AuthService(
                database,
                auth_settings,
                BoundedSemaphore(value=2),
            )

            async def exercise_authentication() -> None:
                try:
                    bootstrap_results = await asyncio.gather(
                        service.bootstrap_admin(
                            "first-admin",
                            "First Administrator",
                            "correct-horse-battery-12",
                        ),
                        service.bootstrap_admin(
                            "first-admin",
                            "First Administrator",
                            "correct-horse-battery-12",
                        ),
                        return_exceptions=True,
                    )
                    admin_ids = [
                        result
                        for result in bootstrap_results
                        if not isinstance(result, Exception)
                    ]
                    rejected_bootstraps = [
                        result
                        for result in bootstrap_results
                        if isinstance(result, BootstrapRejected)
                    ]
                    assert len(admin_ids) == 1
                    assert len(rejected_bootstraps) == 1
                    admin_id = admin_ids[0]
                    with pytest.raises(AuthenticationRejected):
                        await service.login("first-admin", "incorrect-password")
                    async with database.transaction() as db:
                        from sqlalchemy import select

                        from sga.auth.security import digest_token
                        from sga.database.models import LoginRateLimit

                        failed_bucket = await db.scalar(
                            select(LoginRateLimit).where(
                                LoginRateLimit.bucket_key == digest_token("first-admin")
                            )
                        )
                        assert failed_bucket is not None
                        assert failed_bucket.failure_count == 1

                    logged_in = await service.login(
                        "first-admin", "correct-horse-battery-12"
                    )
                    # An idle identity bucket must survive pruning even when
                    # its new timestamp has not been flushed to PostgreSQL yet.
                    from datetime import UTC, datetime, timedelta

                    from sqlalchemy import update

                    stale_time = datetime.now(UTC) - timedelta(days=2)
                    async with database.transaction() as db:
                        await db.execute(
                            update(LoginRateLimit)
                            .where(
                                LoginRateLimit.bucket_key == digest_token("first-admin")
                            )
                            .values(updated_at=stale_time, window_started_at=stale_time)
                        )
                    stale_login = await service.login(
                        "first-admin", "correct-horse-battery-12"
                    )
                    await service.logout(stale_login.principal)
                    principal = await service.authenticate(logged_in.session_token)
                    assert isinstance(principal, AuthenticatedAccount)
                    assert principal.account.account_id == admin_id

                    from sqlalchemy import select

                    from sga.database.models import (
                        AccountPropertyAssignment,
                        Property,
                        PropertyHost,
                        SecurityAuditEvent,
                    )

                    provisioned_property_id = await service.provision_property(
                        principal,
                        "Integration Property",
                        "provision-test.example",
                    )

                    async with database.transaction() as db:
                        property_row = await db.scalar(
                            select(Property).where(
                                Property.property_id == provisioned_property_id
                            )
                        )
                        host_row = await db.scalar(
                            select(PropertyHost).where(
                                PropertyHost.property_id == provisioned_property_id
                            )
                        )
                        assignment_row = await db.scalar(
                            select(AccountPropertyAssignment).where(
                                AccountPropertyAssignment.property_id
                                == provisioned_property_id,
                                AccountPropertyAssignment.account_id == admin_id,
                            )
                        )
                        audit_row = await db.scalar(
                            select(SecurityAuditEvent).where(
                                SecurityAuditEvent.property_id
                                == provisioned_property_id,
                                SecurityAuditEvent.event_type == "property_provisioned",
                            )
                        )

                        assert property_row is not None
                        assert property_row.display_name == "Integration Property"
                        assert property_row.state == "active"
                        assert host_row is not None
                        assert host_row.hostname == "provision-test.example"
                        assert assignment_row is not None
                        assert assignment_row.state == "active"
                        assert audit_row is not None
                        assert audit_row.outcome == "succeeded"
                        assert audit_row.metadata_json["hostname"] == (
                            "provision-test.example"
                        )
                        assert audit_row.metadata_json["assignment_scope"] == (
                            "administrator_self"
                        )

                    operator = await service.create_account(
                        principal,
                        "seo-operator",
                        "SEO Operator",
                        "operator",
                        "correct-horse-operator-12",
                    )
                    assert operator["roles"] == ["operator"]
                    assert len(await service.list_accounts(principal, 10, 0)) == 2
                    operator_id = operator["account_id"]
                    # Exercise the real authorization dependency against committed
                    # PostgreSQL state, without route-test dependency overrides.
                    from types import SimpleNamespace

                    from fastapi import HTTPException
                    from starlette.requests import Request

                    from sga.auth.property_access import require_property_assignment

                    request = Request(
                        {
                            "type": "http",
                            "method": "POST",
                            "scheme": "https",
                            "path": "/api/v1/seo/analyze",
                            "headers": [],
                            "server": ("localhost", 8000),
                            "app": SimpleNamespace(
                                state=SimpleNamespace(
                                    database=database, auth_service=service
                                )
                            ),
                        }
                    )
                    request.state.authenticated_account = principal
                    await require_property_assignment(
                        request, ["https://provision-test.example/page"]
                    )
                    from datetime import date

                    from fastapi import Response

                    from sga.database.models import PropertyHost
                    from sga.search_console_history import (
                        DailySearchImport,
                        audit_search_history,
                        import_history,
                        read_history,
                    )

                    async with database.transaction() as session:
                        history_property = await session.scalar(
                            select(PropertyHost.property_id).where(
                                PropertyHost.hostname == "provision-test.example"
                            )
                        )
                    day = date(2026, 11, 1)
                    payload = DailySearchImport.model_validate(
                        {
                            "rows": [
                                {
                                    "day": day,
                                    "page_url": "https://provision-test.example/page",
                                    "query": "tree care",
                                    "clicks": 2,
                                    "impressions": 10,
                                    "average_position": 4,
                                }
                            ]
                        }
                    )
                    await import_history(history_property, payload, request, Response())
                    payload.rows[0].clicks = 3
                    await import_history(history_property, payload, request, Response())
                    history = await read_history(
                        history_property, day, day, request, Response(), 100, 0
                    )
                    assert len(history["rows"]) == 1
                    assert history["rows"][0]["clicks"] == 3
                    snapshot = await audit_search_history(
                        request, "https://provision-test.example/"
                    )
                    assert snapshot["end_date"] == "2026-11-01"
                    assert snapshot["rows"][0]["clicks"] == 3
                    from sga.markdown_report import render_markdown

                    markdown = render_markdown(
                        {"report": {"search_console_history": snapshot}}
                    )
                    assert "## Saved Search Console history" in markdown
                    assert "tree care" in markdown

                    excluded = await read_history(
                        history_property,
                        date(2026, 11, 2),
                        date(2026, 11, 2),
                        request,
                        Response(),
                        100,
                        0,
                    )
                    assert excluded["rows"] == []
                    initial_operator_login = await service.login(
                        "seo-operator", "correct-horse-operator-12"
                    )
                    request.state.authenticated_account = (
                        initial_operator_login.principal
                    )
                    with pytest.raises(HTTPException) as unassigned:
                        await require_property_assignment(
                            request, ["https://provision-test.example/page"]
                        )
                    assert unassigned.value.status_code == 403
                    with pytest.raises(HTTPException) as foreign_history:
                        await read_history(
                            history_property, day, day, request, Response(), 100, 0
                        )
                    assert foreign_history.value.status_code == 404
                    request.state.authenticated_account = principal
                    with pytest.raises(HTTPException) as unregistered:
                        await require_property_assignment(
                            request, ["https://unregistered.example/"]
                        )
                    assert unregistered.value.status_code == 403
                    assert (
                        await service.revoke_property(
                            principal, "provision-test.example"
                        )
                        == "succeeded"
                    )
                    with pytest.raises(HTTPException) as revoked:
                        await require_property_assignment(
                            request, ["https://provision-test.example/page"]
                        )
                    assert revoked.value.status_code == 403
                    assert (
                        await service.revoke_property(
                            principal, "provision-test.example"
                        )
                        == "already_revoked"
                    )
                    async with database.transaction() as db:
                        revoked_assignment = await db.scalar(
                            select(AccountPropertyAssignment).where(
                                AccountPropertyAssignment.property_id
                                == provisioned_property_id
                            )
                        )
                        assert revoked_assignment.state == "revoked"
                        assert revoked_assignment.revoked_at is not None
                        assert revoked_assignment.revoked_by_account_id == admin_id
                        outcomes = (
                            await db.scalars(
                                select(SecurityAuditEvent.outcome).where(
                                    SecurityAuditEvent.property_id
                                    == provisioned_property_id,
                                    SecurityAuditEvent.event_type == "property_revoked",
                                )
                            )
                        ).all()
                        assert sorted(outcomes) == ["already_revoked", "succeeded"]
                    await service.initiate_password_reset(principal, operator_id)
                    with pytest.raises(AuthenticationRejected):
                        await service.authenticate(initial_operator_login.session_token)
                    with pytest.raises(AuthenticationRejected):
                        await service.login("seo-operator", "correct-horse-operator-12")
                    await service.set_password_from_cli(
                        "seo-operator", "replacement-password-12"
                    )
                    operator_login = await service.login(
                        "seo-operator", "replacement-password-12"
                    )
                    assert operator_login.principal.roles == ("operator",)
                    with pytest.raises(AuthenticationRejected):
                        await service.authenticate(initial_operator_login.session_token)
                    with pytest.raises(
                        AuthConflict, match="last enabled administrator"
                    ):
                        await service.change_role(principal, admin_id, "operator")
                    await service.logout(principal)
                    with pytest.raises(AuthenticationRejected):
                        await service.authenticate(logged_in.session_token)
                finally:
                    await database.dispose()

            asyncio.run(exercise_authentication())

            with pytest.raises(RuntimeError, match="not safely reversible"):
                command.downgrade(alembic_config, "base")

            if connection.in_transaction():
                connection.rollback()
    finally:
        try:
            get_settings.cache_clear()
            if schema_created:
                with engine.begin() as connection:
                    connection.execute(
                        text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
                    )
        finally:
            engine.dispose()
