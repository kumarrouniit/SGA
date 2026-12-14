import json
import re
import unicodedata
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    validates,
)

_NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_FORBIDDEN_AUDIT_KEYS = (
    "password",
    "token",
    "secret",
    "api_key",
    "authorization",
    "cookie",
    "credential",
    "raw_body",
    "evidence",
)
_HOST_PATTERN = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=_NAMING_CONVENTION)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("length(login_name) BETWEEN 1 AND 128", name="login_length"),
        CheckConstraint("auth_version >= 1", name="positive_auth_version"),
        UniqueConstraint("login_name", name="uq_accounts_login_name"),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    login_name: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    password_reset_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    auth_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    credentials: Mapped["PasswordCredential | None"] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    role_grants: Mapped[list["AccountRole"]] = relationship(
        back_populates="account", foreign_keys="AccountRole.account_id"
    )

    @validates("login_name")
    def normalize_login_name(self, _: str, value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value).strip().casefold()
        if not normalized or len(normalized) > 128:
            raise ValueError("login name must contain 1 to 128 characters")
        return normalized


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint(
            "role_name IN ('administrator', 'operator')",
            name="approved_role_names",
        ),
    )

    role_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    description: Mapped[str] = mapped_column(String(160), nullable=False)


class AccountRole(Base):
    __tablename__ = "account_roles"
    __table_args__ = (Index("ix_account_roles_granted_by", "granted_by_account_id"),)

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    role_name: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("roles.role_name", ondelete="RESTRICT"),
        primary_key=True,
    )
    granted_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(
        back_populates="role_grants", foreign_keys=[account_id]
    )


class PasswordCredential(Base):
    __tablename__ = "password_credentials"
    __table_args__ = (
        CheckConstraint("algorithm = 'argon2id'", name="argon2id_only"),
        CheckConstraint("password_hash LIKE '$argon2id$%'", name="hash_format"),
        CheckConstraint(
            "jsonb_typeof(parameters) = 'object'",
            name="parameters_object",
        ),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    algorithm: Mapped[str] = mapped_column(
        String(16), nullable=False, default="argon2id", server_default="argon2id"
    )
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False
    )
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="credentials")


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(
            "token_digest ~ '^[0-9a-f]{64}$'", name="token_digest_sha256_hex"
        ),
        CheckConstraint("expires_at > issued_at", name="expiry_after_issue"),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= issued_at",
            name="revocation_after_issue",
        ),
        CheckConstraint(
            "auth_version_snapshot >= 1",
            name="positive_auth_version_snapshot",
        ),
        CheckConstraint(
            "csrf_digest ~ '^[0-9a-f]{64}$'",
            name="csrf_digest_sha256_hex",
        ),
        Index("ix_sessions_account_expiry", "account_id", "expires_at"),
        Index("ix_sessions_expiry", "expires_at"),
    )

    session_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auth_version_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)


class LoginRateLimit(Base):
    __tablename__ = "login_rate_limits"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="nonnegative_attempt_count"),
        CheckConstraint("failure_count >= 0", name="nonnegative_failure_count"),
        Index("ix_login_rate_limits_updated_at", "updated_at"),
    )

    bucket_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Property(Base):
    __tablename__ = "properties"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'active', 'disabled')", name="valid_state"
        ),
        CheckConstraint(
            "(state = 'active' AND approved_at IS NOT NULL "
            "AND approved_by_account_id IS NOT NULL) OR state <> 'active'",
            name="active_requires_approval",
        ),
        Index("ix_properties_state", "state"),
    )

    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    registered_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    approved_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PropertyHost(Base):
    __tablename__ = "property_hosts"
    __table_args__ = (
        CheckConstraint("hostname = lower(hostname)", name="lowercase_hostname"),
        CheckConstraint("hostname NOT LIKE '%*%'", name="no_wildcard_hostname"),
        CheckConstraint("hostname NOT LIKE '%/%'", name="hostname_only"),
        CheckConstraint(
            "length(hostname) <= 253 AND hostname ~ "
            r"'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]"
            r"([a-z0-9-]{0,61}[a-z0-9])?)+$'",
            name="dns_hostname_format",
        ),
        UniqueConstraint("hostname", name="uq_property_hosts_hostname"),
        UniqueConstraint(
            "property_id", "hostname", name="uq_property_hosts_property_hostname"
        ),
        Index("ix_property_hosts_property", "property_id"),
    )

    property_host_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.property_id", ondelete="RESTRICT"),
        nullable=False,
    )
    hostname: Mapped[str] = mapped_column(String(253), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    registered_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )

    @validates("hostname")
    def normalize_hostname(self, _: str, value: str) -> str:
        hostname = value.rstrip(".").casefold()
        if not _HOST_PATTERN.fullmatch(hostname):
            raise ValueError("property host must be an exact DNS hostname")
        return hostname


