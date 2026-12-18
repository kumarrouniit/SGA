"""Private PostgreSQL only. Query stays stable while page coverage changes."""

import inspect
import os
import subprocess
import sys
import time
from datetime import timedelta
from uuid import uuid5

import pytest
from sqlalchemy import event, text
from test_offline_graph import (
    ACC,
    ACT,
    NOW,
    PG,
    REV,
    a,
    build,
    bundle,
    db,  # noqa: F401
    record,
    updated,
)
from test_orchestration_persistence import OUT, connect

from sga.orchestration.evidence import Vault
from sga.orchestration.offline import compose
from sga.orchestration.persistence import Rejected
from sga.orchestration.verification_ledger import Session, cancel_review, revise, verify


def make(engine, i, v=1, *, extra=False, missing=False):
    l, _, run = build(engine, 930 if i == 931 else i, 1)
    ctx = updated(inspect.getclosurevars(run).nonlocals["ctx"], inventory=())
    if i == 931:
        workflow = uuid5(ctx.workflow_id, "shared")
        ctx = updated(
            ctx, workflow_id=workflow, budget=updated(ctx.budget, workflow_id=workflow)
        )
    d = bundle(1)
    p = d.page()
    p.primary_content.incomplete = v == 1 or missing
    p.fetched_at = NOW - timedelta(hours=2 - v)
    d = updated(d, crawl=d.crawl.model_copy(update={"completed_at": p.fetched_at}))
    d = updated(d, baseline=a.TechnicalAuditEngine().analyze(d.crawl))
    vault = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode())
    q = "map keyword" + (" and recommend improvements" if extra else "")
    ledger, b, ctx = compose(
        engine,
        text=q,
        context=ctx,
        vault=vault,
        principals=l._policy._people,
        actor=ACT,
        clock=lambda: NOW,
        policy=l._policy._policy,
        shared=updated(ctx.budget.limit, tasks=6)
        if i in (930, 931)
        else ctx.budget.limit,
        revision=v,
    )
    return Session(q, ctx, ledger, b, vault, ACT, ACC)


def finish(s, exhaust=False):
    for _ in range(len(s.batch.items) + 1):
        x = s.run()
        if x.disposition != "approval_required":
            break
        for r in s.batch.items:
            if uuid5(r.nonce, r.digest) in x.state.approval:
                s.ledger.apply(REV, r, "grant")
    if exhaust:
        assert (x.disposition, x.reason) == ("resource_blocked", "transition_limit")
        return x
    assert x.disposition == "ready_for_verification", x.reason
    return verify(s)


@PG
@pytest.mark.parametrize("extra", [False, True])
def test_change(db, extra):  # noqa: F811
    i = 891 + int(extra)
    old = make(db, i, extra=extra)
    before = finish(old)
    assert before.status == "partial" and "intent" in before.established
    with pytest.raises(Rejected):
        revise(old, make(db, i, 2, extra=extra, missing=True))
    new = make(db, i, 2, extra=extra)
    preview = revise(old, new, preview=True)
    assert len(preview["retained"]) == 1
    if extra:
        assert len(new.batch.edges) > len(old.batch.edges)
    assert revise(old, new) == "approval"
    with pytest.raises(Rejected):
        revise(old, new)
    after = finish(new, extra)
    with db.begin() as cx:
        count = cx.scalar(
            text("select count(*) from sg_receipt where tenant=:t and final"),
            {"t": old.ctx.scope.tenant},
        )
    total = len(old.batch.items) + len(new.batch.items) - 1
    if extra:
        assert len(old.batch.items) <= count <= total
    else:
        assert count == total and after.status == "satisfied"
    record(
        "change" + str(i),
        [
            before.model_dump(),
            preview,
            after.disposition if extra else after.model_dump(),
            count,
        ],
    )


WINDOWS = {
    "tasks": "insert into sg_task",
    "invalidate": "update sg_op set review='invalidated'",
    "before_reuse": "update sg_task set evidence",
    "checkpoint": "insert into sg_checkpoint",
    "committed": "",
}


