"""PostgreSQL integration with the existing private cluster guard."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from uuid import uuid5

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from test_offline_adapters import NOW, SCOPE, a, context, sample, updated
from test_orchestration_controls import ACC, ACT, REV, setup, uid
from test_orchestration_persistence import OUT, PG, connect, record

from sga.orchestration import contracts as c
from sga.orchestration.evidence import Vault, validate_link
from sga.orchestration.offline import compose, coordinate_offline
from sga.orchestration.persistence import Rejected
from sga.orchestration.registry import CapabilityRegistry

QUERIES = [
    "technical SEO and recommend improvements and SEO report",
    "map keyword and recommend improvements",
    "internal links and recommend improvements",
    "compare competitors and SERP",
    "page speed and recommend improvements",
    "schema markup and SEO report",
    "validate claims and SEO report",
    "page titles",
    "keyword research",
    "backlinks",
    "technical SEO and page titles",
]


@pytest.fixture(scope="module")
def db():
    engine = connect()
    with engine.begin() as cx:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = cx
        if cx.scalar(text("select to_regclass('alembic_version')")) is None:
            command.upgrade(cfg, "0009_analytical_evidence")
            assert cx.scalar(text("select version_num from alembic_version")) == "0009_analytical_evidence"
        assert cx.scalar(text("select to_regclass('sg_analysis')")) is not None
        command.upgrade(cfg, "head")
        assert (
            cx.scalar(text("select version_num from alembic_version"))
            == "0010_verification"
        )
    yield engine
    engine.dispose()


def bundle(i):
    d = sample("technical", "TITLE_MISSING_OR_EMPTY")
    if i == 1:
        d = sample("alignment", 0)
    if i == 2:
        d = sample("links", "unverified")
        d.crawl.pages[0].link_evidence_available = True
        d.crawl.pages[0].internal_links[0].anchor_text = "click here"
    if i == 3:
        d = sample("competitors", "qualification")
        d = updated(
            d,
            search=a.Search(
                query="tree pruning",
                market="san_diego",
                language="en",
                device="mobile",
                observed=NOW,
                results=(
                    a.SearchRow(
                        position=1,
                        title="Tree pruning service for homeowners in San Diego",
                        url="https://arbora.example/services/tree-pruning",
                    ),
                ),
            ),
        )
    if i == 4:
        d = updated(d, performance=sample("performance", "field").performance)
    if i == 5:
        d = sample("structured", "JSONLD_PARSE_ERROR")
    if i == 6:
        d = sample("claims", 10)
    if i == 9:
        d = updated(d, backlinks=sample("backlinks", "single").backlinks)
    if i == 1:
        d = updated(d, target=str(d.crawl.pages[0].final_url))
    if i in (1, 2):
        d.crawl.pages[0].meta_description = None
        d.crawl.pages[0].meta_description_declarations = [""]
    return d.model_copy(update={"baseline": a.TechnicalAuditEngine().analyze(d.crawl)})


def build(db, i, idx=0):
    # Suites can reuse a scenario without reusing its tenant or workflow.
    i += db.get_execution_options().get("fixture_id_offset", 0)
    ctrl, _, _, *_ = setup("technical", "valid")
    scope = updated(
        SCOPE, tenant=uid(200000 + i), market="san_diego" if idx == 3 else "in"
    )
    data = bundle(idx)
    ctx = updated(
        context(),
        scope=scope,
        workflow_id=uid(300000 + i),
        clock=NOW,
        keyword=data.query,
        page=str(data.crawl.pages[0].final_url) if data.query else None,
    )
    limit = c.Usage(
        tasks=20,
        revisions=20,
        steps=120,
        concurrent=1,
        wall_ms=300000,
        pages=100,
        storage_bytes=20000000,
    )
    end = NOW + timedelta(hours=1)
    budget = c.ResourceBudget(
        **ctx.base("budget"),
        limit=limit,
        consumed=c.Usage(),
        reserved=c.Usage(),
        unresolved=c.Usage(),
        provider_limits=(),
        deadline=end,
    )
    ctx = updated(ctx, budget=budget)
    registry = CapabilityRegistry.standard()
    specs = registry.discover(availability="available")
    people = {
        k: updated(
            p,
            scope=scope,
            issued=NOW,
            expires=end,
            permissions=tuple(sorted({v for s in specs for v in s.permissions}))
            if k == ACT
            else tuple("approve." + s.key.id for s in specs)
            if k == REV
            else p.permissions,
        )
        for k, p in ctrl._people.items()
    }
    v = Vault(
        ctx,
        data.model_dump_json(exclude_computed_fields=True).encode(),
        historical=idx in (3, 4),
    )
    query = QUERIES[idx]
    l, b, ctx = compose(
        db,
        text=query,
        context=ctx,
        vault=v,
        principals=people,
        actor=ACT,
        clock=lambda: NOW,
        policy=ctrl._policy,
        shared=limit,
    )

    def run(cp=None, vault=v):
        return coordinate_offline(
            query,
            ctx,
            ledger=l,
            batch=b,
            vault=vault,
            actor=ACT,
            accountant=ACC,
            checkpoint=cp,
        )

    return l, b, run


def state(db, r):
    with db.begin() as cx:
        args = {"t": r.scope.tenant}
        kinds = (
            cx.execute(
                text("select kind from sg_event where tenant=:t order by seq"), args
            )
            .scalars()
            .all()
        )
        ops = (
            cx.execute(
                text(
                    """select phase,review,actual->>'cost_micros' as paid,actual->>'tasks' as tasks from sg_op where tenant=:t"""
                ),
                args,
            )
            .mappings()
            .all()
        )
        n = cx.scalar(text("select count(*) from sg_analysis where tenant=:t"), args)
        assert all(x["paid"] == "0" for x in ops)
        assert n == kinds.count("analysis_registered")
        return {
            "events": [k for k in kinds if not k.startswith("graph_v")],
            "artifacts": n,
            "ops": list(map(dict, ops)),
        }


@PG
def test_chains(db):
    links = {}
    traces = {}
    for i, q in enumerate(QUERIES):
        try:
            l, b, run = build(db, i, i)
            report = run()
            artifacts = []
            for _ in range(len(b.items)):
                if report.disposition != "approval_required":
                    break
                for r in b.items:
                    if uuid5(r.nonce, r.digest) in report.state.approval:
                        l.apply(REV, r, "grant")
                report = run(report.checkpoint)
                artifacts.extend(report.results)
            traces[q] = {
                "outcome": report.disposition,
                "reason": report.reason,
                "derivations": [
                    {
                        "key": x.capability.id,
                        "digest": x.checksum,
                        "parents": x.parents,
                        "source": x.source.digest,
                        "input_bytes": x.input_bytes,
                        "output_bytes": len(x.output.encode()),
                        "findings": len(json.loads(x.output).get("findings", [])),
                        "groups": len(json.loads(x.output).get("groups", [])),
                    }
                    for x in artifacts
                ],
                "outputs": [
                    [x.capability.id, x.output_digest, len(x.parents), x.provenance]
                    for x in artifacts
                ],
                **state(db, b.items[0]),
            }
            record("chains", traces)
            assert (
                report.disposition == "ready_for_verification"
                and not report.verified
                and not report.simulation
            )
            assert len(artifacts) == len(b.items) and (
                i > 6 or any(x.parents for x in artifacts)
            )
            values = {x.capability.id[4:]: json.loads(x.output) for x in artifacts}
            if i == 0:
                assert values["technical"]["findings"] and values["recommend"]["groups"]
                assert values["report"]["analyses"]["recommend"] == values["recommend"]
            if i == 2:
                assert values["links"]["graph"]["unverified_destinations"] == 1
                assert values["links"]["findings"] and values["recommend"]["groups"]
            if i == 3:
                assert (
                    values["serp"]["business_qualifications"]
                    == values["competitors"]["qualifications"]
                )
            if i == 4:
                assert values["performance"]["metrics"]
            if i == 5:
                assert values["structured"]["findings"]
            if i == 6:
                assert values["report"]["analyses"]["claims"] == values["claims"]
            for parent, child in b.edges:
                x = next(z for z in artifacts if z.task == parent)
                y = next(z for z in artifacts if z.task == child)
                assert x.checksum in y.parents
                links[x.capability.id[4:] + ":" + y.capability.id[4:]] = (
                    x,
                    next(z for z in b.items if z.task == parent),
                    next(z for z in b.items if z.task == child),
                )
            assert run().disposition == "ready_for_verification"
            assert run(vault=None).disposition == "recovery_blocked"
            assert state(db, b.items[0])["artifacts"] == len(b.items)
        except (
            Rejected,
            ValueError,
            KeyError,
            AssertionError,
            TypeError,
            AttributeError,
        ) as exc:
            traces.setdefault(q, {})["error"] = (
                type(exc).__name__ + ":" + str(exc).splitlines()[0][:70]
            )
            record("chains", traces)
    assert not [x for x in traces.values() if "error" in x]
    propagation(links)
    assert {x[0][4:] for t in traces.values() for x in t["outputs"]} == set(a.BINDINGS)


def propagation(links):
    cases = json.loads(
        (Path(__file__).parent / "fixtures/propagation_v1.json").read_text()
    )["cases"]
    registry = CapabilityRegistry.standard()
    rows = []
    for edge, mode, expected in cases:
        obj, r, child = links[edge]
        x = obj
        other = uid(91877)
        now = NOW
        if mode in ("tenant", "property"):
            x = updated(x, scope=updated(x.scope, **{mode: other}))
        if mode in ("task", "operation", "workflow"):
            x = updated(x, **{mode: other})
        if mode == "capability":
            x = updated(x, capability=updated(x.capability, id=child.capability))

        if mode == "revision":
            x = updated(x, revision=x.revision + 1)
        if mode == "chain":
            x = updated(x, parents=("f" * 64,))
        if mode == "conflicting":
            x = updated(x, output="{}")
        if mode == "schema":
            x = updated(x, output_schema=updated(x.output_schema, name="OtherOutput"))
        if mode == "partial":
            x = updated(x, complete=False)
        if mode == "stale":
            now += timedelta(days=3)
        if mode == "future":
            now -= timedelta(seconds=1)
        if mode in ("historical", "synthetic"):
            origin = "historical_fixture" if mode == "historical" else "fixture"
            x = updated(x, source=updated(x.source, origin=origin), provenance=origin)
        try:
            if mode == "version":
                x = updated(
                    x, capability={**x.capability.model_dump(), "version": "2.0.0"}
                )
            validate_link(
                None if mode == "missing" else x,
                r,
                child,
                obj.plan,
                x.source,
                obj.parents,
                now,
                "0" * 64 if mode == "digest" else x.checksum,
                active=mode not in ("superseded", "revoked", "cancelled"),
                registered=mode != "receipt_only",
                registry=registry,
            )
            ok = True
        except (ValueError, KeyError):
            ok = False
        rows.append([edge, mode, expected, ok])
    record("propagation", rows)
    assert all(y == z for _, _, y, z in rows)


WINDOWS = [
    "before",
    "simulate",
    "validate_result",
    "insert",
    "registered",
    "receipt",
    "settle",
    "cancel",
    "recover",
]


def worker(i, point):
    import time

    from sga.orchestration.offline import _Analysis

    db = connect()
    ledger, batch, run = build(db, i)
    original = _Analysis.durable

    def exit_at(self, name):
        if point == "before" and name == "simulate":
            os._exit(72)
        result = original(self, name)
        if name == point:
            os._exit(72)
        return result

    _Analysis.durable = exit_at

    @event.listens_for(db, "after_cursor_execute")
    def interrupt(conn, cursor, stmt, params, context, many):
        if (
            point == "insert"
            and stmt.startswith("insert into sg_analysis")
            or point == "registered"
            and stmt.startswith("insert into sg_event")
            and "analysis_registered" in params.values()
            or point == "receipt"
            and stmt.startswith("insert into sg_receipt")
            or point == "cancel"
            and stmt.startswith("update sg_flow set cancelled")
        ):
            os._exit(72)

    if point.startswith("race"):
        (OUT / point).touch()
        for _ in range(1000):
            if all((OUT / (point[:-1] + str(k))).exists() for k in range(2)):
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("barrier")
    if point == "cancel":
        ledger.apply(ACT, batch.items[0], "cancel")
    else:
        print(run().disposition)


def launch(i, point):
    return subprocess.Popen(
        [sys.executable, "-B", __file__, str(i), point],
        stdout=subprocess.PIPE,
        text=True,
    )


def start(db, i):
    ledger, b, run = build(db, i)
    assert run().disposition == "approval_required"
    ledger.apply(REV, b.items[0], "grant")
    return ledger, b, run


@PG
def test_windows(db):
    rows = {}
    for i, point in enumerate(WINDOWS, 100):
        _ledger, b, run = start(db, i)
        p = launch(i, point)
        p.communicate(timeout=60)
        r = b.items[0]
        before = state(db, r)
        restarted = run()
        after = state(db, r)
        rows[point] = [p.returncode, before, restarted.disposition, after]
        record("interruptions", rows)
    for point, (code, before, status, after) in rows.items():
        assert code == 72, point
        assert before["artifacts"] == int(point == "settle")
        assert after["artifacts"] == int(point in ("settle", "cancel", "recover"))
        assert status == (
            "approval_required" if after["artifacts"] else "reconciliation_required"
        )
        assert after["events"].count("offline_invocation") <= 1
        assert sum(int(x["tasks"]) for x in after["ops"]) == after["artifacts"]


@PG
def test_concurrent(db):
    ledger, b, run = start(db, 120)
    from uuid import uuid4

    gate = "race" + uuid4().hex
    workers = [launch(120, gate + str(k)) for k in range(2)]
    outcomes = [p.communicate(timeout=60)[0].strip() for p in workers]
    s = state(db, b.items[0])
    record("concurrent", [outcomes, s])
    assert all(p.returncode == 0 for p in workers)
    assert s["artifacts"] == 1 and s["events"].count("offline_invocation") == 1
    assert sum(int(x["tasks"]) for x in s["ops"]) == 1
    ledger.apply(ACT, b.items[0], "cancel")
    assert run().disposition == "cancelled"
    assert state(db, b.items[0])["artifacts"] == 1


if __name__ == "__main__":
    worker(int(sys.argv[1]), sys.argv[2])


@PG
def test_receipt_without_evidence(db, monkeypatch):
    from sga.orchestration import offline

    ledger, b, run = start(db, 131)
    r = b.items[0]
    monkeypatch.setattr(offline, "analyze", lambda *args: {"invalid": True})
    report = run()
    assert report.reason == "invalid_output" and not report.results
    assert state(db, r)["ops"][0]["phase"] == "possible"
    ledger.apply(ACC, r, "partial", actual=c.Usage(steps=1), receipt=uid(7077))
    assert state(db, r)["artifacts"] == 0
    ledger.apply(ACC, r, "settle", actual=c.Usage(tasks=1, steps=3), receipt=uid(7078))
    with pytest.raises(Rejected):
        ledger.apply(ACT, b.items[1], "prepare")
    assert run().disposition not in ("ready_for_verification", "approval_required")
    status = state(db, r)
    assert len(status["ops"]) == 1 and status["artifacts"] == 0
    record("receipt_only", status)


@PG
def test_revoked_parent(db):
    ledger, b, run = start(db, 132)
    assert run().disposition == "approval_required"
    ledger.apply(REV, b.items[0], "revoke")
    report = run()
    assert report.disposition == "recovery_blocked" and not report.results
    assert state(db, b.items[0])["artifacts"] == 1


@PG
def test_independent(db):
    ledger, b, run = build(db, 133, 10)
    report = run()
    assert len(report.state.approval) == 2 and not b.edges
    ledger.apply(REV, b.items[0], "deny")
    ledger.apply(REV, b.items[1], "grant")
    after = run()
    record("independent", [after.disposition, state(db, b.items[0])])
    assert after.disposition == "partially_executed"
    assert [x.task for x in after.results] == [b.items[1].task]
