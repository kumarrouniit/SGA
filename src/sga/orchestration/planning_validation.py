"""Pure metadata checks. No dereference or runtime reservation."""

from . import contracts as c
from .planning_models import RULES, Context, Interpretation, Need


def evaluate_need(label, optional, producers, ctx: Context, request: Interpretation):
    states = set()
    matches = []
    for item in ctx.inventory:
        if item.label != label:
            continue
        row = item.record
        if (
            row.scope != ctx.scope
            or row.payload.scope != ctx.scope
            or item.subject_key != request.subject_key
        ):
            states.add("incompatible")
        elif row.contradicts:
            states.add("contradictory")
        elif (
            row.expires <= ctx.clock
            or (ctx.clock - row.observed).total_seconds() > 86400
        ):
            states.add("stale")
        elif (
            row.acquired > ctx.clock
            or row.created_at > ctx.clock
            or row.observed > ctx.clock
            or row.verification != "pass"
            or row.completeness != "complete"
            or row.quality not in ("direct", "high")
            or row.polarity == "unknown"
            or row.kind
            not in ("observation", "business", "source_statement", "verified_outcome")
            or item.resolved_digest != row.payload.digest
        ):
            states.add("unverified")
        else:
            matches.append(row.id)
            states.add("supplied")
    status = next(
        (
            x
            for x in (
                "contradictory",
                "supplied",
                "unverified",
                "stale",
                "incompatible",
            )
            if x in states
        ),
        "missing",
    )
    return Need(
        label=label,
        status=status,
        optional=optional,
        matches=tuple(sorted(matches)) if status == "supplied" else (),
        producers=tuple(c.Key(id="seo." + x, version=RULES) for x in producers),
    )


def check_bounds(ctx, request, specs, depth):
    # Serial proposal. Declared local resource floors and worst-case timeouts only.
    n = len(specs)
    estimate = c.Usage(
        tasks=n,
        revisions=1,
        steps=4 + 3 * n,
        concurrent=1,
        wall_ms=sum(x.timeout_ms for x in specs),
    )
    blocked = []
    limit = c.Usage(tasks=24, revisions=3, steps=128, concurrent=2, wall_ms=900000)
    bounds = {"depth": ctx.max_depth}
    for fact in request.facts:
        if fact.source == "constraint" and fact.field != "offline":
            bounds[fact.field] = min(bounds.get(fact.field, 2**63 - 1), int(fact.value))
    if depth > bounds["depth"]:
        blocked.append("depth")
    for key in c.Usage.model_fields:
        if key == "currency":
            continue
        amount = getattr(estimate, key)
        if amount > min(getattr(limit, key), bounds.get(key, 2**63 - 1)):
            blocked.append(key)
    if ctx.budget:
        b = ctx.budget
        if not b.limit.covers(b.reserved, b.consumed, b.unresolved, estimate):
            blocked.append("remaining_budget")
        if (
            b.created_at > ctx.clock
            or (b.deadline - ctx.clock).total_seconds() * 1000 < estimate.wall_ms
        ):
            blocked.append("deadline")
    return estimate, tuple(blocked)


def check_plan(plan, request, registry, requirements, edges):
    registry.validate_plan(plan)
    c.validate_links(request.objective, plan, *plan.tasks, *requirements)
    tasks = {t.id: t for t in plan.tasks}
    actual = {
        (tasks[e.source].capability.id, tasks[e.target].capability.id)
        for e in plan.dependencies
    }
    c.require(
        actual == {("seo." + a, "seo." + b) for a, b in edges}, "dependency mismatch"
    )
    for task in plan.tasks:
        spec = registry.lookup(task.capability.id, task.capability.version)
        c.require(
            spec.effects == ("local_read",)
            and task.status in ("created", "awaiting_evidence"),
            "non-analytical task",
        )
        required = {r.kind for r in requirements if r.task == task.id and r.mandatory}
        c.require(set(spec.evidence) <= required, "evidence binding")
