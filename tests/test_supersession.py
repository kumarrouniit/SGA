"""Pending grant replacement on the disposable PostgreSQL ledger."""

import os
import subprocess
import sys
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event, text
from test_offline_graph import db  # noqa: F401
from test_revision_chains import (
    ACC,
    ACT,
    NOW,
    OUT,
    PG,
    REV,
    Rejected,
    connect,
    finish,
    grant,
    record,
    session,
    stats,
    verify,
)

from sga.orchestration.verification_ledger import supersede_pending


def pair(engine, i):
    return [session(engine, i, v, "shared") for v in (1, 2)]


def state(engine, s):
    with engine.begin() as cx:
        return [
            list(x)
            for x in cx.execute(
                text(
                    "select f.rev,o.review,o.phase,o.reservation is not null from sg_flow f join sg_op o using(tenant) where f.tenant=:t order by o.rev"
                ),
                {"t": s.ctx.scope.tenant},
            )
        ]


@PG
def test_replace(db):  # noqa: F811
    old, new = pair(db, 2000)
    assert old.run(compact="compact").disposition == "recovery_blocked"
    r = grant(old)
    from dataclasses import replace

    forged = replace(
        old,
        ctx=old.ctx.model_copy(
            update={"scope": old.ctx.scope.model_copy(update={"property": uuid4()})}
        ),
    )
    with pytest.raises(Rejected):
        supersede_pending(forged, new)
    foreign = r.model_copy(update={"scope": forged.ctx.scope})
    with pytest.raises(Rejected):
        old.ledger.apply(ACT, foreign, "reserve")
    assert state(db, old) == [[1, "granted", "prepared", False]]
    assert supersede_pending(old, new) == "approval"
    assert state(db, new) == [[2, "invalidated", "prepared", False]]
    with pytest.raises(Rejected):
        old.ledger.apply(ACT, r, "reserve")
    assert new.run(compact=True).disposition == "approval_required"
    assert finish(new)[0] == "ready_for_verification"
    record(
        "pending_success", [state(db, new), stats(db, new), verify(new).model_dump()]
    )


@PG
@pytest.mark.parametrize(
    "mode",
    [
        "revoke",
        "expired",
        "deny",
        "consumed",
        "reserved",
        "claim",
        "possible",
        "unknown",
        "substitution",
    ],
)
def test_block(db, mode):  # noqa: F811
    old, new = pair(
        db,
        2010
        + [
            "revoke",
            "expired",
            "deny",
            "consumed",
            "reserved",
            "claim",
            "possible",
            "unknown",
            "substitution",
        ].index(mode),
    )
    if mode == "deny":
        old.run()
        r = old.batch.items[0]
        old.ledger.apply(REV, r, "deny")
    else:
        r = grant(old)
    if mode == "revoke":
        old.ledger.apply(REV, r, "revoke")
    if mode == "expired":
        for s in (old, new):
            s.ledger._policy._clock = lambda: NOW + timedelta(minutes=6)
    if mode == "substitution":
        new = pair(db, 2002)[1]
    if mode in ("consumed", "reserved", "claim", "possible", "unknown"):
        old.ledger.apply(ACT, r, "reserve")
        if mode in ("claim", "possible", "unknown"):
            w = uuid4()
            fence = old.ledger.apply(ACT, r, "claim", worker=w)
            if mode != "claim":
                old.ledger.apply(ACT, r, "possible", worker=w, fence=fence)
            if mode == "unknown":
                old.ledger.apply(ACC, r, "unknown")
    prior = state(db, old)
    with pytest.raises(Rejected):
        supersede_pending(old, new)
    assert prior == state(db, old)
    record("pending_" + mode, prior)


CUT = {
    "invalidate": "update sg_op set review='invalidated'",
    "task": "insert into sg_task",
    "checkpoint": "insert into sg_checkpoint",
    "cancel_cut": "update sg_flow set cancelled",
}


def child(i, action, key, slot):
    engine = connect()
    if action == "report_cut":
        CUT[action] = "insert into sg_verification"
    old, new = pair(engine, i)
    r = old.batch.items[0]
    if action in CUT:

        @event.listens_for(engine, "after_cursor_execute")
        def cut(conn, cursor, stmt, *args):
            if stmt.startswith(CUT[action]):
                os._exit(74)

    if key != "-":
        (OUT / (key + slot)).touch()
        for _ in range(2000):
            if all((OUT / (key + n)).exists() for n in "01"):
                break
            time.sleep(0.01)
        else:
            raise TimeoutError
    try:
        if action == "report_cut":
            verify(report_session(engine, 2))
        elif action in ("reserve", "claim", "cancel", "cancel_cut"):
            old.ledger.apply(
                ACT,
                r,
                action.split("_")[0],
                **({"worker": uuid4()} if action == "claim" else {}),
            )
        else:
            supersede_pending(old, new)
            if action == "committed":
                os._exit(74)
        print(action)
    except Rejected:
        print("blocked")


def launch(i, action, key="-", slot="0"):
    return subprocess.Popen(
        [sys.executable, "-B", __file__, str(i), action, key, slot],
        stdout=subprocess.PIPE,
        text=True,
    )


