"""Persist property-scoped audit runs and completed reports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_durable_audit_runs"
down_revision = "0003_fix_property_hostname"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_runs",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "property_id",
            sa.Uuid(),
            sa.ForeignKey("properties.property_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.account_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("requested_url", sa.String(2048), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String(500)),
        sa.Column("report_json", postgresql.JSONB()),
        sa.CheckConstraint(
            "status IN ('running','completed','partial','failed','interrupted')",
            name="valid_status",
        ),
        sa.CheckConstraint(
            "octet_length(report_json::text) <= 25000000", name="bounded_report"
        ),
    )
    op.create_index(
        "ix_audit_runs_property_created",
        "audit_runs",
        ["property_id", "created_at", "run_id"],
    )


def downgrade():
    raise RuntimeError(
        "Audit history is not safely reversible; use a reviewed forward migration"
    )
