"""Contract fixtures only. No capability invocation."""

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from sga.orchestration import contracts as c
from sga.orchestration.manifests import declarations
from sga.orchestration.registry import CapabilityRegistry


def uid(n):
    return UUID(int=n)


T = datetime(2026, 1, 1, tzinfo=UTC)
END = T + timedelta(hours=1)
V = "1.0.0"
H = "a" * 64
S = c.Scope(
    tenant=uid(1),
    property=uid(2),
    subject=uid(3),
    hosts=("fixture.example",),
    market="in",
    language="en",
)


def base(n):
    return {
        "id": uid(n),
        "scope": S,
        "workflow_id": uid(4),
        "created_at": T,
        "schema_version": V,
    }


def ref(n, name="CrawlResponse"):
    return c.Ref(id=uid(n), scope=S, binding=c.Schema(name=name, version=V), digest=H)


def change(value, **updates):
    return type(value).model_validate({**value.model_dump(), **updates})


def reference(record):
    return c.Ref(
        id=record.id,
        scope=record.scope,
        binding=c.Schema(name=type(record).__name__, version=V),
        digest=sha256(record.model_dump_json().encode()).hexdigest(),
    )


def task(n=11):
    return c.Task(
        **base(n),
        goal="audit",
        capability=c.Key(id="seo.technical", version=V),
        input=ref(100),
        status="ready",
        required=True,
        requirements=(uid(20),),
        approvals=(),
        completion=("verified",),
        attempt=0,
        effect_key=H,
        deadline=END,
        lease_epoch=0,
    )


def edge(n=13, a=11, b=12):
    return c.TaskDependency(
        **base(n),
        source=uid(a),
        target=uid(b),
        kind="success",
        predicate="verified",
        required=True,
    )