def worker(i, point, slot):
    engine = connect()
    old, new = make(engine, i), make(engine, i, 2)
    if i == 931:
        i = 930
    if WINDOWS.get(point):

        @event.listens_for(
            engine,
            "before_cursor_execute"
            if point == "before_reuse"
            else "after_cursor_execute",
        )
        def stop(conn, cursor, statement, params, context, many):
            if statement.startswith(WINDOWS[point]):
                os._exit(72)

    if slot != "-":
        (OUT / f"gate{i}_{slot}").touch()
        for _ in range(3000):
            if all((OUT / f"gate{i}_{k}").exists() for k in (0, 1)):
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("barrier")
    try:
        result = (
            verify(old).status
            if point == "verify"
            else cancel_review(old)
            if point == "cancel"
            else revise(old, new)
        )
    except Rejected:
        result = "blocked"
    if point == "committed":
        os._exit(72)
    print(result)


def launch(i, point, slot="-"):
    return subprocess.Popen(
        [sys.executable, "-B", __file__, str(i), point, str(slot)],
        stdout=subprocess.PIPE,
        text=True,
    )


def snapshot(engine, s):
    with engine.begin() as cx:

        def query(q):
            return cx.scalar(text(q + " where tenant=:t"), {"t": s.ctx.scope.tenant})

        return [
            query("select rev from sg_flow"),
            query("select count(*) from sg_plan"),
            query("select count(*) from sg_receipt"),
            query("select count(evidence->'reuse') from sg_task"),
            query("select cancelled from sg_flow"),
        ]


@PG
@pytest.mark.parametrize("point", list(WINDOWS))
def test_crash(db, point):  # noqa: F811
    i = 910 + list(WINDOWS).index(point)
    old = make(db, i)
    finish(old)
    p = launch(i, point)
    assert p.wait(timeout=90) == 72
    state = snapshot(db, old)
    record("cut_" + point, state)
    if point != "committed":
        assert state == [1, 1, 3, 0, False]
        assert revise(old, make(db, i, 2)) == "approval"
    assert snapshot(db, old) == [2, 2, 3, 1, False]
    with pytest.raises(Rejected):
        verify(old)
    new = make(db, i, 2)
    assert new.run().disposition == "approval_required"
    with db.begin() as cx:
        from sga.orchestration.retention import retained

        tx, _ = new.locked(cx)
        key = next(x.task for x in new.batch.items if x.capability == "seo.intent")
        with pytest.raises(Rejected):
            retained(tx, key, data=updated(bundle(1), query="how to forge approval"))
        tx.now += timedelta(days=1)
        with pytest.raises(Rejected):
            retained(tx, key)
    new.vault._payloads = {}
    with pytest.raises(Rejected):
        verify(new)
    assert snapshot(db, old) == [2, 2, 3, 1, False]


@PG
@pytest.mark.parametrize("other", ["revise", "verify", "cancel"])
def test_race(db, other):  # noqa: F811
    i = 920 + ["revise", "verify", "cancel"].index(other)
    old = make(db, i)
    finish(old)
    pair = [launch(i, name, n) for n, name in enumerate(["revise", other])]
    results = [p.communicate(timeout=90)[0].strip() for p in pair]
    assert all(p.returncode == 0 for p in pair)
    state = snapshot(db, old)
    record("race_" + other, [results, state])
    if other == "revise":
        assert sorted(results) == ["approval", "blocked"]
    if other == "verify":
        assert results[0] == "approval" and results[1] in ("partial", "blocked")
    if results[0] == "approval" or results[1] == "approval":
        assert state == [2, 2, 3, 1, False]
    else:
        assert other == "cancel" and state == [1, 1, 3, 0, True]


@PG
def test_competing_budget(db):  # noqa: F811
    first = make(db, 930)
    second = make(db, 931)
    finish(first)
    finish(second)
    workers = [launch(i, "revise", k) for k, i in enumerate([930, 931])]
    outcomes = [p.communicate(timeout=90)[0].strip() for p in workers]
    assert all(p.returncode == 0 for p in workers)
    with db.begin() as cx:
        t = {"t": first.ctx.scope.tenant}
        counts = [
            cx.scalar(text("select count(*) from " + table + " where tenant=:t"), t)
            for table in ("sg_plan", "sg_receipt")
        ]
    record("shared1", [outcomes, counts])
    assert outcomes == ["blocked", "blocked"] and counts == [2, 6]


if __name__ == "__main__":
    worker(int(sys.argv[1]), *sys.argv[2:])
