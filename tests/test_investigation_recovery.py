"""Disposable Phase 2 interruption probes and equivalent workload profile."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from time import perf_counter_ns
from uuid import uuid4

import pytest
import test_investigation as baseline
from sqlalchemy import text
from test_boundary_h1 import ACT, NOW, PG, REV, a, b, create, fixture, message
from test_offline_graph import db, record  # noqa: F401

from sga.orchestration import (
    integration,
    offline,
    verification_ledger,
)
from sga.orchestration import (
    investigation as inv,
)
from sga.orchestration.evidence import Vault


@PG
def test_boundary_profile(db, monkeypatch):  # noqa: F811
    times = defaultdict(list)

    def measure(obj, key):
        real = getattr(obj, key)

        def call(*args, **kwargs):
            start = perf_counter_ns()
            try:
                return real(*args, **kwargs)
            finally:
                times[key].append(perf_counter_ns() - start)

        monkeypatch.setattr(obj, key, call)

    for obj, name in (
        (b.Boundary, "authenticate"),
        (b.Boundary, "build"),
        (Vault, "resolve"),
        (integration, "snapshot"),
        (verification_ledger, "_decision"),
        (integration, "delivery"),
    ):
        measure(obj, name)
    baseline.test_workflow(db, False, monkeypatch)
    record("boundary_profile", dict(times))


def pending(db):  # noqa: F811
    b.bootstrap(db)
    app, q, _ = fixture(db, uuid4().int >> 64)
    crawl = baseline.capture(
        baseline.page(canonicals=["/b"]), baseline.page("/b", canonicals=["/"])
    )
    raw = a.Dataset(crawl=crawl).model_dump_json(exclude_computed_fields=True).encode()
    key = sha256(raw).hexdigest()
    app.permits = {
        key: next(iter(app.permits.values())).model_copy(update={"checksum": key})
    }
    q = q.model_copy(update={"objective": inv.OBJECTIVE, "inventory": (key,)})
    r = create(app, q, (raw,))
    assert r.binding and r.binding == create(app, q, (raw,)).binding
    r = app.request(ACT, message(r, "advance"))
    assert r.error == "approval_required"
    return app, r


class Interrupted(BaseException):
    pass


@PG
@pytest.mark.parametrize(
    ("module", "name"),
    [
        (offline, "register"),
        (inv, "observations"),
        (inv, "verify"),
        (inv, "render"),
        (verification_ledger, "verify"),
    ],
    ids=["registration", "construction", "claims", "report", "committed"],
)
def test_interruption(db, monkeypatch, module, name):  # noqa: F811
    app, r = pending(db)
    grant = app.request(REV, message(r, "grant"))
    fn = getattr(module, name)

    def fail(*args, **kwargs):
        fn(*args, **kwargs)
        raise Interrupted

    with monkeypatch.context() as m:
        m.setattr(module, name, fail)
        with pytest.raises(Interrupted):
            app.request(ACT, message(grant, "advance"))
    state = app.request(ACT, message(grant, "status"))
    assert state.state and not state.state.objective_satisfied
    if name == "register":
        assert not state.state.assessment and not state.state.artifacts
        assert not app.request(ACT, message(state, "result")).investigation
        return
    assert state.state.execution_completed
    if module != verification_ledger:
        assert state.state.assessment is None
        state = app.request(ACT, message(state, "advance"))
    result = app.request(ACT, message(state, "result"))
    assert result.investigation and result.investigation.coverage == "partial", (
        result.error,
        result.disposition,
    )
    assert result.state.receipts == 1 and not result.state.objective_satisfied
    assert result.investigation.findings[0].target == "canonical cycle"
    assert (
        app.request(ACT, message(result, "result")).investigation
        == result.investigation
    )


@PG
@pytest.mark.parametrize("case", ["missing", "corrupt", "expired"])
def test_history_fails_closed(db, case):  # noqa: F811
    app, r = pending(db)
    r = app.request(REV, message(r, "grant"))
    r = app.request(ACT, message(r, "advance"))
    assert app.request(ACT, message(r, "result")).investigation
    if case == "expired":
        app.clock = lambda: NOW + timedelta(days=2)
    else:
        with db.begin() as cx:
            stmt = (
                "delete from fixture_custody"
                if case == "missing"
                else "update fixture_custody set payload='bad'"
            )
            assert (
                cx.execute(
                    text(stmt + " where workflow=:w"), {"w": r.binding.workflow}
                ).rowcount
                == 1
            )
    blocked = app.request(ACT, message(r, "result"))
    assert blocked.error and not blocked.investigation and not blocked.authorized


@PG
def test_cancel_race(db):  # noqa: F811
    app, r = pending(db)
    barrier = Barrier(2)

    def call(actor, op):
        wire = message(r, op)
        barrier.wait(timeout=10)
        return app.request(actor, wire)

    with ThreadPoolExecutor(2) as pool:
        grant = pool.submit(call, REV, "grant")
        cancel = pool.submit(call, ACT, "cancel")
        results = [grant.result(), cancel.result()]
    assert any(v.state for v in results)
    live = app.request(ACT, message(r, "status"))
    assert not live.state.receipts and not live.state.objective_satisfied
    if live.state.lifecycle != "cancelled":
        live = app.request(ACT, message(live, "cancel"))
    assert live.state.lifecycle == "cancelled"
    assert app.request(ACT, message(live, "advance")).error