def records():
    registry = CapabilityRegistry.standard()
    t = task()
    dep = edge()
    spec = registry.lookup("seo.technical", V)
    objective = c.Objective(
        **base(10),
        origin="operator",
        text="Assess sampled site",
        business="Check landing pages",
        kind="audit",
        targets=(ref(100),),
        questions=("What is missing?",),
        success=("coverage",),
        constraints=("offline",),
        assumptions=(),
        supplied=(),
        ambiguity=(),
    )
    plan = c.ExecutionPlan(
        **base(14),
        objective=objective.id,
        revision=1,
        registry_digest=registry.digest,
        tasks=(t, change(task(12), requirements=(uid(29),), effect_key="b" * 64)),
        dependencies=(dep,),
        budget=uid(15),
        success=objective.success,
        reason="initial",
    )
    state = c.WorkflowState(
        **base(16),
        objective=objective.id,
        plan=reference(plan),
        revision=1,
        status="ready",
        tasks=tuple(
            c.TaskSnapshot(id=x.id, status=x.status, required=True) for x in plan.tasks
        ),
        gaps=(),
        evidence=(),
        approvals=(),
        budget=uid(15),
        results=(),
        checks=(),
        replans=0,
        steps=3,
        cancel_requested=False,
        next_event=4,
        deadline=END,
    )
    req = c.EvidenceRequirement(
        **base(20),
        kind="crawl",
        task=t.id,
        subject=ref(100),
        acceptable_sources=("capture",),
        max_age_s=3600,
        min_quality="direct",
        coverage="complete",
        mandatory=True,
        producers=(c.Key(id="seo.crawl", version=V),),
        conflict_rule="hold",
    )
    ev = c.EvidenceRecord(
        **base(21),
        requirement=req.id,
        kind="observation",
        source_id="capture",
        locator="page.title",
        observed=T,
        acquired=T,
        expires=END,
        payload=ref(100),
        completeness="complete",
        polarity="negative",
        quality="direct",
        parents=(),
        contradicts=(),
        verification="pass",
    )
    refs = (
        change(
            ref(21, "EvidenceRecord"),
            digest=sha256(ev.model_dump_json().encode()).hexdigest(),
        ),
    )
    finding = c.Finding(
        **base(22),
        subject=ref(100),
        type="missing_title",
        epistemic="observation",
        statement="No title in capture",
        evidence=refs,
        counterevidence=(),
        strength="direct",
        limits=("Captured response only",),
        verification="pass",
    )
    rec = c.Recommendation(
        **base(23),
        subject=ref(100),
        kind="technical defect",
        public_category="Implementation-ready correction",
        findings=(finding.id,),
        evidence=refs,
        observed=finding.statement,
        confirmed=True,
        ready=True,
        business=(),
        relevance="Page clarity",
        alternatives=(),
        action="Use corroborated heading",
        prerequisites=("editor_review",),
        mechanism="May improve clarity",
        strength="direct",
        uncertainty=("Outcome unknown",),
        verify=("title",),
        measurement=("recapture",),
        no_intervention="Already corrected",
        priority="High",
        outcome="not verified",
    )
    op = {
        "task": uid(30),
        "actor": uid(5),
        "plan_revision": 1,
        "capability": c.Key(id="seo.discover", version=V),
        "effects": ("external_read", "paid_acquisition"),
        "target": ref(100),
        "digest": H,
        "expires": END,
    }
    policy = c.PolicyDecision(
        **base(24), **op, version=H, disposition="approval", reasons=("paid",)
    )
    approval = c.ApprovalRequest(
        **base(25),
        **op,
        policy=policy.id,
        ceiling=c.Usage(cost_micros=10),
        allowed_role="budget_approver",
        status="pending",
    )
    budget = c.ResourceBudget(
        **base(15),
        limit=c.Usage(tasks=2),
        reserved=c.Usage(tasks=1),
        consumed=c.Usage(),
        unresolved=c.Usage(),
        provider_limits=(),
        deadline=END,
    )
    result = c.ExecutionResult(
        **base(26),
        task=uid(31),
        attempt=1,
        fence=1,
        disposition="success",
        output=ref(101),
        observations=refs,
        usage=c.Usage(tasks=1),
        missing=(),
        output_validity="unknown",
        sufficiency="unknown",
    )
    check = c.VerificationResult(
        **base(27),
        target=ref(101),
        validator=t.capability,
        status="pass",
        checks=(c.Check(id="scope", verdict="pass"),),
        supporting=refs,
        gaps=(),
        reasons=("validated",),
    )
    outcome = c.WorkflowOutcome(
        **base(28),
        objective=objective.id,
        terminal="completed",
        answered=objective.success,
        mandatory=objective.success,
        findings=(finding.id,),
        recommendations=(rec.id,),
        unresolved=(),
        verification=(reference(check),),
        limitations=(),
        usage=result.usage,
        next_steps=(),
    )
    return {
        x.__class__.__name__: x
        for x in (
            objective,
            t,
            dep,
            spec,
            plan,
            state,
            req,
            ev,
            finding,
            rec,
            policy,
            approval,
            budget,
            result,
            check,
            outcome,
        )
    }


@pytest.fixture(scope="module")
def data():
    return records()


def test_all_contracts(data):
    assert len(data) == 16
    c.validate_links(*(x for x in data.values() if isinstance(x, c.Record)))
    for obj in data.values():
        cls = type(obj)
        raw = obj.model_dump_json()
        assert cls.model_validate_json(raw) == obj
        assert cls.model_validate_json(raw).model_dump_json() == raw
        assert cls.model_json_schema()["additionalProperties"] is False
        for bad in ({"schema_version": "2.0.0"}, {"unexpected": 1}):
            with pytest.raises(ValidationError):
                change(obj, **bad)
        for field, desc in cls.model_fields.items():
            if desc.is_required():
                with pytest.raises(ValidationError):
                    cls.model_validate(obj.model_dump(exclude={field}))


