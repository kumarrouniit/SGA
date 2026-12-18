"""Disposable database only, using the inherited connection guard."""

from datetime import timedelta

import pytest
from sqlalchemy import text
from test_offline_graph import (
    ACC,
    ACT,
    NOW,
    PG,
    REV,
    build,
    record,
    updated,
)
from test_offline_graph import (
    db as analytical_db,  # noqa: F401
)
from test_technical_audit import make_crawl, make_page

from sga.orchestration.adapters import Dataset
from sga.orchestration.evidence import Vault
from sga.orchestration.offline import compose
from sga.orchestration.persistence import Rejected
from sga.orchestration.verification_ledger import (
    Session,
    coordinate_verified,
    revise,
    verify,
)


@pytest.fixture(scope="module")
def db(analytical_db):  # noqa: F811
    return analytical_db


def session(engine, i, version=1):
    l, _b, run = build(engine, i)
    ctx = run.__closure__[run.__code__.co_freevars.index("ctx")].cell_contents
    ctx = updated(ctx, inventory=())
    shared = updated(ctx.budget.limit, tasks=1) if i == 716 else ctx.budget.limit
    page = make_page(title=None, declarations_available=version > 1)
    page.fetched_at = NOW - timedelta(hours=3 - version)
    crawl = make_crawl([page]).model_copy(update={"completed_at": page.fetched_at})
    v = Vault(
        ctx, Dataset(crawl=crawl).model_dump_json(exclude_computed_fields=True).encode()
    )
    query = "technical SEO title absence"
    ledger, batch, ctx = compose(
        engine,
        text=query,
        context=ctx,
        vault=v,
        principals=l._policy._people,
        actor=ACT,
        clock=lambda: NOW,
        policy=l._policy._policy,
        shared=shared,
        revision=version,
    )
    return Session(query, ctx, ledger, batch, v, ACT, ACC)


def complete(s):
    assert s.run().disposition == "approval_required"
    s.ledger.apply(REV, s.batch.items[0], "grant")
    assert s.run().disposition == "ready_for_verification"


@PG
def test_revise(db):
    s = session(db, 555)
    complete(s)
    nxt = session(db, 555, 2)
    with pytest.raises(Rejected):
        verify(s, recover=True)
    verify(s)
    preview = revise(s, nxt, preview=True)
    assert preview["new_approval"] and inspect(db, s)["revision"] == 1
    first = coordinate_verified(s, nxt)
    assert first["status"] == "approval"
    with pytest.raises(Rejected):
        verify(s)
    complete(nxt)
    last = coordinate_verified(nxt)
    record("decisions", [preview, first, last])
    with pytest.raises(Rejected):
        s.ledger.apply(REV, s.batch.items[0], "grant")
    with db.begin() as cx:
        history = cx.execute(
            text(
                "select rev,decision from sg_verification where tenant=:t order by rev"
            ),
            {"t": s.ctx.scope.tenant},
        ).all()
        assert len(history) == 2
        record("verified_history", [list(row) for row in history])
    assert last["status"] == "satisfied"
    assert verify(nxt, recover=True) == last["assessment"]


import os
import subprocess
import sys
import time
from uuid import uuid4

from sqlalchemy import event
from test_orchestration_persistence import OUT, connect

from sga.orchestration.verification_ledger import cancel_review


def inspect(engine, s):
    with engine.begin() as cx:
        tenant = s.ctx.scope.tenant

        def sql(stmt):
            return cx.execute(text(stmt + " where tenant=:t"), {"t": tenant})

        rev, cancelled, status = sql("select rev,cancelled,status from sg_flow").one()
        plans = sql("select count(*) from sg_plan").scalar_one()
        approvals = sql("select review from sg_op").scalars().all()
        decisions = sql("select count(*) from sg_verification").scalar_one()
        tasks, paid = sql(
            "select sum((actual->>'tasks')::bigint),sum((actual->>'cost_micros')::bigint) from sg_op"
        ).one()
        assert plans == rev and paid == 0 and tasks == 1
        if rev == 2:
            assert decisions == 1
            assert cx.scalar(
                text("select count(*) from sg_checkpoint where tenant=:t and rev=2"),
                {"t": tenant},
            )
        return {
            "revision": rev,
            "cancelled": cancelled,
            "status": status,
            "decisions": decisions,
            "approvals": approvals,
            "tasks": int(tasks),
            "paid": int(paid),
        }


POINTS = {
    "before_verify": "insert into sg_verification",
    "during_verify": "insert into sg_verification",
    "after_verify": "",
    "before_revision": "insert into sg_plan",
    "during_revision": "insert into sg_plan",
    "invalidation": "update sg_op set review='invalidated'",
    "before_pointer": "update sg_flow set rev",
    "after_revision": "",
    "recovery": "select * from sg_verification",
    "cancellation": "update sg_flow set cancelled",
}


