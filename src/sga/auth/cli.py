from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
from collections.abc import Sequence
from threading import BoundedSemaphore

from sga.auth.service import (
    AccountNotFound,
    AuthConflict,
    AuthenticationRejected,
    AuthService,
    AuthServiceUnavailable,
    BootstrapRejected,
    normalize_property_hostname,
)
from sga.config import get_settings
from sga.database import Database, DatabaseConfigurationError, DatabaseOperationError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sga auth")
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser(
        "bootstrap-admin",
        help="create the first administrator using a hidden password prompt",
    )
    bootstrap.add_argument("--login", required=True)
    bootstrap.add_argument("--display-name", required=True)
    set_password = commands.add_parser(
        "set-password",
        help="complete an administrator-initiated password reset",
    )
    set_password.add_argument("--login", required=True)
    recover = commands.add_parser(
        "recover-admin-password",
        help="reset and re-enable an administrator from the trusted local terminal",
    )
    recover.add_argument("--login", required=True)
    provision = commands.add_parser(
        "provision-property",
        help="register one exact hostname and assign it to the authenticated administrator",
    )
    provision.add_argument("--login", required=True)
    provision.add_argument("--display-name", required=True)
    provision.add_argument("--hostname", required=True)
    revoke = commands.add_parser(
        "revoke-property",
        help="disable one registered property and revoke all its account assignments",
    )
    revoke.add_argument("--login", required=True)
    revoke.add_argument("--hostname", required=True)
    return parser


def _prompt_new_password(prompt: str = "New password: ") -> str:
    password = getpass.getpass(prompt)
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("password confirmation does not match")
    return password


async def _execute(
    command: str,
    login: str,
    display_name: str | None,
    hostname: str | None = None,
) -> None:
    settings = get_settings()
    database = Database(settings)
    try:
        if not database.configured:
            raise DatabaseConfigurationError(
                "set SGA_DATABASE_URL before running database-backed auth commands"
            )
        service = AuthService(
            database,
            settings,
            BoundedSemaphore(value=settings.auth_hash_concurrency),
        )
        if command == "bootstrap-admin":
            password = await asyncio.to_thread(_prompt_new_password)
            account_id = await service.bootstrap_admin(
                login, display_name or "", password
            )
            print(f"Initial administrator created (account ID: {account_id}).")
        elif command == "recover-admin-password":
            password = await asyncio.to_thread(_prompt_new_password)
            account_id = await service.recover_admin_password_from_cli(login, password)
            print(f"Administrator recovery completed (account ID: {account_id}).")
        elif command == "set-password":
            password = await asyncio.to_thread(_prompt_new_password)
            account_id = await service.set_password_from_cli(login, password)
            print(f"Password reset completed (account ID: {account_id}).")
        elif command == "revoke-property":
            if hostname is None:
                raise ValueError("property revocation requires an exact hostname")
            normalized_hostname = normalize_property_hostname(hostname)
            confirmation = await asyncio.to_thread(
                input,
                f"Type {normalized_hostname} exactly to disable this property: ",
            )
            if confirmation != normalized_hostname:
                raise ValueError("property hostname confirmation did not match")
            admin_password = await asyncio.to_thread(
                getpass.getpass,
                "Current administrator password: ",
            )
            result = await service.login(login, admin_password)
            revocation_state = "not_attempted"
            try:
                revocation_state = "uncertain"
                outcome = await service.revoke_property(
                    result.principal,
                    normalized_hostname,
                )
                revocation_state = "completed"
            except DatabaseOperationError as exc:
                raise AuthServiceUnavailable(
                    "the database reported a revocation failure; the final "
                    "transaction outcome may be uncertain, so inspect the "
                    "property audit history before retrying"
                ) from exc
            finally:
                try:
                    await service.logout(result.principal)
                except DatabaseOperationError as exc:
                    if revocation_state == "completed":
                        raise AuthServiceUnavailable(
                            f"property revocation outcome was {outcome}, but the "
                            "temporary administrator session could not be revoked; "
                            "it may remain valid until expiry"
                        ) from exc
                    if revocation_state == "uncertain":
                        raise AuthServiceUnavailable(
                            "the property revocation outcome may be uncertain, and "
                            "the temporary administrator session could not be "
                            "revoked; inspect the audit history and session expiry"
                        ) from exc
                    raise AuthServiceUnavailable(
                        "property revocation did not complete, and the temporary "
                        "administrator session could not be revoked; it may remain "
                        "valid until expiry"
                    ) from exc
            print(f"Property {normalized_hostname}: revocation outcome {outcome}.")
        else:
            if display_name is None or hostname is None:
                raise ValueError(
                    "property provisioning requires a display name and hostname"
                )
            normalized_hostname = normalize_property_hostname(hostname)
            admin_password = await asyncio.to_thread(
                getpass.getpass,
                "Current administrator password: ",
            )
            result = await service.login(login, admin_password)
            provisioned = False
            try:
                property_id = await service.provision_property(
                    result.principal,
                    display_name,
                    normalized_hostname,
                )
                provisioned = True
            finally:
                try:
                    await service.logout(result.principal)
                except DatabaseOperationError as exc:
                    if provisioned:
                        raise AuthServiceUnavailable(
                            "property provisioning succeeded, but the temporary "
                            "administrator session could not be revoked; it may "
                            "remain valid until expiry"
                        ) from exc
                    raise AuthServiceUnavailable(
                        "property provisioning did not complete and the temporary "
                        "administrator session could not be revoked; it may remain "
                        "valid until expiry"
                    ) from exc
            print(
                "Property registered and assigned to the administrator "
                f"(property ID: {property_id})."
            )
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    try:
        asyncio.run(
            _execute(
                args.command,
                args.login,
                getattr(args, "display_name", None),
                getattr(args, "hostname", None),
            )
        )
    except (
        AccountNotFound,
        AuthConflict,
        AuthServiceUnavailable,
        AuthenticationRejected,
        BootstrapRejected,
        DatabaseConfigurationError,
        DatabaseOperationError,
        ValueError,
    ) as exc:
        print(f"Authentication command failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