@pytest.mark.parametrize(
    "model,bad",
    [
        ("Objective", {"kind": "buy_data"}),
        ("Objective", {"created_at": T.replace(tzinfo=None)}),
        ("Objective", {"id": uid(0)}),
        ("Task", {"status": "done"}),
        ("Task", {"required": 1}),
        ("Task", {"status": "awaiting_approval"}),
        ("Task", {"deadline": T}),
        ("TaskDependency", {"source": uid(12)}),
        ("TaskDependency", {"predicate": "approval"}),
        ("ExecutionPlan", {"revision": 0}),
        ("ExecutionPlan", {"revision": 2}),
        ("ExecutionPlan", {"tasks": (task(), task())}),
        ("ExecutionPlan", {"tasks": (task(), change(task(12), workflow_id=uid(99)))}),
        ("ExecutionPlan", {"dependencies": (edge(b=99),)}),
        ("ExecutionPlan", {"dependencies": (edge(), edge(17))}),
        ("ExecutionPlan", {"dependencies": (edge(), edge(17, 12, 11))}),
        (
            "ExecutionPlan",
            {
                "tasks": tuple(task(i) for i in range(50, 57)),
                "dependencies": tuple(edge(i + 10, i, i + 1) for i in range(50, 56)),
            },
        ),
        (
            "ExecutionPlan",
            {
                "tasks": (
                    task(),
                    change(
                        task(12),
                        scope=change(
                            S,
                            subject=uid(9),
                            hosts=("fixture.example", "other.example"),
                        ),
                    ),
                )
            },
        ),
        ("WorkflowState", {"status": "completed"}),
        ("WorkflowState", {"status": "created"}),
        ("WorkflowState", {"status": "cancelled", "cancel_requested": True}),
        ("EvidenceRecord", {"expires": T}),
        ("EvidenceRecord", {"observed": END}),
        ("EvidenceRecord", {"kind": "verified_outcome"}),
        ("EvidenceRecord", {"completeness": "absent"}),
        ("EvidenceRecord", {"parents": (ref(21),)}),
        ("EvidenceRequirement", {"max_age_s": 0}),
        ("Finding", {"evidence": ()}),
        (
            "Finding",
            {"evidence": (change(ref(80), scope=change(S, property=uid(90))),)},
        ),
        ("Finding", {"subject": change(ref(100), scope=change(S, tenant=uid(99)))}),
        ("Recommendation", {"ready": False}),
        ("Recommendation", {"confirmed": False}),
        ("Recommendation", {"action": None}),
        ("PolicyDecision", {"expires": T}),
        ("PolicyDecision", {"disposition": "allow", "effects": ("destructive",)}),
        ("ApprovalRequest", {"status": "approved"}),
        ("ApprovalRequest", {"decider": uid(7), "decided_at": T}),
        ("ApprovalRequest", {"status": "approved", "decider": uid(5), "decided_at": T}),
        (
            "ApprovalRequest",
            {"status": "approved", "decider": uid(7), "decided_at": END},
        ),
        ("ApprovalRequest", {"allowed_role": "reviewer"}),
        ("ResourceBudget", {"unresolved": c.Usage(tasks=2)}),
        ("ExecutionResult", {"disposition": "failure"}),
        ("ExecutionResult", {"disposition": "partial"}),
        ("ExecutionResult", {"error": "busy"}),
        ("ExecutionResult", {"output": None}),
        ("VerificationResult", {"status": "fail"}),
        ("VerificationResult", {"gaps": (uid(7),)}),
        ("VerificationResult", {"supporting": ()}),
        ("WorkflowOutcome", {"terminal": "running"}),
        ("WorkflowOutcome", {"answered": ()}),
        ("WorkflowOutcome", {"unresolved": (uid(99),)}),
        ("CapabilitySpec", {"retries": 2}),
        ("CapabilitySpec", {"timeout_ms": 0}),
        ("CapabilitySpec", {"owner": "GEO"}),
        ("CapabilitySpec", {"effects": ("external_modify",)}),
        ("CapabilitySpec", {"effects": ("paid_acquisition",)}),
        ("CapabilitySpec", {"external": ("crawler",)}),
        ("CapabilitySpec", {"effects": ("destructive",)}),
    ],
)
def test_invalid(data, model, bad):
    with pytest.raises(ValidationError):
        change(data[model], **bad)