RACES = [
    "replace reserve",
    "replace cancel",
    "replace claim",
    "replace replace",
    "cancel reserve",
]


@PG
@pytest.mark.parametrize("race", RACES)
def test_race(db, race):  # noqa: F811
    i = 2050 + RACES.index(race)
    old, _ = pair(db, i)
    r = grant(old)
    if "claim" in race:
        old.ledger.apply(ACT, r, "reserve")
    key = uuid4().hex
    procs = [launch(i, a, key, str(n)) for n, a in enumerate(race.split())]
    outcomes = [p.communicate(timeout=100)[0].strip() for p in procs]
    rows = state(db, old)
    record("pending_race" + str(i), [outcomes, rows])
    assert all(p.returncode == 0 for p in procs)
    assert len(rows) == 1 and stats(db, old)["receipts"] <= 1
    if "replace" in outcomes:
        assert outcomes.count("blocked") == 1 and rows == [
            [2, "invalidated", "prepared", False]
        ]
    else:
        assert rows[0][0] == 1
        assert race.split()[1] in outcomes or "cancel" in outcomes
        if "claim" in race:
            assert rows[0][2] == "claimed"


WINDOWS = [*CUT, "committed"]


@PG
@pytest.mark.parametrize("window", WINDOWS)
def test_cut(db, window):  # noqa: F811
    i = 2060 + WINDOWS.index(window)
    old, new = pair(db, i)
    grant(old)
    assert launch(i, window).wait(timeout=100) == 74
    rows = state(db, new)
    assert rows == (
        [[2, "invalidated", "prepared", False]]
        if window == "committed"
        else [[1, "granted", "prepared", False]]
    )
    if window != "committed":
        assert supersede_pending(old, new) == "approval"
    p = launch(i, "reserve")
    assert p.communicate(timeout=100)[0].strip() == "blocked" and p.returncode == 0
    assert stats(db, new)["receipts"] == 0
    record("pending_cut_" + window, rows)


def report_session(engine, v):
    import inspect

    from test_hardening import fresh
    from test_revision_chains import (
        Session,
        Vault,
        a,
        build,
        compose,
        make_crawl,
        make_page,
        updated,
    )

    ledger, _, run = build(engine, 2100)
    ctx = updated(
        inspect.getclosurevars(run).nonlocals["ctx"],
        inventory=(),
        page=None,
        keyword=None,
    )
    page = fresh("structured", "JSONLD_PARSE_ERROR").page()
    page.fetched_at = NOW - timedelta(hours=2 - v)
    stable = make_page("/", body="We offer tree pruning in San Diego.")
    stable.fetched_at = NOW
    stable.structured_data_extraction_available = True
    from test_structured_data import _block

    stable.structured_data_markup = [
        _block("json_ld", "{}", source_page_url=str(stable.final_url))
    ]
    if v == 1:
        page.structured_data_markup = []
    crawl = make_crawl([stable, page]).model_copy(update={"completed_at": NOW})
    d = a.Dataset(
        crawl=crawl,
        baseline=a.TechnicalAuditEngine().analyze(crawl),
        claim=a.Claim(
            text=stable.main_text, excerpt=stable.main_text, url=str(stable.final_url)
        ),
    )
    vault = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode())
    q = "structured data json syntax and validate claims and seo report"
    l, b, ctx = compose(
        engine,
        text=q,
        context=ctx,
        vault=vault,
        principals=ledger._policy._people,
        actor=ACT,
        clock=lambda: NOW,
        policy=ledger._policy._policy,
        shared=ctx.budget.limit,
        revision=v,
    )
    return Session(q, ctx, l, b, vault, ACT, ACC)


@PG
def test_report_revision(db):  # noqa: F811
    from test_revision_chains import revise

    old, new = [report_session(db, v) for v in (1, 2)]
    assert finish(old)[0] == "ready_for_verification"
    one = verify(old)
    record("report_before", one.model_dump())
    assert "claims" in one.established and one.status == "partial"
    assert revise(old, new) == "approval"
    assert finish(new)[0] == "ready_for_verification"
    assert launch(2100, "report_cut").wait(timeout=120) == 74
    with pytest.raises(Rejected):
        verify(new, recover=True)
    two = verify(new)
    assert verify(new, recover=True) == two
    info = stats(db, new)
    with db.begin() as cx:
        rows = list(
            cx.execute(
                text(
                    "select decision from sg_verification where tenant=:t order by rev"
                ),
                {"t": new.ctx.scope.tenant},
            ).scalars()
        )
    record("report_chain", [rows, info])
    assert len(rows) == 2 and rows[0]["source"] != rows[1]["source"]
    assert [k for v, k, _, s in info["states"] if v == 2 and s == "reused"] == [
        "seo.claims"
    ]
    assert info["receipts"] == 5 and "structured" in two.established
    assert two.status == "satisfied" and all(rows[1]["report_checks"].values())
    from types import MappingProxyType

    old.vault._payloads = MappingProxyType({})
    assert old.vault.recover(old.vault.source, old.ctx, NOW).reason == "missing_payload"
    assert verify(new, recover=True) == two


if __name__ == "__main__":
    child(int(sys.argv[1]), *sys.argv[2:])
