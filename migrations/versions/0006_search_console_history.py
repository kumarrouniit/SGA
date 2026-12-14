"""Store daily property-scoped Search Console observations."""

import sqlalchemy as sa
from alembic import op

revision = "0006_search_console_history"
down_revision = "0005_audit_history_grouping"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "search_console_daily",
        sa.Column(
            "property_id",
            sa.Uuid(),
            sa.ForeignKey("properties.property_id"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("row_key", sa.String(64), primary_key=True),
        sa.Column("page_url", sa.String(2048), nullable=False),
        sa.Column("query", sa.String(500), nullable=False),
        sa.Column("clicks", sa.Integer(), nullable=False),
        sa.Column("impressions", sa.Integer(), nullable=False),
        sa.Column("average_position", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "clicks >= 0 AND impressions >= clicks", name="valid_counts"
        ),
        sa.CheckConstraint(
            "average_position >= 1 AND average_position < 'Infinity'::float8",
            name="valid_position",
        ),
    )


def downgrade():
    raise RuntimeError(
        "Search Console history is not safely reversible; use a reviewed forward migration"
    )