def test_budget_exact():
    for name in c.Usage.model_fields.keys() - {"currency"}:
        for bad in (-1, True, "1", 0.5, float("inf"), float("nan")):
            with pytest.raises(ValidationError):
                c.Usage(**{name: bad})
    assert c.Usage().cost_micros == 0
    with pytest.raises(ValidationError):
        c.Usage(currency="EUR")


def test_scope_links(data):
    f = data["Finding"]
    with pytest.raises(ValueError):
        c.validate_links(f, change(data["EvidenceRecord"], locator="changed"))
    with pytest.raises(ValueError):
        c.validate_links(f, f)
    with pytest.raises(ValueError):
        c.validate_links(
            data["Task"], change(data["EvidenceRequirement"], task=uid(90))
        )
    for update in (
        {"task": uid(45)},
        {"plan_revision": 2},
        {"digest": "d" * 64},
        {"actor": uid(9)},
        {"target": ref(98)},
        {"effects": ("paid_acquisition",)},
        {"capability": task().capability},
    ):
        with pytest.raises(ValueError):
            change(data["ApprovalRequest"], **update).validate_binding(
                data["PolicyDecision"]
            )


def test_inventory(data):
    a = CapabilityRegistry.standard()
    b = CapabilityRegistry()
    for spec in reversed(declarations()):
        b.register(spec)
    assert a.digest == b.digest and a.discover() == b.discover()
    assert len(a.discover(owner="SEO")) == 27
    assert not a.discover(owner="GEO") and not a.discover(owner="AEO")
    assert {x.key.id for x in a.discover(effect="paid_acquisition")} == {
        "seo.content",
        "seo.page",
        "seo.discover",
        "seo.linksource",
    }
    assert {x.key.id for x in a.candidates("map_query")} == {
        "seo.intent",
        "seo.purpose",
        "seo.alignment",
        "seo.recommend",
    }
    for spec in a.discover():
        assert spec in a.discover(availability=spec.availability)
        assert (spec in a.candidates(spec.objectives[0])) == (
            spec.availability == "available"
        )
        if spec.availability == "conditional":
            assert "adapter_review" in spec.preconditions
    a.validate_plan(data["ExecutionPlan"])
    for bad in (
        {"capability": c.Key(id="seo.crawl", version=V)},
        {"input": ref(100, "WrongSchema")},
        {"requirements": ()},
    ):
        with pytest.raises(ValueError):
            a.validate_plan(
                change(data["ExecutionPlan"], tasks=(change(task(), **bad), task(12)))
            )


def test_closed_registry(data):
    a, b = CapabilityRegistry(), CapabilityRegistry()
    spec = data["CapabilitySpec"]
    a.register(spec)
    assert not b.discover()
    with pytest.raises(KeyError):
        a.lookup("seo.unknown", V)
    for version in ("1", "1.0.1", "2.0.0", "latest", "1.0.0-beta"):
        with pytest.raises(ValueError):
            a.lookup("seo.technical", version)
    with pytest.raises(ValueError):
        a.register(spec)
    for bad in (
        {"description": "tampered"},
        {"output_schema": c.Schema(name="Unexpected", version=V)},
        {"key": c.Key(id="seo.new", version=V)},
    ):
        with pytest.raises(ValueError):
            b.register(change(spec, **bad))
    for name in ("seo.publish", "seo.conversion", "seo.crawl"):
        original = CapabilityRegistry.standard().lookup(name, V)
        with pytest.raises(ValueError):
            b.register(
                change(
                    original,
                    availability="available",
                    effects=("local_read",),
                    external=(),
                )
            )
    with pytest.raises(ValueError):
        c.Schema(name="os.system", version=V)
    with pytest.raises(ValueError):
        spec.resources.tasks = 12
    returned = a.lookup("seo.technical", V)
    object.__setattr__(returned.resources, "tasks", 100)
    assert a.lookup("seo.technical", V).resources.tasks == 1
    with pytest.raises(ValueError):
        b.register(returned)


