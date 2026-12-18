"""Additive synthetic control ledger. Refuse destructive rollback."""

from alembic import op

revision = "0008_orchestration"
down_revision = "0007_search_segments"
branch_labels = depends_on = None

S = "tenant uuid not null, property uuid not null, workflow uuid not null"
K = "tenant,property,workflow"
R = K + ",rev"
T = R + ",task"
DIMS = [
    "tasks",
    "revisions",
    "steps",
    "concurrent",
    "wall_ms",
    "pages",
    "crawl_ms",
    "api_calls",
    "proposals",
    "tokens_in",
    "tokens_out",
    "cost_micros",
    "retries",
    "db_rows",
    "storage_bytes",
]


def upgrade():
    checks = " AND ".join(
        f"jsonb_typeof(v->'{k}')='number' AND (v->>'{k}') ~ '^[0-9]+$' AND (v->>'{k}')::numeric <= 9223372036854775807"
        for k in DIMS
    )
    op.execute(f"""CREATE FUNCTION sg_usage(v jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE
        AS $$ SELECT coalesce(v->>'currency'='USD' AND {checks},false) $$""")
    op.execute(
        """CREATE TABLE sg_tenant(tenant uuid primary key, ceiling jsonb not null check(sg_usage(ceiling)), last_at timestamptz not null)"""
    )
    op.execute("""CREATE TABLE sg_property(tenant uuid references sg_tenant, property uuid,
        ceiling jsonb not null check(sg_usage(ceiling)),primary key(tenant,property))""")
    op.execute("""CREATE TABLE sg_provider(tenant uuid references sg_tenant, provider text,
        ceiling jsonb not null check(sg_usage(ceiling)),primary key(tenant,provider))""")
    op.execute(f"""CREATE TABLE sg_flow({S}, primary key({K}),
        foreign key(tenant,property) references sg_property, actor uuid not null,
        original uuid not null, normalized uuid not null, scope_hash text not null,
        ceiling jsonb not null check(sg_usage(ceiling)), deadline timestamptz not null,
        status text not null check(status in ('created','interpreting','planning','awaiting_clarification','awaiting_evidence','awaiting_approval','ready','running','verifying','blocked','failed','completed','partially_completed','cancelled')),
        rev smallint not null default 0 check(rev between 0 and 3),
        version bigint not null default 1 check(version>0), cancelled boolean not null default false,
        recovery text not null default 'none' check(recovery in ('none','inspect','reconcile','resolved')),
        created timestamptz not null, updated timestamptz not null)""")
    op.execute(f"""CREATE TABLE sg_plan({S},rev smallint check(rev between 1 and 3),primary key({R}),
        foreign key({K}) references sg_flow, plan uuid not null, digest text not null,
        registry text not null, policy text not null, created timestamptz not null,
        unique({K},digest))""")
    op.execute("""CREATE FUNCTION sg_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'immutable history'; END $$""")
    op.execute(f"""CREATE TABLE sg_task({S}, rev smallint, task uuid, primary key({T}),
        foreign key({R}) references sg_plan, capability text not null, edition text not null,
        evidence jsonb not null, deadline timestamptz not null, retries integer not null check(retries>=0),
        status text not null check(status in ('created','awaiting_approval','ready','running','completed','cancelled','failed')))""")
    op.execute(f"""CREATE TABLE sg_edge({S},rev smallint, task uuid, parent uuid,
        primary key({T},parent),foreign key({T}) references sg_task,
        foreign key({R},parent) references sg_task, check(task<>parent))""")
    op.execute(f"""CREATE TABLE sg_op({S}, rev smallint not null,task uuid not null,
        nonce uuid, primary key(tenant,property,nonce),unique({T}),unique({K},nonce),
        foreign key({T}) references sg_task, digest text not null,unique(tenant,property,digest),
        provider text not null,foreign key(tenant,provider) references sg_provider,
        binding jsonb not null, quote jsonb, approval uuid not null, unique(tenant,property,approval),
        review text not null check(review in ('requested','granted','denied','consumed','revoked','invalidated')),
        reviewer uuid, reviewer_session uuid, reviewed timestamptz, issued timestamptz not null, expires timestamptz not null check(expires>issued),
        ceiling jsonb not null check(sg_usage(ceiling)), actual jsonb not null check(sg_usage(actual)),
        reservation uuid unique, decision jsonb, fence bigint not null default 0 check(fence>=0),
        phase text not null check(phase in ('prepared','intent','claimed','possible','unresolved','partial','released','consumed','overrun')),
        check((phase='prepared')=(reservation is null)),check((decision is null)=(reservation is null)),
        check(reservation is null or (review in ('consumed','revoked','invalidated') and reviewer is not null and coalesce(decision->>'dispatchable'='false' and decision->'operation'=binding and (decision->>'approval')::uuid=approval and (decision->>'reservation')::uuid=reservation,false))),
        check(coalesce(binding->'ceiling'=ceiling and (binding->>'nonce')::uuid=nonce and (binding->>'task')::uuid=task
        and (binding->>'workflow')::uuid=workflow and (binding->'scope'->>'tenant')::uuid=tenant
        and (binding->'scope'->>'property')::uuid=property and (binding->>'revision')::integer=rev,false)))""")
    op.execute(f"""CREATE TABLE sg_attempt({S},nonce uuid,fence bigint check(fence>0),worker uuid not null,
        issued timestamptz not null,beat timestamptz not null,expires timestamptz not null check(expires>issued),
        state text not null check(state in ('active','expired','closed')), failure text,result uuid,
        primary key({K},nonce,fence),foreign key({K},nonce) references sg_op({K},nonce))""")
    op.execute(
        "CREATE UNIQUE INDEX sg_owner ON sg_attempt(tenant,property,nonce) WHERE state='active'"
    )
    op.execute(f"""CREATE TABLE sg_receipt({S},nonce uuid not null,receipt uuid,actual jsonb not null check(sg_usage(actual)),
        final boolean not null,observed timestamptz not null,primary key(tenant,property,receipt),
        foreign key({K},nonce) references sg_op({K},nonce))""")
    op.execute(f"""CREATE TABLE sg_event({S},seq bigint generated always as identity primary key,
        tx bigint not null default txid_current(), actor uuid not null,kind text not null,at timestamptz not null,
        nonce uuid, foreign key({K}) references sg_flow, foreign key({K},nonce) references sg_op({K},nonce))""")
    op.execute(f"""CREATE TABLE sg_checkpoint({S},rev smallint,version bigint,payload jsonb not null,
        created timestamptz not null,primary key({R},version),foreign key({R}) references sg_plan)""")
    for table in ("plan", "edge", "receipt", "checkpoint", "event"):
        op.execute(
            f"CREATE TRIGGER sg_fixed BEFORE UPDATE OR DELETE ON sg_{table} FOR EACH ROW EXECUTE FUNCTION sg_immutable()"
        )
    op.execute(f"CREATE INDEX sg_history ON sg_event({K},seq)")
    op.execute("CREATE INDEX sg_due ON sg_task(tenant,property,status,deadline)")


def downgrade():
    raise RuntimeError("orchestration history is not safely reversible")
