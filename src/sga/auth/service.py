from __future__ import annotations

import asyncio
import ipaddress
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from sga.auth.security import (
    PasswordHashCapacityError,
    check_password,
    digest_token,
    hash_password,
    normalize_login_name,
    password_parameters,
)
from sga.config import Settings
from sga.database import Database
from sga.database.models import (
    Account,
    AccountPropertyAssignment,
    AccountRole,
    BootstrapState,
    LoginRateLimit,
    PasswordCredential,
    Property,
    PropertyHost,
    Role,
    SecurityAuditEvent,
    Session,
)

GLOBAL_BUCKET_KEY = "f1b0b8208b3b73a68a5a0b4981df03cc06b4477ee51be0339c27c5c8d66d6d54"
_ADMIN_MEMBERSHIP_LOCK = 0x53474141444D494E
_PROPERTY_PROVISIONING_LOCK = 0x53474150524F5052
_PROPERTY_HOST_PATTERN = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class AuthenticationRejected(RuntimeError):
    pass


class AuthenticationRateLimited(RuntimeError):
    pass


class AuthServiceUnavailable(RuntimeError):
    pass


class AuthConflict(RuntimeError):
    pass


class PropertyProvisioningConflict(AuthConflict):
    pass


class PropertyRevocationTargetNotFound(AuthConflict):
    pass


class PropertyRevocationTargetAmbiguous(AuthConflict):
    pass


class AccountNotFound(RuntimeError):
    pass


class BootstrapRejected(RuntimeError):
    pass


@dataclass(frozen=True)
class AuthenticatedAccount:
    account: Account
    roles: tuple[str, ...]
    session_id: UUID
    expires_at: datetime
    csrf_digest: str


@dataclass(frozen=True)
class LoginResult:
    principal: AuthenticatedAccount
    session_token: str
    csrf_token: str


