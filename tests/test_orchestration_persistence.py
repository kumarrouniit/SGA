"""Opt-in private PostgreSQL verification. Synthetic data exclusively."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from test_orchestration_controls import ACC, ACT, REV, setup, uid, updated

from sga.orchestration.persistence import Ledger, Rejected, balance, c, transition

CASES = json.loads(
    Path(__file__).with_name("fixtures").joinpath("persistence_v1.json").read_text()
)
ROOT = Path.cwd().parent
OUT = ROOT / "results"
PG = pytest.mark.skipif(
    os.getenv("SGA_G_PRIVATE") != "1", reason="requires private synthetic cluster"
)


def record(name, data):
    if os.getenv("SGA_G_PRIVATE") == "1":
        (OUT / (name + ".json")).write_text(json.dumps(data, indent=2, default=str))


def test_edges():
    observed = {}
    for key in CASES["edges"]:
        try:
            transition(*key.split(">"))
            observed[key] = True
        except Rejected:
            observed[key] = False
    record("edges", observed)
    # SGA-004 STATE_AND_CONTRACTS mandates interpretation. Preserve frozen v1 erratum.
    assert observed == CASES["edges"] | {"created>planning": False}


def test_exact_balance():
    u = c.Usage(cost_micros=2**63 - 1)
    with pytest.raises(ValueError):
        c.Usage(cost_micros=2**63)
    assert c.Usage().cost_micros == 0
    row = {
        "phase": "partial",
        "actual": c.Usage(cost_micros=31).model_dump(),
        "ceiling": u.model_dump(),
    }
    data = balance(u.model_dump(), [row, row])["cost_micros"]
    assert data["remaining"] == -(2**63 - 1) and data["consumed"] == 62


def connect():
    assert ROOT.parent == Path("/private/tmp") and ROOT.name.startswith("SGA005G-")
    assert (
        os.environ["PGHOST"] == str(ROOT / "socket")
        and ROOT.stat().st_mode & 0o077 == 0
    )
    url = f"postgresql+psycopg://synthetic@/sga_test_g?host={ROOT}/socket&port=59591"
    assert os.environ["SGA_TEST_DATABASE_URL"] == url
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def verify(conn, _):
        with conn.cursor() as cur:
            cur.execute(
                "select current_database(),current_setting('data_directory'),inet_server_addr(),current_setting('listen_addresses'),current_setting('transaction_isolation')"
            )
            assert cur.fetchone() == (
                "sga_test_g",
                str(ROOT / "data"),
                None,
                "",
                "read committed",
            )
        conn.rollback()

    return engine


@pytest.fixture(scope="module")
def pg():
    engine = connect()
    with engine.begin() as db:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = db
        command.upgrade(cfg, "0007_search_segments")
        db.execute(
            text(
                "insert into properties(property_id,display_name,state) values(:i,'fixture','pending')"
            ),
            {"i": uuid4()},
        )
        command.upgrade(cfg, "0008_orchestration")
        assert (
            db.scalar(
                text("select count(*) from properties where display_name='fixture'")
            )
            == 1
        )
        assert (
            db.scalar(text("select version_num from alembic_version"))
            == "0008_orchestration"
        )
        with pytest.raises(RuntimeError, match="not safely reversible"):
            command.downgrade(cfg, "0007_search_segments")
        command.upgrade(cfg, "0009_analytical_evidence")
        assert db.scalar(text("select version_num from alembic_version")) == "0009_analytical_evidence"
        command.upgrade(cfg, "head")
        assert db.scalar(text("select version_num from alembic_version")) == "0010_verification"
    yield engine
    engine.dispose()


def build(db, i, j=0, case="valid", rev=1):
    a, bindings, clock, *_ = setup("linksource", case)
    scope = updated(a._budget.scope, tenant=uid(10000 + i))
    workflow = uid(200 + j)
    b = updated(a._budget, scope=scope, workflow_id=workflow)
    old = bindings[0].request
    r = updated(
        old,
        scope=scope,
        workflow=workflow,
        nonce=uid(300 + j + rev * 20),
        revision=rev,
        plan_digest=str(rev) * 64,
        evidence=tuple(updated(e, scope=scope) for e in old.evidence),
    )
    q = updated(next(iter(a._quotes.values())), scope=scope, operation=r.digest)
    ledger = Ledger(
        db,
        principals={h: updated(x, scope=scope) for h, x in a._people.items()},
        clock=lambda: clock[0],
        policy=a._policy,
        budget=b,
        bindings=[updated(bindings[0], request=r)],
        quotes=[q],
        tenant_limit=r.ceiling,
        provider_limit=r.ceiling,
        property_limit=r.ceiling,
    )
    return ledger, r, clock


def seed(l, r, new=False):
    l.apply(ACT, r, "create", original=uid(1), normalized=uid(2))
    if new:
        return
    l.apply(ACT, r, "move", version=1, target="interpreting")
    l.apply(ACT, r, "move", version=2, target="planning")
    l.apply(ACT, r, "plan", version=3, plan_id=uid(3), items=[r], edges=[])


def play(l, r, clock, steps):
    epoch = 0
    worker = uid(11)
    outcome = "created"
    for action in steps.split():

        def call(name, handle=ACT, request=r, **kw):
            return l.apply(handle, request, name, **kw)

        if action in ("wait", "expire"):
            clock[0] += timedelta(seconds=16 if action == "wait" else 301)
        elif action in ("grant", "deny", "revoke", "invalidate"):
            outcome = call(action, REV)
        elif action in ("claim", "replace"):
            worker = uid(12 if action == "replace" else 11)
            epoch = call("claim", worker=worker)
            outcome = "claimed" if epoch == 1 else "replaced"
        elif action in ("possible", "beat", "stale"):
            outcome = call(
                "beat" if action == "beat" else "possible",
                worker=uid(11) if action == "stale" else worker,
                fence=1 if action == "stale" else epoch,
            )
        elif action in ("partial", "settle", "lower", "over", "fake"):
            amount = {"partial": 25, "lower": 10, "over": 85}.get(action, 60)
            outcome = call(
                "partial" if action == "partial" else "settle",
                ACT if action == "fake" else ACC,
                actual=c.Usage(cost_micros=amount),
                receipt=uuid4(),
            )
        elif action in ("unknown", "release"):
            outcome = call(action, ACC)
        elif action in ("checkpoint", "corrupt"):
            data = call("checkpoint")
            if action == "corrupt":
                data["schema"] = 2
            outcome = call("restore", payload=data)
        elif action in ("foreign", "tenant", "changed", "wrongactor"):
            x = (
                updated(r, params="f" * 64)
                if action == "changed"
                else r
                if action == "wrongactor"
                else updated(
                    r,
                    scope=updated(
                        r.scope,
                        **{"property" if action == "foreign" else "tenant": uid(500)},
                    ),
                )
            )
            outcome = call(
                "claim", ACC if action == "wrongactor" else ACT, x, worker=worker
            )
        elif action != "new":
            outcome = call(action)
    return outcome


@PG
def test_postgres_cases(pg):
    seen = {}
    for i, steps in enumerate(CASES["postgres"]):
        l, r, clock = build(pg, i)
        seed(l, r, steps == "new")
        try:
            seen[steps] = play(l, r, clock, steps)
        except Rejected:
            seen[steps] = "reject"
        record("postgres", seen)
    assert seen == CASES["postgres"]


def child(i, j, steps, point, gate, slot):
    import time

    db = connect()
    l, r, clock = build(db, i, j)

    @event.listens_for(db, "after_cursor_execute")
    def interrupt(conn, cursor, stmt, params, context, many):
        if (
            point == "audit"
            and stmt.startswith("insert into sg_event")
            or point == "receipt"
            and stmt.startswith("insert into sg_receipt")
            or point == "cancel"
            and stmt.startswith("update sg_flow set cancelled")
            or point == "reservation"
            and stmt.startswith("update sg_op set review='consumed'")
        ):
            os._exit(73)

    if gate != "-":
        (OUT / (gate + slot)).touch()
        for _ in range(2000):
            if (OUT / (gate + "0")).exists() and (OUT / (gate + "1")).exists():
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("barrier")
    try:
        outcome = play(l, r, clock, steps)
    except Rejected as e:
        outcome = str(e)
    if point == "commit":
        os._exit(74)
    print(outcome)


def spawn(i, steps, j=0, point="-", gate="-", slot="0"):
    return subprocess.Popen(
        [sys.executable, "-B", __file__, str(i), str(j), steps, point, gate, slot],
        stdout=subprocess.PIPE,
        text=True,
    )


def finish(proc, code=0):
    output, _ = proc.communicate(timeout=50)
    assert proc.returncode == code
    return output.strip()


def rows(db, i):
    with db.begin() as cx:
        return [
            dict(x)
            for x in cx.execute(
                text("""select workflow,phase,review,fence,actual->>'cost_micros' as spent,
          ceiling->>'cost_micros' as maximum,reservation is not null as held
          from sg_op where tenant=:i order by workflow"""),
                {"i": uid(10000 + i)},
            ).mappings()
        ]


def ready(db, i, steps="prepare grant", j=0):
    l, r, t = build(db, i, j)
    seed(l, r)
    play(l, r, t, steps)
    return l, r, t


@PG
def test_independent_processes(pg):
    evidence = {}
    for i, pair in [
        (500, ("reserve", "reserve")),
        (501, ("reserve", "reserve")),
        (502, ("claim", "cancel")),
        (503, ("claim", "claim")),
    ]:
        ready(pg, i, "prepare grant" if i < 502 else "prepare grant reserve")
        if i == 501:
            ready(pg, i, j=1)
        gate = str(uuid4())
        children = [
            spawn(i, s, int(i == 501 and n == 1), gate=gate, slot=str(n))
            for n, s in enumerate(pair)
        ]
        outcomes = [finish(p) for p in children]
        state = rows(pg, i)
        evidence[i] = {"pair": pair, "outcomes": outcomes, "state": state}
        record("processes", evidence)
        if i < 502:
            assert sorted(outcomes) == sorted(
                ["intent", "capacity" if i == 501 else "replay"]
            )
            assert sum(x["held"] for x in state) == 1
        elif i == 502:
            assert outcomes[1] == "cancelled" and state[0]["phase"] == "released"
        else:
            assert outcomes.count("claimed") == 1 and state[0]["fence"] == 1


@PG
def test_process_death(pg):
    log = {}
    for i, (pre, steps, point, expected) in enumerate(
        [
            ("", "reserve", "reservation", "prepared"),
            ("", "reserve", "audit", "prepared"),
            ("", "reserve", "commit", "intent"),
            (" reserve", "claim", "commit", "claimed"),
            (" reserve", "claim possible", "commit", "possible"),
            (" reserve", "claim possible unknown", "commit", "unresolved"),
            (" reserve claim possible", "settle", "receipt", "possible"),
            (" reserve claim possible unknown", "settle", "receipt", "unresolved"),
            (" reserve claim possible", "cancel", "cancel", "possible"),
        ],
        600,
    ):
        ready(pg, i, "prepare grant" + pre)
        code = 74 if point == "commit" else 73
        finish(spawn(i, steps, point=point), code)
        state = rows(pg, i)[0]
        log[i] = {"point": point, "steps": steps, "exit": code, "after": state}
        record("crash", log)
        assert state["phase"] == expected
        if expected == "prepared":
            assert not state["held"] and state["review"] == "granted"
            assert finish(spawn(i, "reserve")) == "intent"
        else:
            assert state["held"] and state["review"] == "consumed"
            assert finish(spawn(i, "reserve")) == "replay"
        if expected in ("possible", "unresolved"):
            assert finish(spawn(i, "recover")) == "unresolved"
            assert finish(spawn(i, "settle")) == "consumed"
            assert finish(spawn(i, "settle")) == "replay"
            assert rows(pg, i)[0]["spent"] == "60"
            log[i]["after_restart"] = rows(pg, i)[0]
        if expected == "claimed":
            assert finish(spawn(i, "wait replace")) == "replaced"
            assert finish(spawn(i, "wait stale")) == "conflict"
        record("crash", log)


@PG
def test_schema_and_history(pg):
    l, r, _clock = ready(pg, 700)
    l2, r2, _ = build(pg, 700, rev=2)
    with pg.begin() as db:
        version = db.scalar(
            text("select version from sg_flow where tenant=:t"), {"t": r.scope.tenant}
        )
    with pytest.raises(Rejected):
        l2.apply(
            ACT, r2, "plan", items=[r2], edges=[], version=version - 1, plan_id=uid(4)
        )
    l2.apply(ACT, r2, "plan", items=[r2], edges=[], version=version, plan_id=uid(4))
    with pytest.raises(Rejected):
        l.apply(ACT, r, "reserve")
    with pg.begin() as db:
        params = {"t": r.scope.tenant, "foreign": uid(900)}
        assert (
            db.scalar(text("select count(*) from sg_plan where tenant=:t"), params) == 2
        )
        failures = {}
        for sql, code in [
            ("insert into sg_plan select * from sg_plan where tenant=:t", "23505"),
            ("update sg_plan set rev=3 where tenant=:t", "P0001"),
            ("update sg_flow set status='invented' where tenant=:t", "23514"),
            ("update sg_op set ceiling='{}' where tenant=:t", "23514"),
            (
                "update sg_tenant set ceiling=jsonb_set(ceiling,'{cost_micros}','9223372036854775808') where tenant=:t",
                "23514",
            ),
            (
                "insert into sg_edge select tenant,property,workflow,rev,task,:foreign from sg_task where tenant=:t",
                "23503",
            ),
            (
                "insert into sg_task select tenant,:foreign,workflow,rev,task,capability,edition,evidence,deadline,retries,status from sg_task where tenant=:t",
                "23503",
            ),
            (
                "insert into sg_receipt select :foreign,property,workflow,nonce,:foreign,actual,true,issued from sg_op where tenant=:t",
                "23503",
            ),
        ]:
            with pytest.raises(DBAPIError) as exc, db.begin_nested():
                db.execute(text(sql), params)
            assert exc.value.orig.sqlstate == code
            failures[sql] = code
        record("constraints", failures)
    with pg.begin() as first, pg.begin() as second:
        stmt = text("select tenant from sg_tenant where tenant=:t for update nowait")
        first.execute(stmt, params)
        with pytest.raises(DBAPIError) as exc, second.begin_nested():
            second.execute(stmt, params)
        assert exc.value.orig.sqlstate == "55P03"


@PG
def test_serialization_conflict(pg):
    l, r, _ = ready(pg, 701)
    with pg.connect().execution_options(isolation_level="REPEATABLE READ") as one:
        args = {"t": r.scope.tenant}
        one.execute(text("select * from sg_tenant where tenant=:t"), args)
        l.apply(ACT, r, "reserve")
        with pytest.raises(DBAPIError) as exc:
            one.execute(
                text("select * from sg_tenant where tenant=:t for update"), args
            )
        assert exc.value.orig.sqlstate == "40001"
        one.rollback()
    assert rows(pg, 701)[0]["phase"] == "intent"


@PG
def test_audit_finance(pg):
    log = {}
    for i, post in enumerate(["partial", "over", "unknown", "settle"], 800):
        _l, r, _t = ready(pg, i, "prepare grant reserve claim possible " + post)
        with pg.begin() as db:
            args = {"t": r.scope.tenant}
            events = db.execute(
                text("select kind,tx from sg_event where tenant=:t order by seq"), args
            ).all()
            txs = {
                tx
                for kind, tx in events
                if kind
                in ("reserved", "approval_consumed", "authorized_simulation", "intent")
            }
            assert len(txs) == 1
            row = (
                db.execute(text("select * from sg_op where tenant=:t"), args)
                .mappings()
                .one()
            )
            assert row["decision"]["dispatchable"] is False
            cost = balance(row["ceiling"], [row])["cost_micros"]
            assert (cost["consumed"], cost["unresolved"], cost["remaining"]) == [
                (25, 46, 0),
                (85, 0, -14),
                (0, 71, 0),
                (60, 0, 11),
            ][i - 800]
            log[post] = {"events": [list(x) for x in events], "cost": cost}
    record("finance", log)


if __name__ == "__main__":
    child(int(sys.argv[1]), int(sys.argv[2]), *sys.argv[3:])


@PG
def test_dependencies_and_scope(pg):
    l, r, t = build(pg, 900)
    b = l._policy
    x = updated(r, task=uid(956), nonce=uid(957))
    b._bindings[x.nonce] = updated(b._bindings[r.nonce], request=x)
    b._quotes[uid(958)] = updated(
        next(iter(b._quotes.values())), id=uid(958), operation=x.digest
    )
    seed(l, r, True)
    l.apply(ACT, r, "move", version=1, target="interpreting")
    l.apply(ACT, r, "move", version=2, target="planning")
    for edges in [
        [(r.task, uid(980))],
        [(x.task, r.task)],
        [(r.task, x.task), (x.task, r.task)],
    ]:
        with pytest.raises(Rejected):
            l.apply(
                ACT, r, "plan", items=[r, x], edges=edges, version=3, plan_id=uid(4)
            )
    l.apply(
        ACT,
        r,
        "plan",
        items=[r, x],
        edges=[(r.task, x.task)],
        version=3,
        plan_id=uid(4),
    )
    play(l, x, t, "prepare grant")
    with pytest.raises(Rejected, match="dependency"):
        l.apply(ACT, x, "reserve")
    play(l, r, t, "prepare grant reserve")
    snap = l.apply(ACT, r, "checkpoint")
    for field in (
        "tenant",
        "property",
        "workflow",
        "plan",
        "tasks",
        "operations",
        "version",
        "schema",
    ):
        with pytest.raises(Rejected):
            l.apply(ACT, r, "restore", payload=snap | {field: None})
    assert len(snap["tasks"]) == 2 and sum(x["held"] for x in rows(pg, 900)) == 1
    assert l.apply(ACT, x, "cancel") == "cancelled"
    with pytest.raises(Rejected):
        l.apply(ACT, r, "restore", payload=snap)


@PG
def test_reference_and_limits(pg):
    outcomes = {}
    for i, case in enumerate(
        (
            "anonymous",
            "permission",
            "explicit",
            "future",
            "unknown_cost",
            "untrusted",
            "quantity",
            "stale_quote",
            "adapter",
            "depth",
            "zero",
            "valid",
        ),
        950,
    ):
        a, bindings, *_ = setup("linksource", case)
        ref = bindings[0].request
        decision = a.evaluate(ACT, ref, quote_id=uid(40), reserve=True)
        if decision.reason == "approval":
            a.review(REV, ref, "granted")
            decision = a.evaluate(ACT, ref, quote_id=uid(40), reserve=True)
        l, r, t = build(pg, i, case=case)
        try:
            seed(l, r)
            play(l, r, t, "prepare grant reserve")
            allowed = True
        except Rejected:
            allowed = False
        outcomes[case] = [decision.reason, allowed]
        record("reference", outcomes)
        assert allowed == (decision.reason == "allowed") == (case == "valid")
    ready(pg, 970, "prepare grant reserve claim possible over")
    l, r, t = ready(pg, 970, j=1)
    with pytest.raises(Rejected, match="overrun"):
        l.apply(ACT, r, "reserve")
    l, r, t = ready(pg, 971, "prepare grant reserve")
    l._policy.revoke_session(REV)
    with pytest.raises(Rejected, match="authority"):
        l.apply(ACT, r, "claim", worker=uid(8))
    l, r, t = ready(pg, 972, "prepare grant reserve")
    l.apply(REV, r, "invalidate")
    with pytest.raises(Rejected):
        l.apply(ACT, r, "claim", worker=uid(8))


@PG
def test_restart_checkpoint(pg):
    l, r, _t = ready(pg, 980, "prepare grant reserve claim possible unknown")
    snap = l.apply(ACT, r, "checkpoint")
    l, r, _t = build(pg, 980)
    assert l.apply(ACT, r, "restore", payload=snap) == "checked"
    assert rows(pg, 980)[0]["phase"] == "unresolved"
