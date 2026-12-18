"""Immutable, version-bound analytical verification decisions."""

from alembic import op

revision = "0010_verification"
down_revision = "0009_analytical_evidence"
branch_labels = depends_on = None


def upgrade():
    op.execute("""create table sg_verification(
    tenant uuid, property uuid, workflow uuid, rev smallint,
    objective uuid not null, plan_digest text not null, verified_at timestamptz not null,
    digest text not null check(digest ~ '^[0-9a-f]{64}$'),
    decision jsonb not null check(jsonb_typeof(decision)='object' and octet_length(decision::text)<=524288),
    primary key(tenant,property,workflow,rev),
    foreign key(tenant,property,workflow,rev) references sg_plan)""")
    op.execute(
        "create trigger sg_fixed before update or delete on sg_verification for each row execute function sg_immutable()"
    )


def downgrade():
    raise RuntimeError("verification history is not safely reversible")
