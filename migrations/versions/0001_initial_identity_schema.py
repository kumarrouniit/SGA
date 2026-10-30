"""Create initial local account and property schema.

Revision ID: 0001_initial_identity
Revises:
Create Date: 2026-10-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_identity"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("role_name", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=160), nullable=False),
        sa.CheckConstraint(
            "role_name IN ('administrator', 'operator')",
            name="ck_roles_approved_role_names",
        ),
        sa.PrimaryKeyConstraint("role_name", name="pk_roles"),
    )
    op.create_table(
        "accounts",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("login_name", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "auth_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(login_name) BETWEEN 1 AND 128",
            name="ck_accounts_login_length",
        ),
        sa.CheckConstraint(
            "auth_version >= 1",
            name="ck_accounts_positive_auth_version",
        ),
        sa.PrimaryKeyConstraint("account_id", name="pk_accounts"),
        sa.UniqueConstraint("login_name", name="uq_accounts_login_name"),
    )
    op.create_table(
        "account_roles",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("role_name", sa.String(length=32), nullable=False),
        sa.Column("granted_by_account_id", sa.Uuid(), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.account_id"],
            name="fk_account_roles_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["granted_by_account_id"],
            ["accounts.account_id"],
            name="fk_account_roles_granted_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["role_name"],
            ["roles.role_name"],
            name="fk_account_roles_role_name_roles",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("account_id", "role_name", name="pk_account_roles"),
    )
    op.create_index(
        "ix_account_roles_granted_by",
        "account_roles",
        ["granted_by_account_id"],
    )
    op.create_table(
        "password_credentials",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column(
            "algorithm",
            sa.String(length=16),
            server_default="argon2id",
            nullable=False,
        ),
        sa.Column(
            "parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "password_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "algorithm = 'argon2id'",
            name="ck_password_credentials_argon2id_only",
        ),
        sa.CheckConstraint(
            "password_hash LIKE '$argon2id$%'",
            name="ck_password_credentials_hash_format",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(parameters) = 'object'",
            name="ck_password_credentials_parameters_object",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.account_id"],
            name="fk_password_credentials_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("account_id", name="pk_password_credentials"),
    )
    op.create_table(
        "sessions",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "issued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("auth_version_snapshot", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "token_digest ~ '^[0-9a-f]{64}$'",
            name="ck_sessions_token_digest_sha256_hex",
        ),
        sa.CheckConstraint(
            "expires_at > issued_at",
            name="ck_sessions_expiry_after_issue",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= issued_at",
            name="ck_sessions_revocation_after_issue",
        ),
        sa.CheckConstraint(
            "auth_version_snapshot >= 1",
            name="ck_sessions_positive_auth_version_snapshot",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.account_id"],
            name="fk_sessions_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("session_id", name="pk_sessions"),
        sa.UniqueConstraint("token_digest", name="uq_sessions_token_digest"),
    )
    op.create_index(
        "ix_sessions_account_expiry", "sessions", ["account_id", "expires_at"]
    )
    op.create_index("ix_sessions_expiry", "sessions", ["expires_at"])
    op.create_table(
        "properties",
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column(
            "state", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("registered_by_account_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by_account_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'active', 'disabled')",
            name="ck_properties_valid_state",
        ),
        sa.CheckConstraint(
            "(state = 'active' AND approved_at IS NOT NULL "
            "AND approved_by_account_id IS NOT NULL) OR state <> 'active'",
            name="ck_properties_active_requires_approval",
        ),
        sa.ForeignKeyConstraint(
            ["registered_by_account_id"],
            ["accounts.account_id"],
            name="fk_properties_registered_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_account_id"],
            ["accounts.account_id"],
            name="fk_properties_approved_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("property_id", name="pk_properties"),
    )
    op.create_index("ix_properties_state", "properties", ["state"])
    op.create_table(
        "property_hosts",
        sa.Column("property_host_id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("hostname", sa.String(length=253), nullable=False),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("registered_by_account_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "hostname = lower(hostname)",
            name="ck_property_hosts_lowercase_hostname",
        ),
        sa.CheckConstraint(
            "hostname NOT LIKE '%*%'",
            name="ck_property_hosts_no_wildcard_hostname",
        ),
        sa.CheckConstraint(
            "hostname NOT LIKE '%/%'",
            name="ck_property_hosts_hostname_only",
        ),
        sa.CheckConstraint(
            "length(hostname) <= 253 AND hostname ~ "
            r"'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]"
            r"([a-z0-9-]{0,61}[a-z0-9])?)*$'",
            name="ck_property_hosts_dns_hostname_format",
        ),
        sa.ForeignKeyConstraint(
            ["property_id"],
            ["properties.property_id"],
            name="fk_property_hosts_property_id_properties",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["registered_by_account_id"],
            ["accounts.account_id"],
            name="fk_property_hosts_registered_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("property_host_id", name="pk_property_hosts"),
        sa.UniqueConstraint("hostname", name="uq_property_hosts_hostname"),
        sa.UniqueConstraint(
            "property_id",
            "hostname",
            name="uq_property_hosts_property_hostname",
        ),
    )
    op.create_index("ix_property_hosts_property", "property_hosts", ["property_id"])
    op.create_table(
        "account_property_assignments",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column(
            "state", sa.String(length=16), server_default="active", nullable=False
        ),
        sa.Column("granted_by_account_id", sa.Uuid(), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_by_account_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(state = 'active' AND revoked_at IS NULL) OR "
            "(state = 'revoked' AND revoked_at IS NOT NULL)",
            name="ck_account_property_assignments_revocation_state_consistent",
        ),
        sa.CheckConstraint(
            "state IN ('active', 'revoked')",
            name="ck_account_property_assignments_valid_state",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.account_id"],
            name="fk_account_property_assignments_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["property_id"],
            ["properties.property_id"],
            name="fk_account_property_assignments_property_id_properties",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["granted_by_account_id"],
            ["accounts.account_id"],
            name="fk_account_property_assignments_granted_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_account_id"],
            ["accounts.account_id"],
            name="fk_account_property_assignments_revoked_by_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "account_id", "property_id", name="pk_account_property_assignments"
        ),
    )
    op.create_index(
        "ix_assignments_property_state",
        "account_property_assignments",
        ["property_id", "state"],
    )
    op.create_index(
        "ix_assignments_granted_by",
        "account_property_assignments",
        ["granted_by_account_id"],
    )
    op.create_table(
        "security_audit_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("actor_account_id", sa.Uuid(), nullable=True),
        sa.Column("target_account_id", sa.Uuid(), nullable=True),
        sa.Column("property_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(event_type) BETWEEN 1 AND 80",
            name="ck_security_audit_events_event_type_length",
        ),
        sa.CheckConstraint(
            "length(outcome) BETWEEN 1 AND 32",
            name="ck_security_audit_events_outcome_length",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(metadata_json) = 'object' "
            "AND octet_length(metadata_json::text) <= 4096",
            name="ck_security_audit_events_metadata_object_and_size",
        ),
        sa.ForeignKeyConstraint(
            ["actor_account_id"],
            ["accounts.account_id"],
            name="fk_security_audit_events_actor_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_account_id"],
            ["accounts.account_id"],
            name="fk_security_audit_events_target_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["property_id"],
            ["properties.property_id"],
            name="fk_security_audit_events_property_id_properties",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("event_id", name="pk_security_audit_events"),
    )
    op.create_index(
        "ix_security_events_occurred_at",
        "security_audit_events",
        ["occurred_at"],
    )
    op.create_index(
        "ix_security_events_actor_time",
        "security_audit_events",
        ["actor_account_id", "occurred_at"],
    )
    op.create_index(
        "ix_security_events_property_time",
        "security_audit_events",
        ["property_id", "occurred_at"],
    )
    op.create_index(
        "ix_security_events_type_time",
        "security_audit_events",
        ["event_type", "occurred_at"],
    )
    op.create_table(
        "bootstrap_state",
        sa.Column("singleton_id", sa.SmallInteger(), nullable=False),
        sa.Column("initialized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("initial_admin_account_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "singleton_id = 1",
            name="ck_bootstrap_state_single_row_only",
        ),
        sa.CheckConstraint(
            "(initialized_at IS NULL AND initial_admin_account_id IS NULL) OR "
            "(initialized_at IS NOT NULL AND initial_admin_account_id IS NOT NULL)",
            name="ck_bootstrap_state_initialization_pair_consistent",
        ),
        sa.ForeignKeyConstraint(
            ["initial_admin_account_id"],
            ["accounts.account_id"],
            name="fk_bootstrap_state_initial_admin_account_id_accounts",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("singleton_id", name="pk_bootstrap_state"),
        sa.UniqueConstraint(
            "initial_admin_account_id",
            name="uq_bootstrap_state_initial_admin_account_id",
        ),
    )
    op.bulk_insert(
        sa.table(
            "roles",
            sa.column("role_name", sa.String()),
            sa.column("description", sa.String()),
        ),
        [
            {
                "role_name": "administrator",
                "description": "Manages SGA accounts and properties",
            },
            {
                "role_name": "operator",
                "description": "Runs analysis for assigned properties",
            },
        ],
    )
    op.bulk_insert(
        sa.table(
            "bootstrap_state",
            sa.column("singleton_id", sa.SmallInteger()),
            sa.column("initialized_at", sa.DateTime(timezone=True)),
            sa.column("initial_admin_account_id", sa.Uuid()),
        ),
        [
            {
                "singleton_id": 1,
                "initialized_at": None,
                "initial_admin_account_id": None,
            }
        ],
    )


def downgrade() -> None:
    raise RuntimeError(
        "The initial identity schema is not safely reversible. Restore a verified "
        "backup or apply a reviewed forward migration instead."
    )
