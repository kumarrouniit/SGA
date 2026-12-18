"""Versioned revision benchmarks under the disposable cluster guard."""

import inspect
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import timedelta
from uuid import uuid5

import pytest
from sqlalchemy import event, text
from test_hardening_dag import make
from test_offline_adapters import DIR, make_crawl, make_page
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
from sga.orchestration.verification_ledger import (
    Session,
    coordinate_verified,
    revise,
    verify,
)


def oracle(name):
    return json.loads((DIR / f"e2_{name}_v1.json").read_text())["cases"]


def finish(s, compact=True):
    trace = []
    for _ in range(len(s.batch.items) + 1):
        x = s.run(compact=compact)
        trace.extend(name for _, name in x.trace)
        if x.disposition != "approval_required":
            break
        for op in s.batch.items:
            if uuid5(op.nonce, op.digest) in x.state.approval:
                s.ledger.apply(REV, op, "grant")
    return x.disposition, trace


def stats(engine, s):
    with engine.begin() as cx:
        t = {"t": s.ctx.scope.tenant}
        events = (
            cx.execute(
                text(
                    "select kind from sg_event where tenant=:t and kind like 'node_%' order by seq"
                ),
                t,
            )
            .scalars()
            .all()
        )
        receipts = cx.scalar(
            text("select count(*) from sg_receipt where tenant=:t and final"), t
        )
        states = cx.execute(
            text(
                "select rev,capability,status,evidence->>'prior_state' from sg_task where tenant=:t order by rev,capability"
            ),
            t,
        ).all()
    return {
        "events": events,
        "counts": Counter(events),
        "total": len(events),
        "receipts": receipts,
        "states": [list(r) for r in states],
    }


@PG
@pytest.mark.parametrize("compact", [False, True])
def test_schedule(db, compact):  # noqa: F811
    name = "compact" if compact else "legacy"
    i = 1200 + int(compact)
    old, new = [make(db, i, v, extra=True) for v in (1, 2)]
    x, one = finish(old, compact)
    assert x == "ready_for_verification"
    verify(old)
    assert revise(old, new) == "approval"
    outcome, two = finish(new, compact)
    info = stats(db, new)
    record(name, [outcome, one, two, info])
    assert outcome == oracle("revision")[name] and info["total"] <= 128
    assert [
        k[4:] for v, k, _, state in info["states"] if v == 2 and state == "reused"
    ] == oracle("reuse")["mapping"]
    if compact:
        assert info["receipts"] == 8
        assert verify(new).status != "satisfied"


def session(engine, i, v, mode):
    l, _, run = build(engine, 1320 if i == 1321 else i, 1)
    ctx = updated(inspect.getclosurevars(run).nonlocals["ctx"], inventory=())
    if i == 1321:
        workflow = uuid5(ctx.workflow_id, "other")
        ctx = updated(
            ctx, workflow_id=workflow, budget=updated(ctx.budget, workflow_id=workflow)
        )
    d = bundle(1)
    q = "map keyword"
    if mode == "shared":
        d.page().primary_content.incomplete = v == 1
        d.page().fetched_at = NOW - timedelta(hours=2 - v)
        d = updated(d, baseline=a.TechnicalAuditEngine().analyze(d.crawl))
    elif mode == "serp":
        q += " and serp result inventory"
        d = updated(
            d,
            search=a.Search(
                query=d.query,
                market="in",
                language="en",
                device="mobile",
                observed=NOW - timedelta(days=3 if v == 1 else 0),
                results=tuple(
                    a.SearchRow(
                        position=n,
                        title="Reset router guide and instructions",
                        url=f"https://site{n}.example/",
                    )
                    for n in (1, 2, 3)
                ),
            ),
        )
    else:
        pages = []
        for j in (1, 2):
            ready = v > j
            p = make_page(f"/service{j}", title=None, declarations_available=ready)
            p.fetched_at = NOW - timedelta(hours=3 - j if ready else 4)
            pages.append(p)
        if mode == "independent":
            pages.insert(0, d.page())
            q += " and technical seo title inventory"
        else:
            q = "technical seo http status and technical seo title inventory"
            d = a.Dataset()
            ctx = updated(ctx, page=None, keyword=None)
        crawl = make_crawl(pages).model_copy(update={"completed_at": NOW})
        d = updated(d, crawl=crawl, baseline=a.TechnicalAuditEngine().analyze(crawl))
    vault = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode())
    ledger, b, ctx = compose(
        engine,
        text=q,
        context=ctx,
        vault=vault,
        principals=l._policy._people,
        actor=ACT,
        clock=lambda: NOW,
        policy=l._policy._policy,
        shared=updated(ctx.budget.limit, tasks=7)
        if mode == "shared"
        else ctx.budget.limit,
        revision=v,
    )
    return Session(q, ctx, ledger, b, vault, ACT, ACC)


@PG
@pytest.mark.parametrize("mode", ["multi", "independent", "serp"])
def test_chains(db, mode):  # noqa: F811
    i = 1220 + ["multi", "independent", "serp"].index(mode)
    old = None
    history = []
    for v in range(1, 3 if mode == "serp" else 4):
        s = session(db, i, v, mode)
        if v > 1:
            assert revise(old, s) == "approval"
            with pytest.raises(Rejected):
                verify(old)
        outcome, trace = finish(s)
        assert outcome == "ready_for_verification", outcome
        result = verify(s)
        assert verify(s, recover=True) == result
        info = stats(db, s)
        history.append([result.model_dump(), trace, info])
        record(mode, history)
        if mode == "multi":
            assert result.status == oracle("revision")["multi"][v - 1]
        if mode != "multi" and v > 1:
            carried = {
                k[4:]
                for rev, k, _, state in info["states"]
                if rev == v and state == "reused"
            }
            assert carried == set(oracle("reuse")[mode])
            assert info["receipts"] == 4 + (v - 1) * (4 - len(carried))
        old = s