def test_scenarios(data):
    # SGA-004 walkthroughs 01, 03, 10, 13, 16, 18 through 21, 23, 24.
    assert data["ExecutionPlan"].tasks[0].goal == "audit"
    decline = change(
        data["Objective"],
        kind="traffic_decline",
        text="Investigate declining clicks",
        success=("comparison",),
    )
    ambiguous = change(
        decline,
        kind="map_query",
        ambiguity=("Which task?",),
        success=("classification",),
    )
    assert ambiguous.ambiguity and decline.kind != ambiguous.kind
    gap = change(data["WorkflowState"], status="awaiting_evidence", gaps=(uid(20),))
    assert gap.gaps and not gap.evidence
    denied = change(
        data["PolicyDecision"], disposition="deny", reasons=("unassigned_property",)
    )
    with pytest.raises(ValueError):
        data["ApprovalRequest"].validate_binding(denied)
    timeout = change(
        data["ExecutionResult"],
        disposition="unknown",
        output=None,
        error="provider_timeout",
        usage=c.Usage(api_calls=1),
    )
    interrupted = change(gap, checkpoint=ref(300, "Checkpoint"))
    assert interrupted.checkpoint and timeout.disposition == "unknown"
    held = c.Usage(cost_micros=100)
    exhausted = change(
        data["ResourceBudget"], limit=held, reserved=c.Usage(), unresolved=held
    )
    with pytest.raises(ValueError):
        change(exhausted, reserved=c.Usage(cost_micros=1))
    assert (
        change(
            data["ApprovalRequest"], status="rejected", decider=uid(8), decided_at=T
        ).status
        == "rejected"
    )
    partial = change(
        data["WorkflowOutcome"],
        terminal="partially_completed",
        mandatory=("coverage", "comparison"),
        unresolved=gap.gaps,
        limitations=("Partial crawl",),
    )
    assert partial.unresolved and partial.answered
    assert "authorization" not in data["Recommendation"].model_fields_set
    assert data["ExecutionResult"].output_validity == "unknown"


def test_existing_categories(data):
    from sga.keyword_audit import decisions as d

    for category, kind in (
        (d.UNKNOWN, "insufficient"),
        (d.NONE, "no action"),
        (d.STRATEGY, "optimization"),
        (d.CONTENT, "optimization"),
        (d.REVIEW, "availability"),
        (d.REVIEW, "restriction"),
        (d.REVIEW, "content defect"),
        (d.REVIEW, "review"),
        (d.EXPERIMENT, "experiment"),
        (d.DEFECT, "technical defect"),
        (d.READY, "technical defect"),
    ):
        change(
            data["Recommendation"],
            public_category=category,
            kind=kind,
            ready=category == d.READY,
            confirmed=kind.endswith("defect"),
            action=None if category == d.NONE else "Review",
        )


def test_cold_import_without_effects():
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


def test_terminal_and_plan_binding(data):
    state = data["WorkflowState"]
    with pytest.raises(ValueError):
        c.validate_links(change(state, budget=uid(992)), data["ExecutionPlan"])
    complete = change(
        state,
        status="completed",
        checks=(reference(data["VerificationResult"]),),
        tasks=tuple(change(t, status="completed") for t in state.tasks),
    )
    c.validate_links(complete, data["ExecutionPlan"], data["VerificationResult"])
    with pytest.raises(ValueError):
        change(complete, gaps=(uid(20),))
    with pytest.raises(ValueError):
        c.validate_links(
            data["WorkflowOutcome"],
            change(data["VerificationResult"], reasons=("other",)),
        )


def test_evidence_derivation(data):
    captured = data["EvidenceRecord"]
    derived = change(
        captured,
        id=uid(99),
        kind="inference",
        parents=(reference(captured),),
        verification="unknown",
    )
    c.validate_links(derived, captured)
    absent = change(
        captured, completeness="absent", polarity="absent", verification="unknown"
    )
    assert absent.polarity != captured.polarity
    with pytest.raises(ValueError):
        c.validate_links(derived, absent)