def _audit(
    session: AsyncSession,
    event_type: str,
    outcome: str,
    *,
    actor: UUID | None = None,
    target: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    session.add(
        SecurityAuditEvent(
            event_type=event_type,
            outcome=outcome,
            actor_account_id=actor,
            target_account_id=target,
            metadata_json=metadata or {},
        )
    )


def normalize_property_hostname(hostname: str) -> str:
    normalized = hostname.strip().casefold().removesuffix(".")
    try:
        normalized.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("property hostname must be an ASCII DNS name") from exc
    if not _PROPERTY_HOST_PATTERN.fullmatch(normalized):
        raise ValueError("provide a bare fully qualified DNS hostname")
    try:
        ipaddress.ip_address(normalized)
    except ValueError:
        pass
    else:
        raise ValueError("property hostname must not be an IP address")
    if normalized in {"localhost", "localhost.localdomain"} or normalized.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise ValueError("property hostname must not be a local-only name")
    return normalized


class AuthService:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        password_hash_slots: BoundedSemaphore,
    ) -> None:
        self.database = database
        self.settings = settings
        self.password_hash_slots = password_hash_slots

    async def bootstrap_admin(
        self, login_name: str, display_name: str, password: str
    ) -> UUID:
        normalized_login = normalize_login_name(login_name)
        if not normalized_login or len(normalized_login) > 128:
            raise ValueError("login name must contain 1 to 128 characters")
        encoded, parameters = await self._hash_password(password)
        rejection: str | None = None
        account_id: UUID | None = None
        async with self.database.transaction() as db:
            state = await db.scalar(
                select(BootstrapState)
                .where(BootstrapState.singleton_id == 1)
                .with_for_update()
            )
            if state is None:
                rejection = (
                    "identity schema is not initialized; run reviewed migrations first"
                )
            elif state.initialized_at is not None:
                _audit(db, "bootstrap_admin", "denied")
                rejection = "administrator bootstrap has already completed"
            else:
                existing_admin = await db.scalar(
                    select(AccountRole.account_id)
                    .where(AccountRole.role_name == "administrator")
                    .limit(1)
                )
                role = await db.get(Role, "administrator")
                if existing_admin is not None:
                    _audit(db, "bootstrap_admin", "denied")
                    rejection = (
                        "an administrator already exists; bootstrap cannot be repeated"
                    )
                elif role is None:
                    rejection = "administrator role is missing from the schema"
                else:
                    account = Account(
                        login_name=normalized_login,
                        display_name=display_name.strip(),
                        is_enabled=True,
                    )
                    db.add(account)
                    await db.flush()
                    account_id = account.account_id
                    db.add(
                        PasswordCredential(
                            account_id=account.account_id,
                            password_hash=encoded,
                            algorithm="argon2id",
                            parameters=parameters,
                        )
                    )
                    db.add(
                        AccountRole(
                            account_id=account.account_id,
                            role_name="administrator",
                            granted_by_account_id=account.account_id,
                        )
                    )
                    state.initialized_at = datetime.now(UTC)
                    state.initial_admin_account_id = account.account_id
                    _audit(
                        db,
                        "bootstrap_admin",
                        "succeeded",
                        actor=account.account_id,
                        target=account.account_id,
                    )
        if rejection is not None:
            raise BootstrapRejected(rejection)
        if account_id is None:
            raise AuthServiceUnavailable("administrator bootstrap did not complete")
        return account_id

    async def reserve_login_attempt(self, login_name: str) -> None:
        now = datetime.now(UTC)
        identity_key = digest_token(normalize_login_name(login_name))
        limited = False
        async with self.database.transaction() as db:
            global_bucket = await db.scalar(
                select(LoginRateLimit)
                .where(LoginRateLimit.bucket_key == GLOBAL_BUCKET_KEY)
                .with_for_update()
            )
            if global_bucket is None:
                raise AuthServiceUnavailable(
                    "global login rate-limit state is missing; apply migrations"
                )
            global_elapsed = (now - global_bucket.window_started_at).total_seconds()
            if global_elapsed >= self.settings.auth_global_login_window_seconds:
                global_bucket.window_started_at = now
                global_bucket.attempt_count = 0
                global_bucket.failure_count = 0
                global_bucket.locked_until = None
            if (
                global_bucket.locked_until is not None
                and global_bucket.locked_until > now
            ):
                limited = True
            elif (
                global_bucket.attempt_count
                >= self.settings.auth_global_login_max_attempts
            ):
                global_bucket.locked_until = now + timedelta(
                    seconds=self.settings.auth_global_login_window_seconds
                )
                limited = True
            else:
                identity = await db.scalar(
                    select(LoginRateLimit)
                    .where(LoginRateLimit.bucket_key == identity_key)
                    .with_for_update()
                )
                if identity is None:
                    identity = LoginRateLimit(
                        bucket_key=identity_key,
                        window_started_at=now,
                        attempt_count=0,
                        failure_count=0,
                    )
                    db.add(identity)
                    await db.flush()
                elapsed = (now - identity.window_started_at).total_seconds()
                if elapsed >= self.settings.auth_login_window_seconds:
                    identity.window_started_at = now
                    identity.attempt_count = 0
                    identity.failure_count = 0
                    identity.locked_until = None
                if identity.locked_until is not None and identity.locked_until > now:
                    limited = True
                elif identity.attempt_count >= self.settings.auth_login_max_attempts:
                    identity.locked_until = now + timedelta(
                        seconds=self.settings.auth_login_lockout_seconds
                    )
                    limited = True
                else:
                    global_bucket.attempt_count += 1
                    global_bucket.updated_at = now
                    identity.attempt_count += 1
                    identity.updated_at = now
                    await db.execute(
                        delete(LoginRateLimit).where(
                            # The current identity may still have an old
                            # database timestamp: this session deliberately
                            # disables autoflush. Never prune its pending update.
                            LoginRateLimit.bucket_key.not_in(
                                (GLOBAL_BUCKET_KEY, identity_key)
                            ),
                            LoginRateLimit.updated_at < now - timedelta(hours=24),
                        )
                    )
            if not limited:
                await db.execute(
                    delete(Session).where(Session.expires_at < now - timedelta(days=1))
                )
        if limited:
            raise AuthenticationRateLimited

    async def login(self, login_name: str, password: str) -> LoginResult:
        normalized_login = normalize_login_name(login_name)
        await self.reserve_login_attempt(normalized_login)
        async with self.database.transaction() as db:
            result = await db.execute(
                select(Account, PasswordCredential)
                .outerjoin(
                    PasswordCredential,
                    PasswordCredential.account_id == Account.account_id,
                )
                .where(Account.login_name == normalized_login)
            )
            row = result.first()
            account: Account | None = row[0] if row is not None else None
            credential: PasswordCredential | None = row[1] if row is not None else None
            stored_hash = credential.password_hash if credential is not None else None

        try:
            password_check = await asyncio.to_thread(
                check_password,
                stored_hash,
                password,
                self.password_hash_slots,
            )
        except PasswordHashCapacityError as exc:
            raise AuthServiceUnavailable(
                "password verification capacity is busy; retry shortly"
            ) from exc

        if (
            account is None
            or credential is None
            or not account.is_enabled
            or account.password_reset_required
            or not password_check.valid
        ):
            await self._record_login_failure(normalized_login, account)
            raise AuthenticationRejected

        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        expires_at = now + timedelta(
            minutes=self.settings.auth_session_lifetime_minutes
        )
        async with self.database.transaction() as db:
            current = await db.scalar(
                select(Account)
                .where(Account.account_id == account.account_id)
                .with_for_update()
            )
            current_credential = await db.get(PasswordCredential, account.account_id)
            if (
                current is None
                or current_credential is None
                or not current.is_enabled
                or current.password_reset_required
                or current.auth_version != account.auth_version
                or current_credential.password_hash != stored_hash
            ):
                await self._record_login_failure_in_transaction(
                    db, normalized_login, current
                )
                rejection = True
            else:
                rejection = False
            principal: AuthenticatedAccount | None = None
            if not rejection and password_check.replacement_hash is not None:
                current_credential.password_hash = password_check.replacement_hash
                current_credential.parameters = password_parameters()
                current_credential.password_changed_at = now
            if not rejection:
                auth_session = Session(
                    session_id=uuid4(),
                    account_id=current.account_id,
                    token_digest=digest_token(session_token),
                    csrf_digest=digest_token(csrf_token),
                    issued_at=now,
                    expires_at=expires_at,
                    last_seen_at=now,
                    auth_version_snapshot=current.auth_version,
                )
                db.add(auth_session)
                await self._reset_login_failures(db, normalized_login)
                _audit(
                    db,
                    "login",
                    "succeeded",
                    actor=current.account_id,
                    target=current.account_id,
                )
                role_names = await self._role_names(db, current.account_id)
                principal = AuthenticatedAccount(
                    account=current,
                    roles=tuple(role_names),
                    session_id=auth_session.session_id,
                    expires_at=expires_at,
                    csrf_digest=auth_session.csrf_digest,
                )
        if rejection or principal is None:
            raise AuthenticationRejected
        return LoginResult(principal, session_token, csrf_token)

    async def _record_login_failure(
        self, login_name: str, account: Account | None
    ) -> None:
        async with self.database.transaction() as db:
            await self._record_login_failure_in_transaction(db, login_name, account)

    async def _record_login_failure_in_transaction(
        self, db: AsyncSession, login_name: str, account: Account | None
    ) -> None:
        now = datetime.now(UTC)
        identity_key = digest_token(login_name)
        bucket = await db.scalar(
            select(LoginRateLimit)
            .where(LoginRateLimit.bucket_key == identity_key)
            .with_for_update()
        )
        if bucket is not None:
            bucket.failure_count += 1
            bucket.updated_at = now
            if bucket.failure_count >= self.settings.auth_login_max_failures:
                bucket.locked_until = now + timedelta(
                    seconds=self.settings.auth_login_lockout_seconds
                )
        _audit(
            db,
            "login",
            "failed",
            actor=account.account_id if account else None,
            target=account.account_id if account else None,
            metadata={"identity_digest": identity_key},
        )

    async def _reset_login_failures(self, db: AsyncSession, login_name: str) -> None:
        identity_key = digest_token(login_name)
        bucket = await db.scalar(
            select(LoginRateLimit)
            .where(LoginRateLimit.bucket_key == identity_key)
            .with_for_update()
        )
        if bucket is not None:
            bucket.attempt_count = 0
            bucket.failure_count = 0
            bucket.locked_until = None
            bucket.window_started_at = datetime.now(UTC)
            bucket.updated_at = datetime.now(UTC)

    async def authenticate(self, session_token: str | None) -> AuthenticatedAccount:
        if not session_token or len(session_token) > 128:
            raise AuthenticationRejected
        now = datetime.now(UTC)
        async with self.database.transaction() as db:
            result = await db.execute(
                select(Session, Account)
                .join(Account, Account.account_id == Session.account_id)
                .where(
                    Session.token_digest == digest_token(session_token),
                    Session.revoked_at.is_(None),
                    Session.expires_at > now,
                    Session.auth_version_snapshot == Account.auth_version,
                    Account.is_enabled.is_(True),
                    Account.password_reset_required.is_(False),
                )
            )
            row = result.first()
            if row is None:
                raise AuthenticationRejected
            auth_session, account = row
            auth_session.last_seen_at = now
            role_names = await self._role_names(db, account.account_id)
            return AuthenticatedAccount(
                account=account,
                roles=tuple(role_names),
                session_id=auth_session.session_id,
                expires_at=auth_session.expires_at,
                csrf_digest=auth_session.csrf_digest,
            )

    async def record_authorization_denial(self, route: str) -> None:
        async with self.database.transaction() as db:
            _audit(
                db,
                "authorization_denied",
                "denied",
                metadata={"route": route[:120]},
            )

    async def logout(self, principal: AuthenticatedAccount) -> None:
        now = datetime.now(UTC)
        async with self.database.transaction() as db:
            auth_session = await db.get(Session, principal.session_id)
            if auth_session is not None and auth_session.revoked_at is None:
                auth_session.revoked_at = max(now, auth_session.issued_at)
                _audit(
                    db,
                    "logout",
                    "succeeded",
                    actor=principal.account.account_id,
                    target=principal.account.account_id,
                )

    async def _lock_and_validate_admin(
        self,
        db: AsyncSession,
        actor: AuthenticatedAccount,
        now: datetime | None = None,
    ) -> Account:
        """Revalidate administrator privileges and session within a transaction."""
        now = now or datetime.now(UTC)
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                key=_ADMIN_MEMBERSHIP_LOCK
            )
        )
        account = await db.scalar(
            select(Account)
            .where(Account.account_id == actor.account.account_id)
            .with_for_update()
        )
        if account is None or not account.is_enabled or account.password_reset_required:
            raise AuthenticationRejected

        roles = await self._role_names(db, account.account_id)
        if "administrator" not in roles:
            raise AuthenticationRejected

        auth_session = await db.scalar(
            select(Session)
            .where(
                Session.session_id == actor.session_id,
                Session.account_id == account.account_id,
            )
            .with_for_update()
        )
        if (
            auth_session is None
            or auth_session.revoked_at is not None
            or auth_session.expires_at <= now
            or auth_session.auth_version_snapshot != account.auth_version
        ):
            raise AuthenticationRejected
        return account

    async def list_accounts(
        self, actor: AuthenticatedAccount, limit: int, offset: int
    ) -> list[dict[str, Any]]:
        async with self.database.transaction() as db:
            await self._lock_and_validate_admin(db, actor)
            accounts = list(
                (
                    await db.scalars(
                        select(Account)
                        .order_by(Account.login_name)
                        .limit(limit)
                        .offset(offset)
                    )
                ).all()
            )
            items = []
            for account in accounts:
                items.append(
                    {
                        "account_id": account.account_id,
                        "login_name": account.login_name,
                        "display_name": account.display_name,
                        "roles": await self._role_names(db, account.account_id),
                        "is_enabled": account.is_enabled,
                        "password_reset_required": account.password_reset_required,
                        "created_at": account.created_at,
                    }
                )
            return items

    async def create_account(
        self,
        actor: AuthenticatedAccount,
        login_name: str,
        display_name: str,
        role_name: str,
        initial_password: str,
    ) -> dict[str, Any]:
        normalized_login = normalize_login_name(login_name)
        encoded, parameters = await self._hash_password(initial_password)
        async with self.database.transaction() as db:
            await self._lock_and_validate_admin(db, actor)
            exists = await db.scalar(
                select(Account.account_id).where(Account.login_name == normalized_login)
            )
            role = await db.get(Role, role_name)
            if exists is not None:
                raise AuthConflict("an account with that login name already exists")
            if role is None:
                raise ValueError("requested role is not configured")
            account = Account(
                login_name=normalized_login,
                display_name=display_name.strip(),
                is_enabled=True,
            )
            db.add(account)
            await db.flush()
            db.add(
                PasswordCredential(
                    account_id=account.account_id,
                    password_hash=encoded,
                    algorithm="argon2id",
                    parameters=parameters,
                )
            )
            db.add(
                AccountRole(
                    account_id=account.account_id,
                    role_name=role_name,
                    granted_by_account_id=actor.account.account_id,
                )
            )
            _audit(
                db,
                "account_created",
                "succeeded",
                actor=actor.account.account_id,
                target=account.account_id,
                metadata={"role": role_name},
            )
            return {
                "account_id": account.account_id,
                "login_name": account.login_name,
                "display_name": account.display_name,
                "roles": [role_name],
                "is_enabled": account.is_enabled,
                "password_reset_required": False,
                "created_at": account.created_at or datetime.now(UTC),
            }

    async def provision_property(
        self,
        actor: AuthenticatedAccount,
        display_name: str,
        hostname: str,
        *,
        include_www_alias: bool = False,
    ) -> UUID:
        normalized_hostname = normalize_property_hostname(hostname)
        hosts = {normalized_hostname}
        if include_www_alias:
            base = normalized_hostname.removeprefix("www.")
            hosts = {
                normalize_property_hostname(base),
                normalize_property_hostname("www." + base),
            }
        normalized_display_name = display_name.strip()
        if not 1 <= len(normalized_display_name) <= 160:
            raise ValueError("property display name must contain 1 to 160 characters")

        now = datetime.now(UTC)
        hostname_conflict = False
        property_id: UUID | None = None
        async with self.database.transaction() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                    key=_ADMIN_MEMBERSHIP_LOCK
                )
            )
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                    key=_PROPERTY_PROVISIONING_LOCK
                )
            )
            account = await db.scalar(
                select(Account)
                .where(Account.account_id == actor.account.account_id)
                .with_for_update()
            )
            if (
                account is None
                or not account.is_enabled
                or account.password_reset_required
            ):
                raise AuthenticationRejected

            roles = await self._role_names(db, account.account_id)
            if "administrator" not in roles:
                raise AuthenticationRejected

            auth_session = await db.scalar(
                select(Session)
                .where(
                    Session.session_id == actor.session_id,
                    Session.account_id == account.account_id,
                )
                .with_for_update()
            )
            if (
                auth_session is None
                or auth_session.revoked_at is not None
                or auth_session.expires_at <= now
                or auth_session.auth_version_snapshot != account.auth_version
            ):
                raise AuthenticationRejected

            existing_host = await db.scalar(
                select(PropertyHost.property_host_id)
                .where(PropertyHost.hostname.in_(hosts))
                .with_for_update()
            )
            if existing_host is not None:
                db.add(
                    SecurityAuditEvent(
                        event_type="property_provisioning_denied",
                        outcome="denied",
                        actor_account_id=account.account_id,
                        target_account_id=account.account_id,
                        metadata_json={
                            "hostname": normalized_hostname,
                            "reason": "hostname_already_registered",
                        },
                    )
                )
                hostname_conflict = True
            else:
                property_id = uuid4()
                db.add(
                    Property(
                        property_id=property_id,
                        display_name=normalized_display_name,
                        state="active",
                        registered_by_account_id=account.account_id,
                        approved_by_account_id=account.account_id,
                        approved_at=now,
                    )
                )
                # Flush the parent before inserting dependent rows.
                await db.flush()
                for registered_host in sorted(hosts):
                    db.add(
                        PropertyHost(
                            property_id=property_id,
                            hostname=registered_host,
                            registered_by_account_id=account.account_id,
                        )
                    )
                db.add(
                    AccountPropertyAssignment(
                        account_id=account.account_id,
                        property_id=property_id,
                        state="active",
                        granted_by_account_id=account.account_id,
                    )
                )
                db.add(
                    SecurityAuditEvent(
                        event_type="property_provisioned",
                        outcome="succeeded",
                        actor_account_id=account.account_id,
                        target_account_id=account.account_id,
                        property_id=property_id,
                        metadata_json={
                            "hostname": normalized_hostname,
                            "assignment_scope": "administrator_self",
                            **({"hosts": sorted(hosts)} if include_www_alias else {}),
                        },
                    )
                )
        if hostname_conflict:
            raise PropertyProvisioningConflict(
                "property hostname is already registered"
            )
        if property_id is None:
            raise RuntimeError("property provisioning completed without an identifier")
        return property_id

    async def revoke_property(
        self,
        actor: AuthenticatedAccount,
        hostname: str,
    ) -> str:
        normalized_hostname = normalize_property_hostname(hostname)
        now = datetime.now(UTC)
        target_error: type[AuthConflict] | None = None
        outcome: str | None = None
        async with self.database.transaction() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                    key=_ADMIN_MEMBERSHIP_LOCK
                )
            )
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:key)").bindparams(
                    key=_PROPERTY_PROVISIONING_LOCK
                )
            )
            account = await db.scalar(
                select(Account)
                .where(Account.account_id == actor.account.account_id)
                .with_for_update()
            )
            if (
                account is None
                or not account.is_enabled
                or account.password_reset_required
            ):
                raise AuthenticationRejected

            roles = await self._role_names(db, account.account_id)
            if "administrator" not in roles:
                raise AuthenticationRejected

            auth_session = await db.scalar(
                select(Session)
                .where(
                    Session.session_id == actor.session_id,
                    Session.account_id == account.account_id,
                )
                .with_for_update()
            )
            if (
                auth_session is None
                or auth_session.revoked_at is not None
                or auth_session.expires_at <= now
                or auth_session.auth_version_snapshot != account.auth_version
            ):
                raise AuthenticationRejected

            targets = (
                await db.execute(
                    select(PropertyHost.hostname, Property)
                    .join(Property, Property.property_id == PropertyHost.property_id)
                    .where(PropertyHost.hostname == normalized_hostname)
                    .with_for_update()
                )
            ).all()
            if len(targets) != 1:
                reason = "hostname_not_registered" if not targets else "ambiguous_host"
                db.add(
                    SecurityAuditEvent(
                        event_type="property_revocation_denied",
                        outcome="denied",
                        actor_account_id=account.account_id,
                        target_account_id=account.account_id,
                        metadata_json={
                            "hostname": normalized_hostname,
                            "reason": reason,
                        },
                    )
                )
                target_error = (
                    PropertyRevocationTargetNotFound
                    if not targets
                    else PropertyRevocationTargetAmbiguous
                )
            else:
                registered_hostname, property_record = targets[0]
                assignments = list(
                    (
                        await db.scalars(
                            select(AccountPropertyAssignment)
                            .where(
                                AccountPropertyAssignment.property_id
                                == property_record.property_id,
                                AccountPropertyAssignment.state == "active",
                            )
                            .with_for_update()
                        )
                    ).all()
                )
                previous_state = property_record.state
                for assignment in assignments:
                    assignment.state = "revoked"
                    assignment.revoked_by_account_id = account.account_id
                    assignment.revoked_at = now
                property_record.state = "disabled"
                outcome = (
                    "succeeded"
                    if previous_state != "disabled" or assignments
                    else "already_revoked"
                )
                db.add(
                    SecurityAuditEvent(
                        event_type="property_revoked",
                        outcome=outcome,
                        actor_account_id=account.account_id,
                        target_account_id=account.account_id,
                        property_id=property_record.property_id,
                        metadata_json={
                            "hostname": registered_hostname,
                            "previous_state": previous_state,
                            "assignments_revoked": len(assignments),
                        },
                    )
                )

        if target_error is PropertyRevocationTargetNotFound:
            raise target_error("property hostname is not registered")
        if target_error is PropertyRevocationTargetAmbiguous:
            raise target_error("property hostname matches multiple records")
        if outcome is None:
            raise RuntimeError("property revocation completed without an outcome")
        return outcome

    async def update_account(
        self,
        actor: AuthenticatedAccount,
        account_id: UUID,
        display_name: str | None,
        is_enabled: bool | None,
    ) -> None:
        async with self.database.transaction() as db:
            await self._lock_and_validate_admin(db, actor)
            account = await db.scalar(
                select(Account)
                .where(Account.account_id == account_id)
                .with_for_update()
            )
            if account is None:
                raise AccountNotFound
            if is_enabled is False and account.is_enabled:
                roles = await self._role_names(db, account_id)
                if "administrator" in roles:
                    await self._ensure_another_active_admin(db, account_id)
                account.auth_version += 1
                await db.execute(
                    update(Session)
                    .where(
                        Session.account_id == account_id, Session.revoked_at.is_(None)
                    )
                    .values(revoked_at=func.greatest(func.now(), Session.issued_at))
                )
            if display_name is not None:
                account.display_name = display_name
            if is_enabled is not None:
                account.is_enabled = is_enabled
            _audit(
                db,
                "account_updated",
                "succeeded",
                actor=actor.account.account_id,
                target=account_id,
                metadata={
                    "enabled": account.is_enabled,
                    "display_name_changed": display_name is not None,
                },
            )

    async def change_role(
        self,
        actor: AuthenticatedAccount,
        account_id: UUID,
        role_name: str,
    ) -> None:
        async with self.database.transaction() as db:
            await self._lock_and_validate_admin(db, actor)
            account = await db.scalar(
                select(Account)
                .where(Account.account_id == account_id)
                .with_for_update()
            )
            role = await db.get(Role, role_name)
            if account is None:
                raise AccountNotFound
            if role is None:
                raise ValueError("requested role is not configured")
            old_roles = await self._role_names(db, account_id)
            if (
                account.is_enabled
                and "administrator" in old_roles
                and role_name != "administrator"
            ):
                await self._ensure_another_active_admin(db, account_id)
            await db.execute(
                delete(AccountRole).where(AccountRole.account_id == account_id)
            )
            db.add(
                AccountRole(
                    account_id=account_id,
                    role_name=role_name,
                    granted_by_account_id=actor.account.account_id,
                )
            )
            account.auth_version += 1
            await db.execute(
                update(Session)
                .where(Session.account_id == account_id, Session.revoked_at.is_(None))
                .values(revoked_at=func.greatest(func.now(), Session.issued_at))
            )
            _audit(
                db,
                "account_role_changed",
                "succeeded",
                actor=actor.account.account_id,
                target=account_id,
                metadata={"from_roles": old_roles, "to_role": role_name},
            )

    async def initiate_password_reset(
        self, actor: AuthenticatedAccount, account_id: UUID
    ) -> None:
        async with self.database.transaction() as db:
            await self._lock_and_validate_admin(db, actor)
            account = await db.scalar(
                select(Account)
                .where(Account.account_id == account_id)
                .with_for_update()
            )
            if account is None:
                raise AccountNotFound
            account.password_reset_required = True
            account.auth_version += 1
            await db.execute(
                update(Session)
                .where(Session.account_id == account_id, Session.revoked_at.is_(None))
                .values(revoked_at=func.greatest(func.now(), Session.issued_at))
            )
            _audit(
                db,
                "password_reset_initiated",
                "succeeded",
                actor=actor.account.account_id,
                target=account_id,
            )

    async def set_password_from_cli(self, login_name: str, password: str) -> UUID:
        normalized_login = normalize_login_name(login_name)
        encoded, parameters = await self._hash_password(password)
        async with self.database.transaction() as db:
            account = await db.scalar(
                select(Account)
                .where(Account.login_name == normalized_login)
                .with_for_update()
            )
            if account is None:
                raise AccountNotFound
            if not account.password_reset_required:
                raise AuthConflict(
                    "password reset was not initiated; use the administrator reset workflow"
                )
            credential = await db.get(PasswordCredential, account.account_id)
            if credential is None:
                raise AuthServiceUnavailable("account password credential is missing")
            credential.password_hash = encoded
            credential.parameters = parameters
            credential.password_changed_at = datetime.now(UTC)
            account.password_reset_required = False
            account.auth_version += 1
            await db.execute(
                update(Session)
                .where(Session.account_id == account.account_id)
                .values(revoked_at=func.greatest(func.now(), Session.issued_at))
            )
            _audit(
                db,
                "password_reset_completed",
                "succeeded",
                actor=account.account_id,
                target=account.account_id,
            )
            return account.account_id

    async def recover_admin_password_from_cli(
        self, login_name: str, password: str
    ) -> UUID:
        normalized_login = normalize_login_name(login_name)
        encoded, parameters = await self._hash_password(password)
        async with self.database.transaction() as db:
            account = await db.scalar(
                select(Account)
                .where(Account.login_name == normalized_login)
                .with_for_update()
            )
            if account is None:
                raise AccountNotFound
            roles = await self._role_names(db, account.account_id)
            if "administrator" not in roles:
                raise AuthConflict(
                    "local recovery is limited to an existing administrator account"
                )
            credential = await db.get(PasswordCredential, account.account_id)
            if credential is None:
                raise AuthServiceUnavailable("account password credential is missing")
            credential.password_hash = encoded
            credential.parameters = parameters
            credential.password_changed_at = datetime.now(UTC)
            account.password_reset_required = False
            account.is_enabled = True
            account.auth_version += 1
            await db.execute(
                update(Session)
                .where(Session.account_id == account.account_id)
                .values(revoked_at=func.greatest(func.now(), Session.issued_at))
            )
            _audit(
                db,
                "administrator_recovered",
                "succeeded",
                target=account.account_id,
                metadata={"method": "trusted_local_cli"},
            )
            return account.account_id

    async def _ensure_another_active_admin(
        self, db: AsyncSession, excluded_id: UUID
    ) -> None:
        count = await db.scalar(
            select(func.count())
            .select_from(AccountRole)
            .join(Account, Account.account_id == AccountRole.account_id)
            .where(
                AccountRole.role_name == "administrator",
                Account.is_enabled.is_(True),
                Account.account_id != excluded_id,
            )
        )
        if not count:
            raise AuthConflict("the last enabled administrator cannot be removed")

    async def _hash_password(self, password: str) -> tuple[str, dict[str, Any]]:
        try:
            return await asyncio.to_thread(
                hash_password,
                password,
                self.settings.auth_password_min_length,
                self.password_hash_slots,
            )
        except PasswordHashCapacityError as exc:
            raise AuthServiceUnavailable(
                "password hashing capacity is busy; retry shortly"
            ) from exc

    @staticmethod
    async def _role_names(db: AsyncSession, account_id: UUID) -> list[str]:
        return list(
            (
                await db.scalars(
                    select(AccountRole.role_name)
                    .where(AccountRole.account_id == account_id)
                    .order_by(AccountRole.role_name)
                )
            ).all()
        )
