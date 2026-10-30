"""Add CSRF-bound sessions, password-reset state, and login throttling.

Revision ID: 0002_auth_sessions_limits
Revises: 0001_initial_identity
Create Date: 2026-10-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_auth_sessions_limits"
down_revision: str | None = "0001_initial_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GLOBAL_BUCKET_KEY = "f1b0b8208b3b73a68a5a0b4981df03cc06b4477ee51be0339c27c5c8d66d6d54"


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "password_reset_required",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "sessions",
        sa.Column("csrf_digest", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE sessions SET csrf_digest = repeat('0', 64) WHERE csrf_digest IS NULL"
    )
    op.alter_column("sessions", "csrf_digest", nullable=False)
    op.create_check_constraint(
        "csrf_digest_sha256_hex",
        "sessions",
        "csrf_digest ~ '^[0-9a-f]{64}$'",
    )
    op.create_table(
        "login_rate_limits",
        sa.Column("bucket_key", sa.String(length=64), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="nonnegative_attempt_count",
        ),
        sa.CheckConstraint(
            "failure_count >= 0",
            name="nonnegative_failure_count",
        ),
        sa.PrimaryKeyConstraint("bucket_key", name="pk_login_rate_limits"),
    )
    op.create_index(
        "ix_login_rate_limits_updated_at",
        "login_rate_limits",
        ["updated_at"],
    )
    op.execute(
        sa.text(
            "INSERT INTO login_rate_limits "
            "(bucket_key, window_started_at, attempt_count, failure_count) "
            "VALUES (:key, now(), 0, 0)"
        ).bindparams(key=GLOBAL_BUCKET_KEY)
    )


def downgrade() -> None:
    raise RuntimeError(
        "authentication state is not safely reversible; use a reviewed forward migration"
    )
