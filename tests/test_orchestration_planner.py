"""Synthetic, offline benchmark scorer. Run as a script to save predictions."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from test_orchestration_interpreter import context

from sga.orchestration import contracts as c
from sga.orchestration.interpreter import interpret
from sga.orchestration.planner import plan
from sga.orchestration.planning_models import InventoryItem, Proposal
from sga.orchestration.registry import CapabilityRegistry


def replace(obj, **kwargs):
    return type(obj).model_validate({**obj.model_dump(), **kwargs})


def with_records(ctx, text, labels):
    key = interpret(text, ctx).subject_key
    items = []
    for i, label in enumerate(labels):
        payload = c.Ref(
            id=UUID(int=200 + i),
            scope=ctx.scope,
            binding=c.Schema(name="Capture", version="1.0.0"),
            digest="a" * 64,
        )
        record = c.EvidenceRecord(
            **ctx.base(label),
            requirement=UUID(int=99),
            kind="observation",
            source_id="fixture",
            locator="synthetic",
            observed=ctx.clock,
            acquired=ctx.clock,
            expires=ctx.clock.replace(year=2027),
            payload=payload,
            completeness="complete",
            polarity="positive",
            quality="direct",
            parents=(),
            contradicts=(),
            verification="pass",
        )
        items.append(
            InventoryItem(
                label=label,
                subject_key=key,
                record=record,
                resolved_digest=payload.digest,
            )
        )
    return replace(ctx, inventory=tuple(items))


def test_plan():
    ctx = context()
    p = plan("Full SEO audit", ctx)
    assert len(p.plan.tasks) == 7 and len(p.plan.dependencies) == 6
    assert p.status == "evidence_blocked" and not p.authorized
    assert (
        p
        == plan(" Full  SEO audit ", ctx)
        == Proposal.model_validate_json(p.model_dump_json())
    )
    assert len(plan("Technical SEO and technical SEO", ctx).plan.tasks) == 1
    assert plan("Technical SEO and publish changes", ctx).status == "partial"
    assert plan("Full SEO audit max 3 tasks", ctx).status == "resource_blocked"
    assert plan("Full SEO audit", replace(ctx, max_depth=1)).resource_blocks == (
        "depth",
    )
    assert (
        plan(
            "Technical SEO",
            replace(
                ctx,
                budget=c.ResourceBudget(
                    **ctx.base("budget"),
                    limit=c.Usage(),
                    consumed=c.Usage(),
                    reserved=c.Usage(),
                    unresolved=c.Usage(),
                    provider_limits=(),
                    deadline=ctx.clock.replace(year=2027),
                ),
            ),
        ).status
        == "resource_blocked"
    )


def test_inventory():
    text = "Technical SEO"
    ctx = with_records(context(), text, ["crawl"])
    assert plan(text, ctx).status == "valid"
    item = ctx.inventory[0]
    for altered, status in [
        (replace(item, resolved_digest=None), "unverified"),
        (replace(item, subject_key=None), "incompatible"),
        (
            replace(
                item, record=replace(item.record, observed=ctx.clock.replace(year=2025))
            ),
            "stale",
        ),
        (
            replace(
                item, record=replace(item.record, contradicts=(item.record.payload,))
            ),
            "contradictory",
        ),
    ]:
        assert plan(text, replace(ctx, inventory=(altered,))).needs[0].status == status


def score(row, r):
    text = row["text"]
    ctx = context(row["scope"])
    p = plan(text, with_records(ctx, text, row["have"]), r)
    i = p.interpretation
    tasks = {t.id: t.capability.id[4:] for t in p.plan.tasks} if p.plan else {}
    observed = {
        "families": i.families,
        "interpretation": i.disposition,
        "questions": [q.field for q in i.questions if q.blocking],
        "unsupported": i.unsupported,
        "required": list(tasks.values()),
        "conditional": [a.key.id[4:] for a in p.conditional],
        "planning": p.status,
        "gaps": [x.label for x in p.needs if not x.optional and x.status != "supplied"],
        "edges": [tasks[e.source] + ">" + tasks[e.target] for e in p.plan.dependencies]
        if p.plan
        else [],
        "fields": {f.field: f.value for f in i.facts if f.source != "trusted"},
    }
    exp = row["expected"]
    assert not set(tasks.values()).intersection(exp["prohibited"])
    assert not p.authorized
    if p.plan:
        r.validate_plan(p.plan)
        assert ctx.scope == p.plan.scope and all(
            t.scope == ctx.scope for t in p.plan.tasks
        )
        assert not p.resource_blocks and p.estimate.tasks <= 24
    return dict(row, observed=observed)


def evaluate(name):
    r = CapabilityRegistry.standard()
    rows = json.loads(
        (Path(__file__).parent / "fixtures" / (name + "_v1.json")).read_text()
    )["rows"]
    assert len({(x["text"], x["scope"]) for x in rows}) == len(rows)
    return [score(x, r) for x in rows]


@pytest.mark.parametrize("name", ["objectives", "planning"])
def test_benchmark(name):
    rows = evaluate(name)
    assert all(set(x["observed"]["edges"]) == set(x["expected"]["edges"]) for x in rows)
    assert all(
        not x["observed"]["required"]
        for x in rows
        if x["expected"]["interpretation"] in ("conflicting", "unsupported")
    )


if __name__ == "__main__":
    for name in ("objectives", "planning"):
        Path("../results/" + name + ".json").write_text(
            json.dumps(evaluate(name), indent=2)
        )
