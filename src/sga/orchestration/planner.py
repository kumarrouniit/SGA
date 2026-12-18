"""Compile a bounded analytical proposal. There is no execution entry point."""

from datetime import UTC, timedelta

from . import contracts as c
from .interpreter import interpret
from .planning_models import RULES, Conditional, Context, Proposal, Selection, digest
from .planning_rules import RULEBOOK
from .planning_validation import check_bounds, check_plan, evaluate_need
from .registry import CapabilityRegistry


def sources(label, families):
    if label in ("crawl", "page", "index", "scoped_page", "owned_crawl"):
        return ("crawl",)
    if label == "observations":
        return tuple(
            x
            for f, x in (
                ("backlink", "linksource"),
                ("serp", "discover"),
                ("ranking", "discover"),
            )
            if f in families
        )
    return {
        "history": ("history", "search"),
        "measurements": ("measure",),
        "cohort": ("discover",),
        "post_capture": ("recheck",),
    }.get(label, ())


def plan(
    text: str,
    context: Context,
    registry: CapabilityRegistry | None = None,
    *,
    supplement=False,
) -> Proposal:
    ctx = Context.model_validate(context)
    request = interpret(text, ctx)
    catalog = registry if registry is not None else CapabilityRegistry.standard()
    meta = {"interpretation": request, "registry_digest": catalog.digest}
    obj = request.objective
    if not obj:
        return Proposal(
            **meta,
            status="clarification_blocked" if request.questions else "unsupported",
            omissions=("No sufficiently specified and scoped objective.",),
        )
    families = request.families
    notes = list(dict.fromkeys(RULEBOOK[f].note for f in families))
    notes.append(
        "Metadata only. Input bindings, runtime authority, evidence truth and actual costs remain unverified."
    )
    if "verify" in families:
        notes.append(
            "The recheck capability is conditional. No implementation or outcome is certified."
        )
    specs = {}
    reasons = {}
    labels = {}
    edges = set()
    omissions = [f"Unsupported: {x}" for x in request.unsupported]
    for family in families:
        rule = RULEBOOK[family]
        extra = (
            ("technical",)
            if supplement and family == "recommend" and "mapping" in families
            else ()
        )
        for name in (*rule.tools, *extra):
            try:
                spec = catalog.lookup("seo." + name, RULES)
            except KeyError:
                return Proposal(
                    **meta,
                    status="unsupported",
                    omissions=(f"Missing reviewed capability seo.{name}",),
                )
            if spec.availability != "available" or spec.effects != ("local_read",):
                return Proposal(
                    **meta,
                    status="unsupported",
                    omissions=(f"Not a static candidate: {name}",),
                )
            specs[name] = spec
            reasons.setdefault(name, []).append(family)
            labels.setdefault(name, dict.fromkeys(spec.evidence)).update(
                dict.fromkeys(rule.extra)
            )
        if family == "audit":
            edges.update((n, "recommend") for n in rule.tools if n != "recommend")
        if family in ("mapping", "cannibalization"):
            edges.update((n, "alignment") for n in rule.tools if n != "alignment")
    # These edges require verified upstream observations. They do not synthesize missing report inputs.
    ordered = sorted(specs, key=lambda x: (x in {"recommend", "alignment"}, x))
    mandatory = set().union(*(set(v) for v in labels.values()))
    optional = set().union(*(set(s.optional) for s in specs.values())) - mandatory
    needs = {
        x: evaluate_need(
            x, x in optional, tuple(dict.fromkeys(sources(x, families))), ctx, request
        )
        for x in sorted(mandatory | optional)
    }
    missing = {k for k in mandatory if needs[k].status != "supplied"}
    blocked = {k.id for n in missing for k in needs[n].producers}
    if "content" in families and "crawl" in missing:
        blocked.add("seo.content")
    if "conversion" in families:
        omissions.append(
            "seo.conversion is incomplete. Events and sessions require independent business evidence."
        )
    conditional = []
    for key in sorted(blocked):
        try:
            spec = catalog.lookup(key, RULES)
        except KeyError:
            omissions.append(f"{key} not registered for acquisition")
            continue
        c.require(spec.availability == "conditional", "unexpected producer")
        reason = "Requires runtime review, verified permissions and limits"
        if "offline" in obj.constraints:
            reason = "External work excluded by request"
        elif "paid_acquisition" in spec.effects:
            reason = "Unknown quote and no spending authority"
        conditional.append(
            Conditional(
                key=spec.key,
                prerequisites=spec.preconditions + spec.permissions,
                effects=spec.effects,
                reason=reason,
            )
        )
    for n in sorted(missing):
        if not needs[n].producers:
            omissions.append(f"{n} needs independently supplied evidence")
    for fact in request.facts:
        if fact.source == "constraint":
            notes.append(
                f"Requested ceiling or restriction: {fact.field}={fact.value}. No external work planned."
            )
    estimate, blocks = check_bounds(
        ctx, request, tuple(specs.values()), 2 if edges else 1
    )
    meta.update(
        needs=tuple(needs.values()),
        conditional=tuple(conditional),
        resource_blocks=blocks,
        estimate=estimate,
        omissions=tuple(omissions),
        limitations=tuple(notes),
    )
    if blocks:
        return Proposal(
            **meta,
            status="resource_blocked",
            selected=tuple(
                Selection(
                    key=specs[n].key,
                    output=specs[n].output_schema,
                    resources=specs[n].resources,
                    reason="Requested analysis withheld by budget",
                    pending=blocks,
                )
                for n in ordered
            ),
        )
    signature = digest(
        obj.model_dump_json()
        + meta["registry_digest"]
        + RULES
        + "".join(n.model_dump_json() for n in needs.values())
    )

    def base(name):
        return ctx.base(signature + ":" + name)

    deadline = ctx.clock.astimezone(UTC) + timedelta(milliseconds=estimate.wall_ms)
    requirements = []
    tasks = {}
    selection = []
    waiting = set()
    for name in ordered:
        spec = specs[name]
        task = base(name)
        bindings = []
        pending = set(labels[name]) & missing
        upstream = sorted(a for a, b in edges if b == name)
        for parent in upstream:
            if parent in waiting:
                pending.add("upstream." + parent)
        if pending:
            waiting.add(name)
        for label in sorted(set(labels[name]) | set(spec.optional)):
            req = c.EvidenceRequirement(
                **base(name + ":" + label),
                kind=label,
                task=task["id"],
                subject=obj.targets[0],
                acceptable_sources=(
                    "observation",
                    "business",
                    "source_statement",
                    "verified_outcome",
                ),
                max_age_s=86400,
                min_quality="high",
                coverage="complete",
                mandatory=label in labels[name],
                producers=needs[label].producers,
                conflict_rule="hold",
            )
            requirements.append(req)
            bindings.append(req.id)
        envelope = c.Ref(
            id=ctx.identity(signature + ":input:" + name),
            scope=ctx.scope,
            binding=spec.input_schema,
            digest=digest(signature + name),
        )
        goal = next(
            (
                RULEBOOK[f].kind
                for f in reasons[name]
                if RULEBOOK[f].kind in spec.objectives
            ),
            spec.objectives[0],
        )
        tasks[name] = c.Task(
            **task,
            goal=goal,
            capability=spec.key,
            input=envelope,
            status="awaiting_evidence" if pending else "created",
            required=True,
            requirements=tuple(bindings),
            approvals=(),
            completion=spec.completion,
            attempt=0,
            effect_key=digest(str(task["id"]) + spec.digest),
            deadline=deadline,
            lease_epoch=0,
        )
        selection.append(
            Selection(
                key=spec.key,
                output=spec.output_schema,
                resources=spec.resources,
                reason=", ".join(reasons[name]) + " via " + spec.description,
                pending=tuple(sorted(pending)),
            )
        )
    deps = tuple(
        c.TaskDependency(
            **base(a + ">" + b),
            source=tasks[a].id,
            target=tasks[b].id,
            kind="success",
            predicate="verified",
            required=True,
        )
        for a, b in sorted(edges)
    )
    result = c.ExecutionPlan(
        **base("plan"),
        objective=obj.id,
        revision=1,
        registry_digest=meta["registry_digest"],
        tasks=tuple(tasks.values()),
        dependencies=deps,
        budget=ctx.budget.id if ctx.budget else ctx.identity("unallocated"),
        success=obj.success,
        reason="initial",
    )
    check_plan(result, request, catalog, requirements, edges)
    status = "valid"
    if request.unsupported or (waiting and len(waiting) < len(tasks)):
        status = "partial"
    elif waiting:
        status = "evidence_blocked"
    return Proposal(
        **meta,
        status=status,
        plan=result,
        requirements=tuple(requirements),
        selected=tuple(selection),
    )
