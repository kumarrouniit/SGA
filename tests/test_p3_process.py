"""Private synthetic cluster only. Serial profile and destructive child exits."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import event, text
from test_boundary_h1 import ACT, NOW, REV, a, b, create, fixture, message
from test_investigation import ROOT, capture, page
from test_investigation_recovery import test_boundary_profile as profile
from test_offline_graph import PG, db, record  # noqa: F401
from test_orchestration_persistence import OUT, connect

from sga.orchestration import integration, offline
from sga.orchestration import investigation as inv
from sga.orchestration.decision_context import Context


@PG
def test_p3_serial(db, monkeypatch):  # noqa: F811
    samples = []
    for _ in range(5):
        with monkeypatch.context() as m:
            profile(db, m)
        data = json.loads((OUT / "p1_False.json").read_text())
        data.pop("report")
        data["boundaries"] = json.loads((OUT / "boundary_profile.json").read_text())
        assert data["transitions"] <= 128
        samples.append(data)
    record("p3profile", samples)


def setup_case(engine, n):
    app, q, _ = fixture(engine, n)
    crawl = capture(
        page(canonicals=["/lost"]),
        page("/hub", robots=["noindex"]),
        page("/archive", status=410),
    )
    raw = a.Dataset(crawl=crawl).model_dump_json(exclude_computed_fields=True).encode()
    key = sha256(raw).hexdigest()
    contexts = tuple(
        Context(
            url=ROOT + path,
            observed=NOW,
            role=role,
            importance=importance,
            objective="discovery",
            risk="high",
        )
        for path, role, importance in (
            ("hub", "entry", "strategic"),
            ("archive", "archive", "low"),
        )
    )
    permit = next(iter(app.permits.values())).model_copy(
        update={"checksum": key, "priorities": contexts}
    )
    app.permits = {key: permit}
    return (
        app,
        q.model_copy(update={"inventory": (key,), "objective": inv.OBJECTIVE}),
        (raw,),
    )


def child(n, stage):
    engine = connect()
    app, q, data = setup_case(engine, n)

    @event.listens_for(engine, "after_cursor_execute")
    def cut(cx, cursor, stmt, *args):
        if stmt.startswith(
            "insert into "
            + {
                "init": "fixture_custody",
                "registration": "sg_analysis",
                "persistence": "sg_verification",
            }.get(stage, "never")
        ):
            os._exit(83)

    if stage == "init":
        create(app, q, data)
        return
    wire = (OUT / str(n)).read_bytes()
    if stage == "restart":
        r = app.request(ACT, wire)
        assert r.state, r.error
        (OUT / (str(n) + ".restart")).write_text(r.state.model_dump_json())
        return
    if stage in ("claims", "report", "specialist", "retrieval"):
        module, name = {
            "claims": (inv, "verify"),
            "report": (inv, "render"),
            "specialist": (offline, "analyze"),
            "retrieval": (integration, "delivery"),
        }[stage]
        fn = getattr(module, name)

        def terminate(*args, **kwargs):
            fn(*args, **kwargs)
            os._exit(83)

        setattr(module, name, terminate)
    app.request(ACT, wire)


def launch(n, stage):
    p = subprocess.run(
        [sys.executable, "-B", __file__, str(n), stage], timeout=100, check=False
    )
    assert p.returncode == (0 if stage == "restart" else 83)


@PG
def test_context(db):  # noqa: F811
    b.bootstrap(db)
    app, q, data = setup_case(db, uuid4().int >> 64)
    assert create(app, q, data, priorities=[]).error
    r = create(app, q, data)
    assert r.binding, r.error
    r = app.request(ACT, message(r, "advance"))
    assert r.error == "approval_required"
    r = app.request(REV, message(r, "grant"))
    r = app.request(ACT, message(r, "advance"))
    result = app.request(ACT, message(r, "result"))
    assert result.investigation, result.error
    decisions = result.investigation.decisions
    assert [item.kind for item in decisions] == [
        "professional review",
        "collect evidence",
        "defer",
    ]
    assert decisions[0].subject == ROOT + "hub" and decisions[0].approval_required
    assert not result.state.objective_satisfied and result.state.execution_completed
    key = q.inventory[0]
    app.permits[key] = app.permits[key].model_copy(update={"priorities": ()})
    assert not app.request(ACT, message(r, "result")).investigation


@PG
@pytest.mark.parametrize(
    "stage",
    [
        "init",
        "registration",
        "specialist",
        "claims",
        "persistence",
        "report",
        "retrieval",
    ],
)
def test_crash(db, stage):  # noqa: F811
    b.bootstrap(db)
    n = uuid4().int >> 64
    app, q, data = setup_case(db, n)
    workflow = b.identify(app.people[ACT], q.key)

    def counts():
        with db.connect() as cx:
            return [
                cx.scalar(
                    text("select count(*) from " + table + " where workflow=:w"),
                    {"w": workflow},
                )
                for table in ("fixture_custody", "sg_analysis", "sg_verification")
            ]

    if stage == "init":
        launch(n, stage)
        assert counts() == [0, 0, 0]
        r = create(app, q, data)
        assert r.binding and create(app, q, data).binding == r.binding
    else:
        r = create(app, q, data)
        assert r.binding, r.error
        r = app.request(ACT, message(r, "advance"))
        r = app.request(REV, message(r, "grant"))
        if stage == "retrieval":
            r = app.request(ACT, message(r, "advance"))
        (OUT / str(n)).write_bytes(
            message(r, "result" if stage == "retrieval" else "advance")
        )
        launch(n, stage)
    before = counts()
    early = stage in ("specialist", "registration", "init")
    assert before == [1, int(not early), int(stage == "retrieval")]
    (OUT / str(n)).write_bytes(message(r, "status"))
    launch(n, "restart")
    state = json.loads((OUT / (str(n) + ".restart")).read_text())
    assert not state["objective_satisfied"] and not state["implementation_performed"]
    for item in state["accounting"].values():
        assert item["consumed"] + item["reserved"] + item["unresolved"] <= item["limit"]
    assert state["accounting"]["cost_micros"]["consumed"] == 0
    r = app.request(ACT, message(r, "status"))
    assert r.state.receipts == state["receipts"]
    if early:
        assert (
            not state["assessment"]
            and not app.request(ACT, message(r, "result")).investigation
        )
    else:
        if stage != "retrieval":
            assert not state["assessment"]
            r = app.request(ACT, message(r, "advance"))
        doc = app.request(ACT, message(r, "result"))
        assert doc.investigation and doc.investigation.coverage == "partial"
        assert doc.state.receipts == 1 and counts() == [1, 1, 1]
        assert app.request(ACT, message(r, "result")).investigation == doc.investigation
        app.clock = lambda: NOW + timedelta(days=2)
        assert not app.request(ACT, message(r, "result")).investigation
        app.clock = lambda: NOW
        with db.begin() as cx:
            cx.execute(
                text("delete from fixture_custody where workflow=:w"), {"w": workflow}
            )
        assert not app.request(ACT, message(r, "result")).investigation
    record(
        "p3_" + stage,
        {
            "durable": before,
            "receipts": state["receipts"],
            "tasks": state["accounting"]["tasks"],
            "cost": state["accounting"]["cost_micros"],
            "recovery": state["recovery"],
        },
    )


if __name__ == "__main__":
    child(int(sys.argv[1]), sys.argv[2])
