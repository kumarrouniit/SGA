from __future__ import annotations

import asyncio
import builtins
from types import SimpleNamespace
from uuid import uuid4

import pytest

import sga.auth.cli as auth_cli
from sga.auth.service import LoginResult
from sga.config import Settings
from sga.database import DatabaseOperationError


def test_property_cli_requires_explicit_host_and_admin_identity() -> None:
    args = auth_cli._parser().parse_args(
        [
            "provision-property",
            "--login",
            "operator",
            "--display-name",
            "Example",
            "--hostname",
            "www.example.com",
        ]
    )

    assert args.command == "provision-property"
    assert args.login == "operator"
    assert args.display_name == "Example"
    assert args.hostname == "www.example.com"

    with pytest.raises(SystemExit):
        auth_cli._parser().parse_args(
            ["provision-property", "--display-name", "Example", "--hostname", "x.com"]
        )


def test_property_cli_authenticates_admin_and_audits_without_url_access(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    property_id = uuid4()
    events: list[object] = []
    principal = SimpleNamespace(roles=("administrator",))
    result = LoginResult(
        principal=principal,
        session_token="synthetic-session-token",
        csrf_token="synthetic-csrf-token",
    )

    class FakeDatabase:
        configured = True

        async def dispose(self):
            events.append("database_disposed")

    class FakeAuthService:
        def __init__(self, _database, _settings, _slots):
            pass

        async def login(self, login, password):
            events.append(("login", login, password))
            return result

        async def provision_property(self, actor, display_name, hostname):
            events.append(("provision", actor, display_name, hostname))
            return property_id

        async def logout(self, actor):
            events.append(("logout", actor))

    monkeypatch.setattr(auth_cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(auth_cli, "Database", lambda _settings: FakeDatabase())
    monkeypatch.setattr(auth_cli, "AuthService", FakeAuthService)
    monkeypatch.setattr(
        auth_cli.getpass,
        "getpass",
        lambda _prompt: "synthetic-password-never-printed",
    )

    asyncio.run(
        auth_cli._execute(
            "provision-property",
            "operator",
            "Example Property",
            "WWW.Example.COM.",
        )
    )

    assert events[0] == (
        "login",
        "operator",
        "synthetic-password-never-printed",
    )
    assert events[1] == (
        "provision",
        principal,
        "Example Property",
        "www.example.com",
    )
    assert events[2] == ("logout", principal)
    assert events[3] == "database_disposed"
    output = capsys.readouterr().out
    assert str(property_id) in output
    assert "synthetic-password-never-printed" not in output
    assert "synthetic-session-token" not in output
    assert "synthetic-csrf-token" not in output


def test_property_cli_rejects_url_shaped_hostname_before_password_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    class FakeDatabase:
        configured = True

        async def dispose(self):
            return None

    monkeypatch.setattr(auth_cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(auth_cli, "Database", lambda _settings: FakeDatabase())
    monkeypatch.setattr(
        auth_cli.getpass,
        "getpass",
        lambda prompt: prompts.append(prompt) or "unused",
    )

    with pytest.raises(ValueError, match="bare fully qualified DNS hostname"):
        asyncio.run(
            auth_cli._execute(
                "provision-property",
                "operator",
                "Example",
                "https://example.com/path",
            )
        )

    assert prompts == []


def test_property_cli_reports_committed_provisioning_if_logout_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    principal = SimpleNamespace(roles=("administrator",))

    class FakeDatabase:
        configured = True

        async def dispose(self):
            events.append("database_disposed")

    class FakeAuthService:
        def __init__(self, _database, _settings, _slots):
            pass

        async def login(self, _login, _password):
            return LoginResult(
                principal=principal,
                session_token="synthetic-session-token",
                csrf_token="synthetic-csrf-token",
            )

        async def provision_property(self, _actor, _display_name, _hostname):
            events.append("property_committed")
            return uuid4()

        async def logout(self, _actor):
            raise DatabaseOperationError("synthetic logout failure")

    monkeypatch.setattr(auth_cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(auth_cli, "Database", lambda _settings: FakeDatabase())
    monkeypatch.setattr(auth_cli, "AuthService", FakeAuthService)
    monkeypatch.setattr(auth_cli.getpass, "getpass", lambda _prompt: "password")

    with pytest.raises(
        auth_cli.AuthServiceUnavailable,
        match="property provisioning succeeded.*could not be revoked",
    ):
        asyncio.run(
            auth_cli._execute(
                "provision-property",
                "operator",
                "Example Property",
                "www.example.com",
            )
        )

    assert events == ["property_committed", "database_disposed"]


def test_property_revocation_cli_requires_exact_host_and_admin_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = auth_cli._parser().parse_args(
        [
            "revoke-property",
            "--login",
            "operator",
            "--hostname",
            "www.example.com",
        ]
    )
    assert args.command == "revoke-property"
    assert args.hostname == "www.example.com"

    events: list[object] = []
    principal = SimpleNamespace(roles=("administrator",))
    result = LoginResult(
        principal=principal,
        session_token="synthetic-session-token",
        csrf_token="synthetic-csrf-token",
    )

    class FakeDatabase:
        configured = True

        async def dispose(self):
            events.append("database_disposed")

    class FakeAuthService:
        def __init__(self, _database, _settings, _slots):
            pass

        async def login(self, login, password):
            events.append(("login", login, password))
            return result

        async def revoke_property(self, actor, hostname):
            events.append(("revoke", actor, hostname))
            return "succeeded"

        async def logout(self, actor):
            events.append(("logout", actor))

    monkeypatch.setattr(auth_cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(auth_cli, "Database", lambda _settings: FakeDatabase())
    monkeypatch.setattr(auth_cli, "AuthService", FakeAuthService)
    monkeypatch.setattr(builtins, "input", lambda _prompt: "www.example.com")
    monkeypatch.setattr(auth_cli.getpass, "getpass", lambda _prompt: "password")

    asyncio.run(
        auth_cli._execute(
            "revoke-property",
            "operator",
            None,
            "WWW.Example.COM.",
        )
    )

    assert events == [
        ("login", "operator", "password"),
        ("revoke", principal, "www.example.com"),
        ("logout", principal),
        "database_disposed",
    ]
    output = capsys.readouterr().out
    assert "revocation outcome succeeded" in output
    assert "synthetic-session-token" not in output
    assert "synthetic-csrf-token" not in output


def test_property_revocation_cli_confirmation_mismatch_prevents_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class FakeDatabase:
        configured = True

        async def dispose(self):
            events.append("database_disposed")

    class FakeAuthService:
        def __init__(self, _database, _settings, _slots):
            pass

        async def login(self, _login, _password):
            events.append("login")
            raise AssertionError("mismatch must stop before authentication")

    monkeypatch.setattr(auth_cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(auth_cli, "Database", lambda _settings: FakeDatabase())
    monkeypatch.setattr(auth_cli, "AuthService", FakeAuthService)
    monkeypatch.setattr(builtins, "input", lambda _prompt: "example.com")

    with pytest.raises(ValueError, match="confirmation did not match"):
        asyncio.run(
            auth_cli._execute(
                "revoke-property",
                "operator",
                None,
                "www.example.com",
            )
        )

    assert events == ["database_disposed"]