class AccountPropertyAssignment(Base):
    __tablename__ = "account_property_assignments"
    __table_args__ = (
        CheckConstraint(
            "(state = 'active' AND revoked_at IS NULL) OR "
            "(state = 'revoked' AND revoked_at IS NOT NULL)",
            name="revocation_state_consistent",
        ),
        CheckConstraint("state IN ('active', 'revoked')", name="valid_state"),
        Index("ix_assignments_property_state", "property_id", "state"),
        Index("ix_assignments_granted_by", "granted_by_account_id"),
    )

    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.property_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active"
    )
    granted_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_by_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def validate_audit_metadata(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict) or len(value) > 30:
        raise ValueError("audit metadata must be an object with at most 30 fields")

    def inspect(item: Any, depth: int = 0) -> None:
        if depth > 4:
            raise ValueError("audit metadata nesting exceeds four levels")
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str) or len(key) > 60:
                    raise ValueError("audit metadata keys must be short strings")
                normalized_key = key.casefold().replace("-", "_")
                if any(term in normalized_key for term in _FORBIDDEN_AUDIT_KEYS):
                    raise ValueError("audit metadata contains a forbidden field")
                inspect(child, depth + 1)
        elif isinstance(item, list):
            if len(item) > 50:
                raise ValueError("audit metadata lists may contain at most 50 values")
            for child in item:
                inspect(child, depth + 1)
        elif isinstance(item, str):
            if len(item) > 500:
                raise ValueError("audit metadata strings are limited to 500 characters")
        elif item is not None and not isinstance(item, (bool, int, float)):
            raise ValueError("audit metadata values must be JSON-compatible scalars")

    inspect(value)
    try:
        encoded = json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
    except (TypeError, ValueError) as exc:
        raise ValueError("audit metadata must contain finite JSON values") from exc
    if len(encoded) > 4096:
        raise ValueError("audit metadata exceeds 4096 bytes")
    return value


class SecurityAuditEvent(Base):
    __tablename__ = "security_audit_events"
    __table_args__ = (
        CheckConstraint(
            "length(event_type) BETWEEN 1 AND 80", name="event_type_length"
        ),
        CheckConstraint("length(outcome) BETWEEN 1 AND 32", name="outcome_length"),
        CheckConstraint(
            "jsonb_typeof(metadata_json) = 'object' "
            "AND octet_length(metadata_json::text) <= 4096",
            name="metadata_object_and_size",
        ),
        Index("ix_security_events_occurred_at", "occurred_at"),
        Index("ix_security_events_actor_time", "actor_account_id", "occurred_at"),
        Index("ix_security_events_property_time", "property_id", "occurred_at"),
        Index("ix_security_events_type_time", "event_type", "occurred_at"),
    )

    event_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    target_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
    )
    property_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.property_id", ondelete="RESTRICT"),
    )
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )

    @validates("metadata_json")
    def sanitize_metadata(self, _: str, value: dict[str, Any]) -> dict[str, Any]:
        return validate_audit_metadata(value)


class AuditRun(Base):
    __tablename__ = "audit_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','completed','partial','failed','interrupted')",
            name="valid_status",
        ),
        CheckConstraint(
            "octet_length(report_json::text) <= 25000000", name="bounded_report"
        ),
        CheckConstraint(
            "run_kind IN ('website','audit','research_batch')", name="valid_run_kind"
        ),
        Index("ix_audit_runs_parent", "parent_run_id", "created_at"),
        Index(
            "ix_audit_runs_history",
            "property_id",
            "parent_run_id",
            "run_kind",
            "created_at",
        ),
        Index("ix_audit_runs_property_created", "property_id", "created_at", "run_id"),
    )

    run_kind: Mapped[str] = mapped_column(
        String(24), nullable=False, default="audit", server_default="audit"
    )
    parent_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("audit_runs.run_id", ondelete="RESTRICT")
    )
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    property_id: Mapped[UUID] = mapped_column(
        ForeignKey("properties.property_id", ondelete="RESTRICT"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("accounts.account_id", ondelete="RESTRICT"), nullable=False
    )
    requested_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(500))
    report_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql")
    )


class BootstrapState(Base):
    __tablename__ = "bootstrap_state"
    __table_args__ = (
        CheckConstraint("singleton_id = 1", name="single_row_only"),
        CheckConstraint(
            "(initialized_at IS NULL AND initial_admin_account_id IS NULL) OR "
            "(initialized_at IS NOT NULL AND initial_admin_account_id IS NOT NULL)",
            name="initialization_pair_consistent",
        ),
    )

    singleton_id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    initialized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    initial_admin_account_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.account_id", ondelete="RESTRICT"),
        unique=True,
    )


class SearchConsoleDaily(Base):
    __tablename__ = "search_console_daily"
    __table_args__ = (
        CheckConstraint("clicks >= 0 AND impressions >= clicks", name="valid_counts"),
        CheckConstraint("average_position >= 1 AND average_position < 'Infinity'::float8", name="valid_position"),
    )

    property_id: Mapped[UUID] = mapped_column(ForeignKey("properties.property_id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    row_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    page_url: Mapped[str] = mapped_column(String(2048))
    query: Mapped[str] = mapped_column(String(500))
    clicks: Mapped[int] = mapped_column(Integer)
    impressions: Mapped[int] = mapped_column(Integer)
    average_position: Mapped[float] = mapped_column(Float)
    country: Mapped[str | None] = mapped_column(String(32))
    device: Mapped[str | None] = mapped_column(String(32))
    ctr: Mapped[float | None] = mapped_column(Float)


class SearchConsoleSync(Base):
    __tablename__ = "search_console_sync"

    property_id: Mapped[UUID] = mapped_column(ForeignKey("properties.property_id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    site: Mapped[str] = mapped_column(String(2048))
    count: Mapped[int] = mapped_column(Integer)
    excluded: Mapped[int] = mapped_column(Integer)
    limited: Mapped[bool] = mapped_column(Boolean)