def child(i, action, point, gate, slot):
    engine = connect()
    s = session(engine, i)
    nxt = session(engine, i, 2)
    if POINTS.get(point):

        @event.listens_for(
            engine,
            "before_cursor_execute"
            if point.startswith("before")
            else "after_cursor_execute",
        )
        def interrupt(conn, cursor, statement, params, context, many):
            if statement.startswith(POINTS[point]):
                os._exit(72)

    if gate != "-":
        (OUT / (gate + slot)).touch()
        for _ in range(2000):
            if all((OUT / (gate + str(k))).exists() for k in range(2)):
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("barrier")
    try:
        if action == "verify":
            result = verify(s).status
        elif action == "recover":
            result = verify(s, recover=True).status
        elif action == "cancel":
            result = cancel_review(s)
        elif action == "execute":
            result = s.run().disposition
        else:
            result = revise(s, nxt)
    except Rejected:
        result = "blocked"
    if point in ("after_verify", "after_revision"):
        os._exit(72)
    print(result)


def launch(i, action, point="-", gate="-", slot=0):
    return subprocess.Popen(
        [sys.executable, "-B", __file__, str(i), action, point, gate, str(slot)],
        text=True,
        stdout=subprocess.PIPE,
    )


@PG
def test_windows(db):
    rows = {}
    for i, point in enumerate(POINTS, 610):
        s = session(db, i)
        complete(s)
        action = (
            "verify"
            if "verify" in point
            else "recover"
            if point == "recovery"
            else "cancel"
            if point == "cancellation"
            else "revision"
        )
        if action != "verify":
            verify(s)
        worker = launch(i, action, point)
        worker.communicate(timeout=60)
        assert worker.returncode == 72, point
        state = inspect(db, s)
        assert not state["cancelled"] and state["revision"] == 1 + int(
            point == "after_revision"
        )
        assert state["decisions"] == int(
            point not in ("before_verify", "during_verify")
        )
        if state["revision"] == 1:
            assert verify(s, recover=bool(state["decisions"])).status == "insufficient"
        else:
            assert session(db, i, 2).run().disposition == "approval_required"
        rows[point] = [worker.returncode, state, inspect(db, s)]
        record("verification_exits", rows)


@PG
def test_races(db):
    rows = {}
    for i, pair in enumerate(
        [
            "verify verify",
            "revision revision",
            "verify cancel",
            "revision cancel",
            "revision execute",
            "recover revision",
            "admission admission",
        ],
        710,
    ):
        s = session(db, i)
        complete(s)
        if "revision" in pair or "admission" in pair:
            verify(s)
        gate = uuid4().hex
        workers = [launch(i, x, gate=gate, slot=n) for n, x in enumerate(pair.split())]
        outcomes = [p.communicate(timeout=60)[0].strip() for p in workers]
        assert all(p.returncode == 0 for p in workers)
        state = inspect(db, s)
        rows[pair] = [outcomes, state]
        record("verification_races", rows)
        if pair == "admission admission":
            assert outcomes == ["blocked", "blocked"] and state["revision"] == 1
            with pytest.raises(Rejected, match="capacity"):
                revise(s, session(db, i, 2))
        if pair == "verify verify":
            assert state["decisions"] == 1 and outcomes == ["insufficient"] * 2
        if "revision" in pair:
            assert state["revision"] == 2 or state["cancelled"]
            assert outcomes.count("approval") == int(state["revision"] == 2)
        if pair == "verify cancel":
            assert state["cancelled"]


if __name__ == "__main__":
    child(int(sys.argv[1]), *sys.argv[2:])


@PG
def test_all_chains(db):
    import inspect as introspection

    from test_offline_graph import QUERIES

    rows = {}
    for index, query in enumerate(QUERIES):
        ledger, batch, run = build(db, 850 + index, index)
        ctx = introspection.getclosurevars(run).nonlocals["ctx"]
        s = Session(query, ctx, ledger, batch, run.__defaults__[1], ACT, ACC)
        for _ in range(len(batch.items) + 1):
            report = s.run()
            if report.disposition != "approval_required":
                break
            for r in batch.items:
                from uuid import uuid5

                if uuid5(r.nonce, r.digest) in report.state.approval:
                    ledger.apply(REV, r, "grant")
        assert report.disposition == "ready_for_verification"
        result = verify(s)
        rows[query] = result.model_dump(mode="json")
        record("assessed_chains", rows)
        assert not result.business_verified and not result.authorized
        assert verify(s, recover=True) == result
