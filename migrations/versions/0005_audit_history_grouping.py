"""Index audit type and parentage without changing stored reports."""

import base64
import json
import zlib
from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "0005_audit_history_grouping"
down_revision = "0004_durable_audit_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "audit_runs",
        sa.Column("run_kind", sa.String(24), nullable=False, server_default="audit"),
    )
    op.add_column("audit_runs", sa.Column("parent_run_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_audit_runs_parent",
        "audit_runs",
        "audit_runs",
        ["parent_run_id"],
        ["run_id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "valid_run_kind",
        "audit_runs",
        "run_kind IN ('website','audit','research_batch')",
    )
    op.create_index(
        "ix_audit_runs_parent", "audit_runs", ["parent_run_id", "created_at"]
    )
    op.create_index(
        "ix_audit_runs_history",
        "audit_runs",
        ["property_id", "parent_run_id", "run_kind", "created_at"],
    )
    connection = op.get_bind()
    records = connection.execute(
        sa.text("SELECT run_id, property_id FROM audit_runs")
    ).all()
    properties = {str(r[0]): r[1] for r in records}
    for run_id, property_id in records:
        report = connection.execute(
            sa.text("SELECT report_json FROM audit_runs WHERE run_id=:id"),
            {"id": run_id},
        ).scalar()
        if not report:
            continue
        if report.get("sga_storage_encoding") == "zlib-base64-v1":
            decoder = zlib.decompressobj()
            raw = decoder.decompress(
                base64.b64decode(report["data"], validate=True), 250_000_001
            )
            if len(raw) > 250_000_000 or not decoder.eof or decoder.unused_data:
                raise RuntimeError(
                    "Invalid compressed audit; grouping migration aborted"
                )
            report = json.loads(raw)
        kind = "website" if report.get("full_site") else "audit"
        parent = None
        # Research-only descendants are supporting reports. Full retries retain
        # their own top-level entry even when they reference an older audit.
        source = report.get("source_run_id")
        if (
            source
            and report.get("research")
            and not report.get("keywords")
            and properties.get(str(source)) == property_id
        ):
            parent = UUID(str(source))
            if parent != run_id:
                kind = "research_batch"
            else:
                parent = None
        connection.execute(
            sa.text(
                "UPDATE audit_runs SET run_kind=:kind,parent_run_id=:parent WHERE run_id=:id"
            ),
            {"kind": kind, "parent": parent, "id": run_id},
        )


def downgrade():
    raise RuntimeError(
        "History grouping is not safely reversible; use a reviewed forward migration"
    )
