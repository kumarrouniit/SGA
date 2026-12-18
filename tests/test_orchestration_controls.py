"""Synthetic authority only. No application service imports."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from uuid import UUID

from test_orchestration_interpreter import context
from test_orchestration_planner import with_records

from sga.orchestration import contracts as c
from sga.orchestration.authorization import Controls
from sga.orchestration.control_models import (
    Attestation,
    Principal,
    Quote,
    Request,
    updated,
)
from sga.orchestration.planner import plan
from sga.orchestration.registry import CapabilityRegistry

REG = CapabilityRegistry.standard()
POL = "b" * 64
ACT, REV, ACC = object(), object(), object()


def uid(n):
    return UUID(int=n)


def race(a, b):
    gate = Barrier(2)

    def call(fn):
        gate.wait(timeout=5)
        return fn()

    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(call, (a, b)))


def setup(name, case):
    ctx = context()
    scope = ctx.scope
    now = ctx.clock
    clock = [now]
    end = now + timedelta(hours=1)
    spec = REG.lookup(
        "seo." + ("technical" if case == "unsupported" else name), "1.0.0"
    )
    paid = "paid_acquisition" in spec.effects
    conditional = spec.availability == "conditional"
    u = updated(
        spec.resources,
        steps=7,
        revisions=1,
        wall_ms=5000,
        cost_micros=71 if paid else 0,
        crawl_ms=300 if name == "crawl" else 0,
        proposals=int(name == "page"),
        tokens_in=10 if name == "page" else 0,
        tokens_out=10 if name == "page" else 0,
    )
    budget = c.ResourceBudget(
        **ctx.base("budget"),
        limit=updated(u, cost_micros=0 if case == "zero" else u.cost_micros),
        consumed=c.Usage(tasks=int(case == "limit")),
        reserved=c.Usage(),
        unresolved=c.Usage(),
        provider_limits=(),
        deadline=end,
    )
    p = Principal(
        actor=uid(10),
        session=uid(11),
        scope=scope,
        authenticated=case != "anonymous",
        source="synthetic",
        role="admin",
        permissions=() if case == "permission" else spec.permissions,
        denies=spec.permissions if case == "explicit" else (),
        effects=spec.effects,
        policy=POL,
        issued=now + timedelta(seconds=int(case == "future")),
        expires=end,
    )
    reviewer = updated(
        p,
        actor=uid(12),
        session=uid(13),
        role="budget_approver" if paid else "reviewer",
        permissions=("approve." + spec.key.id,),
    )
    accountant = updated(
        p, actor=uid(14), session=uid(15), role="accountant", permissions=("settle",)
    )
    bindings = []
    quotes = []
    for i in range(2 if case == "race" else 1):
        proposal = None
        target = uid(55 + i)
        params = "e" * 64
        pd = "c" * 64
        if not conditional and case != "unsupported":
            text = (
                {
                    "technical": "technical SEO",
                    "links": "internal links",
                    "performance": "page speed",
                    "onpage": "page titles",
                    "structured": "schema markup",
                    "claims": "validate claims",
                    "report": "SEO report",
                    "backlinks": "backlinks",
                    "recommend": "recommend improvements",
                    "competitors": "compare competitors",
                    "intent": 'intent "boots"',
                    "keywords": "keyword research",
                    "serp": "SERP",
                }[name]
                + " "
                + str(i)
            )
            proposal = plan(
                text,
                with_records(
                    updated(ctx, budget=updated(budget, consumed=c.Usage())),
                    text,
                    spec.evidence + (("findings",) if name == "recommend" else ()),
                ),
                REG,
            )
            assert not proposal.authorized and proposal.status == "valid", (
                name,
                case,
                proposal.status,
            )
            task = proposal.plan.tasks[0]
            target = task.id
            params = task.input.digest
            pd = sha256(proposal.plan.model_dump_json().encode()).hexdigest()
        refs = tuple(
            c.Ref(
                id=ctx.identity(spec.evidence[j]),
                scope=scope,
                binding=c.Schema(name="Capture", version="1.0.0"),
                digest="a" * 64,
            )
            for j in range(len(spec.evidence))
        )
        r = Request(
            scope=scope,
            actor=p.actor,
            session=p.session,
            workflow=ctx.workflow_id,
            task=target,
            revision=1,
            plan_digest=pd,
            capability="seo." + name,
            version="1.0.0",
            registry=REG.digest,
            policy=POL,
            params=params,
            effects=spec.effects,
            ceiling=u,
            depth=7 if case == "depth" else 1,
            nonce=uid(30 + i),
            provider=spec.external[0] if spec.external else None,
            evidence=refs,
        )
        bindings.append(
            Attestation(
                request=r,
                proposal=proposal,
                adapter=case != "adapter",
                prerequisites=spec.preconditions,
                evidence_labels=() if case == "evidence" else spec.evidence,
                expires=end,
            )
        )
        if paid:
            quotes.append(
                Quote(
                    id=uid(40 + i),
                    scope=scope,
                    operation=r.digest if case != "substitution" else POL,
                    provider=r.provider,
                    unit="request",
                    quantity=2 if case == "quantity" else 1,
                    maximum=None if case == "unknown_cost" else 71,
                    source="estimate" if case == "untrusted" else "synthetic",
                    pricing="1.0.0",
                    issued=now - timedelta(seconds=1),
                    expires=now if case == "stale_quote" else end,
                )
            )
    engine = Controls(
        clock=lambda: clock[0],
        principals={ACT: p, REV: reviewer, ACC: accountant},
        budget=budget,
        policy=POL,
        bindings=bindings,
        quotes=quotes,
    )
    return engine, bindings, clock, paid, conditional


def exercise(name, case):
    e, bindings, clock, paid, conditional = setup(name, case)
    r = bindings[0].request
    if case == "revoked":
        e.revoke_session(ACT)
    if case == "expired":
        clock[0] += timedelta(hours=1)
    if case in ("tenant", "property"):
        r = updated(r, scope=updated(r.scope, **{case: uid(90)}))
    for key, value in {
        "policy": "f" * 64,
        "registry": "f" * 64,
        "version": "2.0.0",
        "effects": ("destructive",),
        "foreign_task": uid(45),
    }.items():
        if case == key:
            r = updated(r, **{"task" if key == "foreign_task" else key: value})

    def get(req):
        return e.evaluate(
            ACT,
            req,
            quote_id=uid(req.nonce.int + 10) if paid and case != "missing" else None,
            reserve=True,
        )

    if conditional:
        for item in bindings:
            d = get(item.request if case == "race" else r)
            if d.reason != "approval" or case == "pending":
                return d.reason
            if case == "forged":
                return e.review(object(), r, "granted")
            assert e.review(
                REV, item.request, "denied" if case == "rejected" else "granted"
            ) in ("denied", "granted")
        if case == "withdrawn":
            e.review(REV, r, "revoked")
        if case == "elapsed":
            clock[0] += timedelta(minutes=5)
        if case == "changed":
            r = updated(r, params=POL)
        if case == "revision":
            r = updated(r, revision=2)
    if case in ("race", "concurrent"):
        pair = race(lambda: get(r).reason, lambda: get(bindings[-1].request).reason)
        assert pair.count("allowed") == 1 and e.usage()["tasks"]["reserved"] == 1
        pair.remove("allowed")
        return pair[0]
    d = get(r)
    if d.reason != "allowed":
        assert not e.usage()["tasks"]["reserved"]
        return d.reason
    assert not d.dispatchable and e.revalidate(ACT, d)
    if case == "duplicate":
        return get(r).reason
    if case == "unauthorized":
        answer = e.settle(ACT, r, "consume", r.ceiling)
        assert not e.usage()["tasks"]["consumed"]
        return answer
    if case == "release":
        return e.settle(ACC, r, "release")
    if case == "partial":
        return e.settle(ACC, r, "consume", updated(r.ceiling, wall_ms=1))
    if case == "overrun":
        result = e.settle(
            ACC, r, "consume", updated(r.ceiling, cost_micros=r.ceiling.cost_micros + 3)
        )
        assert e.usage()["cost_micros"]["remaining"] == -3
        return result
    if case in ("unknown", "late"):
        assert e.revalidate(ACT, d, mark_possible=True)
        assert e.settle(ACC, r, "release") == "conflict"
        assert e.settle(ACC, r, "unknown") == "unresolved"
        assert e.usage()["tasks"]["unresolved"] == 1
        assert get(r).reason == "replay"
        if case == "late":
            result = e.settle(ACC, r, "reconcile", r.ceiling)
            assert e.settle(ACC, r, "reconcile", r.ceiling) == "replay"
            return result
        return "unresolved"
    return d.reason


def benchmark():
    rows = json.loads(
        Path(__file__)
        .with_name("fixtures")
        .joinpath("control_policy_v1.json")
        .read_text()
    )["rows"]
    assert len({(r["name"], r["test"]) for r in rows}) == 197
    return [dict(row, actual=exercise(row["name"], row["test"])) for row in rows]


def test_control_matrix():
    assert not [r for r in benchmark() if r["reason"] != r["actual"]]


def test_release_consume():
    e, b, clock, _, _ = setup("technical", "valid")
    r = b[0].request
    d = e.evaluate(ACT, r, reserve=True)
    assert not e.revalidate(ACT, updated(d, reservation=uid(400)))
    outcomes = race(
        lambda: e.settle(ACC, r, "release"),
        lambda: e.settle(ACC, r, "consume", r.ceiling),
    )
    assert "replay" in outcomes and not e.revalidate(ACT, d)
    assert e.usage()["tasks"]["reserved"] == 0
    clock[0] -= timedelta(seconds=1)
    assert e.evaluate(ACT, r).reason == "clock"


def test_paid_authority():
    e, b, clock, _, _ = setup("linksource", "valid")
    r = b[0].request
    assert e.evaluate(ACT, r, quote_id=uid(40)).reason == "approval"
    assert e.review(ACT, r, "granted") == "authority"
    assert e.review(REV, updated(r, ceiling=c.Usage()), "granted") == "binding"
    assert e.review(REV, r, "granted") == "granted"
    d = e.evaluate(ACT, r, quote_id=uid(40), reserve=True)
    assert e.review(REV, r, "revoked") == "revoked"
    assert not e.revalidate(ACT, d)
    assert "params" not in e.events()[0].model_dump_json()
    clock[0] += timedelta(minutes=5)
    assert e.settle(ACC, r, "release") == "expired"


def test_scope_and_clock():
    e, b, clock, _, _ = setup("technical", "valid")
    r = b[0].request
    foreign = updated(r.evidence[0], scope=updated(r.scope, property=uid(75)))
    assert e.evaluate(ACT, updated(r, evidence=(foreign,))).reason == "scope"
    assert (
        e.evaluate(
            ACT, updated(r, evidence=(updated(r.evidence[0], digest=POL),))
        ).reason
        == "binding"
    )
    grant = e.evaluate(ACT, r, reserve=True)
    clock[0] += timedelta(seconds=5)
    assert not e.revalidate(ACT, grant)


def test_unknown_and_overrun():
    e, b, _, _, _ = setup("page", "valid")
    r = b[0].request
    e.evaluate(ACT, r, quote_id=uid(40))
    e.review(REV, r, "granted")
    d = e.evaluate(ACT, r, quote_id=uid(40), reserve=True)
    assert e.revalidate(ACT, d, mark_possible=True)
    assert e.settle(ACC, r, "unknown") == "unresolved"
    assert e.settle(ACT, r, "reconcile", c.Usage()) == "authority"
    assert e.usage()["cost_micros"]["unresolved"] == 71
    assert (
        e.settle(ACC, r, "reconcile", updated(r.ceiling, cost_micros=75)) == "overrun"
    )
    assert e.usage()["cost_micros"]["consumed"] == 75
    assert e.settle(ACC, r, "release") == "replay"


def test_invalidated():
    e, b, _, _, _ = setup("crawl", "valid")
    r = b[0].request
    assert e.evaluate(ACT, r).reason == "approval"
    assert e.review(REV, r, "invalidated") == "invalidated"
    assert e.evaluate(ACT, r, reserve=True).reason == "invalidated"
    assert e.usage()["pages"]["reserved"] == 0


# Control probes, indexed by SGA-004 scenario number, not simulated SEO outputs.
PROBES = [
    ("technical", "valid", "allowed"),
    ("technical", "effects", "effect"),
    ("performance", "evidence", "prerequisite"),
    ("links", "evidence", "prerequisite"),
    ("technical", "permission", "permission"),
    ("conversion", "unsupported", "unsupported"),
    ("links", "property", "scope"),
    ("linksource", "pending", "approval"),
    ("technical", "evidence", "prerequisite"),
    ("links", "evidence", "prerequisite"),
    ("publish", "unsupported", "unsupported"),
    ("crawl", "evidence", "prerequisite"),
    ("performance", "evidence", "prerequisite"),
    ("technical", "evidence", "prerequisite"),
    ("links", "valid", "allowed"),
    ("linksource", "unknown", "unresolved"),
    ("crawl", "explicit", "denied"),
    ("crawl", "partial", "partial"),
    ("page", "zero", "capacity"),
    ("crawl", "release", "released"),
    ("technical", "property", "scope"),
    ("page", "effects", "effect"),
    ("linksource", "rejected", "denied"),
    ("linksource", "late", "reconciled"),
    ("technical", "adapter", "prerequisite"),
    ("crawl", "pending", "approval"),
]


def scenarios():
    return [
        {"id": i, "name": n, "condition": t, "expected": v, "actual": exercise(n, t)}
        for i, (n, t, v) in enumerate(PROBES, 1)
    ]


def test_scenarios_controls():
    assert all(x["expected"] == x["actual"] for x in scenarios())


if __name__ == "__main__":
    Path(sys.argv[1]).with_name("scenarios.json").write_text(json.dumps(scenarios()))
    Path(sys.argv[1]).write_text(json.dumps(benchmark(), indent=2))


def test_control_import():
    # Fresh isolated Python interpreter. Fail on attempted effects, even caught ones.
    script = r"""
