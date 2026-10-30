"""Fix the PostgreSQL DNS hostname check constraint.

Revision ID: 0003_fix_property_hostname
Revises: 0002_auth_sessions_limits
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_fix_property_hostname"
down_revision: str | None = "0002_auth_sessions_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_property_hosts_ck_property_hosts_dns_hostname_format"),
        "property_hosts",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_property_hosts_dns_hostname_format"),
        "property_hosts",
        "length(hostname) <= 253 AND hostname ~ "
        "'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Hostname constraint repair is not safely reversible; use a reviewed forward migration"
    )