CUTS = {
    "edge": ("insert into sg_edge", 1),
    "reuse": ("insert into sg_event", 0),
    "invalidation": ("update sg_task set evidence", 2),
}


def child(i, action, slot):
    engine = connect()
    old, new = [session(engine, i, v, "shared") for v in (1, 2)]
    if action in CUTS:
        prefix, num = CUTS[action]

        @event.listens_for(engine, "after_cursor_execute")
        def stop(conn, cursor, stmt, params, ctx, many):
            nonlocal num
            if stmt.startswith(prefix):
                if action == "reuse":
                    if str(params.get("kind", "")).startswith("reuse_"):
                        os._exit(73)
                else:
                    num -= 1
                    if num == 0:
                        os._exit(73)

    if slot != "-":
        key = f"barrier{action}{min(i, 1320)}"
        (OUT / (key + slot)).touch()
        for _ in range(2000):
            if all((OUT / (key + str(n))).exists() for n in range(2)):
                break
            time.sleep(0.01)
        else:
            raise TimeoutError
    try:
        if action == "recover":
            value = verify(old, recover=True).status
        elif action in ("run", "compete"):
            value = new.run(compact=True).disposition
        else:
            value = revise(old, new)
    except Rejected:
        value = "blocked"
    print(value)


def race(ids, action):
    pair = [
        subprocess.Popen(
            [sys.executable, "-B", __file__, str(i), action, str(slot)],
            stdout=subprocess.PIPE,
            text=True,
        )
        for slot, i in enumerate(ids)
    ]
    values = [p.communicate(timeout=120)[0].strip() for p in pair]
    assert all(p.returncode == 0 for p in pair)
    record("concurrent_" + action, values)
    return values


def grant(s):
    x = s.run(compact=True)
    assert x.disposition == "approval_required"
    r = next(r for r in s.batch.items if uuid5(r.nonce, r.digest) in x.state.approval)
    s.ledger.apply(REV, r, "grant")
    return r


@PG
def test_available(db):  # noqa: F811
    ids = [1320, 1321]
    old = [session(db, i, 1, "shared") for i in ids]
    for s in old:
        assert finish(s)[0] == "ready_for_verification"
        verify(s)
    assert race(ids, "admit") == ["approval", "approval"]
    new = [session(db, i, 2, "shared") for i in ids]
    for s in new:
        grant(s)
    outcomes = race(ids, "compete")
    data = stats(db, new[0])
    record("shared_available", data)
    assert data["receipts"] == 7 and outcomes.count("approval_required") == 1


@PG
def test_recover_and_compete(db):  # noqa: F811
    i = 1310
    old, new = [session(db, i, v, "shared") for v in (1, 2)]
    first = grant(old)
    with pytest.raises(Rejected):
        revise(old, new)
    assert finish(old)[0] == "ready_for_verification"
    verify(old)
    assert race([i, i], "recover") == ["partial", "partial"]
    assert sorted(race([i, i], "revise")) == ["approval", "blocked"]
    with pytest.raises(Rejected):
        old.ledger.apply(REV, first, "grant")
    grant(new)
    race([i, i], "run")
    info = stats(db, new)
    record("downstream", info)
    assert info["receipts"] <= 4
    new.vault._payloads = {}
    result = coordinate_verified(new)
    assert (
        result["status"] == "evidence_required"
        and not result["requirements"].authorized
    )


@PG
@pytest.mark.parametrize("point", list(CUTS))
def test_boundaries(db, point):  # noqa: F811
    i = 1300 + list(CUTS).index(point)
    old, new = [session(db, i, v, "shared") for v in (1, 2)]
    assert finish(old)[0] == "ready_for_verification"
    original = verify(old)
    p = subprocess.run(
        [sys.executable, "-B", __file__, str(i), point, "-"], timeout=90, check=False
    )
    assert p.returncode == 73
    assert verify(old, recover=True) == original
    data = stats(db, old)
    record("rolled_back_" + point, data)
    assert data["receipts"] == 3 and len(data["states"]) == 3
    assert revise(old, new) == "approval"


@PG
@pytest.mark.parametrize("possible", [False, True])
def test_cancel_revised(db, possible):  # noqa: F811
    old, new = [session(db, 1340 + int(possible), v, "shared") for v in (1, 2)]
    assert finish(old)[0] == "ready_for_verification"
    verify(old)
    assert revise(old, new) == "approval"
    operation = grant(new)
    worker = uuid5(operation.nonce, "fixture")
    if possible:
        assert new.ledger.apply(ACT, operation, "reserve") == "intent"
        fence = new.ledger.apply(ACT, operation, "claim", worker=worker)
        new.ledger.apply(ACT, operation, "possible", worker=worker, fence=fence)
    outcome = new.ledger.apply(ACT, operation, "cancel")
    with pytest.raises(Rejected):
        new.ledger.apply(ACT, operation, "reserve")
    with db.begin() as cx:
        row = cx.execute(
            text(
                "select review,phase,reservation is not null from sg_op where tenant=:t and nonce=:n"
            ),
            {"t": new.ctx.scope.tenant, "n": operation.nonce},
        ).one()
    data = stats(db, new)
    record("cancel_revised_" + str(possible), [outcome, list(row), data])
    assert data["receipts"] == 3 and row[0] == "invalidated"
    if possible:
        assert outcome == "unresolved" and row[1] == "unresolved" and row[2]
    else:
        assert outcome == "cancelled" and not row[2]


if __name__ == "__main__":
    child(int(sys.argv[1]), *sys.argv[2:])