import os, sys, threading
sys.path.insert(0,sys.argv[1])
events=[]
def deny(name):
    events.append(name)
    raise AssertionError(name)
def audit(event,args):
    if event.startswith(("socket.connect","socket.bind","socket.getaddrinfo","subprocess.","sqlite3.","os.system","os.posix_spawn","os.fork","os.putenv","os.unsetenv","os.mkdir","os.remove","os.rename")):
        deny(event)
    if event=="open":
        if args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC) or (not str(args[0]).endswith(("/secrets.py","/secrets.cpython-312.pyc")) and any(x in str(args[0]).lower() for x in ("/.env","credential","secret","/grants","/.aws","/.pgpass"))):
            deny(event)
def guard_env(self,key):
    if any(k in str(key).upper() for k in ("SGA_","DATABASE","CLAUDE","ANTHROPIC","DATAFORSEO","GOOGLE","TOKEN","PASSWORD","SECRET","API_KEY","PGHOST")):
        deny("operational configuration")
    return original(self,key)
original=type(os.environ).__getitem__
type(os.environ).__getitem__=guard_env
threading.Thread.start=lambda *args:deny("worker")
sys.addaudithook(audit)
from sga.orchestration.registry import CapabilityRegistry
from sga.orchestration.authorization import Controls
from sga.orchestration.control_models import Request
registry=CapabilityRegistry.standard()
assert len(registry.discover())==27
registry.candidates("audit")
registry.lookup("seo.crawl","1.0.0")
assert not events
assert not any(k.startswith(("anthropic","psycopg","sqlalchemy","sga.config","sga.api","sga.agents","sga.database","sga.crawler","sga.llm","sga.provider","sga.keyword_audit","sga.search_console")) for k in sys.modules)
"""
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            script,
            str(Path(__file__).resolve().parents[1] / "src"),
        ],
        check=True,
        timeout=30,
    )
