"""One immutable analysis per exact fenced operation. No source payload store."""

from alembic import op

revision = "0009_analytical_evidence"
down_revision = "0008_orchestration"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE sg_analysis(
      tenant uuid, property uuid, workflow uuid, nonce uuid, fence bigint not null,
      digest text not null check(digest ~ '^[a-f0-9]{64}$'),
      artifact jsonb not null check(jsonb_typeof(artifact)='object' and octet_length(artifact::text)<=1048576),
      primary key(tenant,property,workflow,nonce),
      foreign key(tenant,property,workflow,nonce,fence) references sg_attempt,
      check(coalesce((artifact->>'workflow')::uuid=workflow and (artifact->>'operation')::uuid=nonce
        and (artifact->'scope'->>'property')::uuid=property and (artifact->'scope'->>'tenant')::uuid=tenant
        and (artifact->>'fence')::bigint=fence,false)))""")
    op.execute(
        "CREATE TRIGGER sg_fixed BEFORE UPDATE OR DELETE ON sg_analysis FOR EACH ROW EXECUTE FUNCTION sg_immutable()"
    )


def downgrade():
    raise RuntimeError("analysis history is not safely reversible")
