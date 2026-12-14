"""Segmented Search Console observations and atomic day checkpoints."""

import sqlalchemy as sa
from alembic import op

revision = "0007_search_segments"
down_revision = "0006_search_console_history"
branch_labels = None
depends_on = None


def upgrade():
    for key in ("country", "device"):
        op.add_column(
            "search_console_daily", sa.Column(key, sa.String(32), nullable=True)
        )
    op.add_column("search_console_daily", sa.Column("ctr", sa.Float(), nullable=True))
    op.create_table(
        "search_console_sync",
        sa.Column(
            "property_id",
            sa.Uuid(),
            sa.ForeignKey("properties.property_id"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("site", sa.String(2048), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("excluded", sa.Integer(), nullable=False),
        sa.Column("limited", sa.Boolean(), nullable=False),
    )


def downgrade():
    raise RuntimeError(
        "Segmented search history is not safely reversible. Preserve segmented search data with a forward migration."
    )
