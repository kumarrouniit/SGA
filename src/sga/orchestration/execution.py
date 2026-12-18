"""Private simulation graph. No production entry point and no public node API."""

import json
from hashlib import sha256
from time import monotonic
from typing import TypedDict
from uuid import uuid4, uuid5

from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter

from .execution_models import (
    Batch,
    Fault,
    Limits,
    Pointer,
    Projection,
    Report,
    merge,
    observation,
    pointer,
    schedule,
    validate_result,
)
from .interpreter import interpret
from .persistence import CURRENT, OP, Ledger, Rejected, _Transaction, check
from .planner import plan
from .planning_models import Context
from .registry import CapabilityRegistry

# Exit is reachable from every stage on rejection, cancellation or exhaustion.
ROUTES = {
    "initialize": ("interpret",),
    "interpret": ("clarification", "planning"),
    "planning": ("validate_plan",),
    "validate_plan": ("recover",),
    "recover": ("resolve", "cancel", "reconcile"),
    "resolve": (
        "prerequisites",
        "verify",
        "approval_wait",
        "reconcile",
        "replan",
        "cancel",
    ),
    "prerequisites": ("authorize", "resolve", "prepare", "reserve", "claim"),
    "authorize": ("prepare", "reserve", "claim", "resolve"),
    "prepare": ("resolve",),
    "reserve": ("claim",),
    "claim": ("possible",),
    "possible": ("simulate",),
    "simulate": ("validate_result",),
    "validate_result": ("settle",),
    "settle": ("resolve",),
    **dict.fromkeys(
        ("clarification", "approval_wait", "reconcile", "verify", "replan", "cancel"),
        (),
    ),
}


class _Channel(TypedDict):
    stage: str
    state: Projection | None


def conditional_digest(proposal, items, edges):
    """Bind the reviewed producer slice to the exact advisory proposal and DAG."""
    body = [
        proposal.model_dump(mode="json"),
        [r.model_dump(mode="json", exclude={"plan_digest"}) for r in items],
        edges,
    ]
    return sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def validate_batch(batch, proposal, ctx, limits, registry):
    check(
        not proposal.authorized
        and proposal.plan
        and proposal.registry_digest == registry.digest,
        "unsupported",
    )
    registry.validate_plan(proposal.plan)
    items = batch.items
    first = items[0]
    ids = [r.task for r in items]
    check(len(set(ids)) == len(ids) == len({r.nonce for r in items}), "dependency")
    check(len(ids) <= limits.tasks, "capacity")
    parents = [[] for _ in ids]
    for source, target in batch.edges:
        check(
            source in ids and target in ids and ids.index(source) < ids.index(target),
            "dependency",
        )
        parents[ids.index(target)].append(ids.index(source))
    depths = []
    for row in parents:
        depths.append(1 + max((depths[i] for i in row), default=0))
    check(max(depths) <= min(limits.depth, ctx.max_depth), "capacity")
    static = proposal.status == "valid"
    if static:
        check(
            batch.plan_id == proposal.plan.id
            and ids == [t.id for t in proposal.plan.tasks]
            and set(batch.edges)
            == {(e.source, e.target) for e in proposal.plan.dependencies},
            "dependency",
        )
        digest = sha256(proposal.plan.model_dump_json().encode()).hexdigest()
    else:
        check(
            proposal.status == "evidence_blocked"
            and not proposal.interpretation.unsupported
            and not proposal.interpretation.objective.constraints,
            "evidence",
        )
        digest = conditional_digest(proposal, items, batch.edges)
        check(batch.plan_id == uuid5(first.workflow, digest), "binding")
    for i, r in enumerate(items):
        check(
            r.scope == ctx.scope
            and r.workflow == ctx.workflow_id
            and (r.actor, r.session, r.revision, r.policy)
            == (first.actor, first.session, first.revision, first.policy)
            and r.registry == registry.digest
            and r.version == "1.0.0",
            "scope",
        )
        spec = registry.lookup(r.capability, r.version)
        check(
            r.plan_digest == digest
            and r.effects == spec.effects
            and r.depth >= depths[i],
            "binding",
        )
        if static:
            check(
                spec.key == proposal.plan.tasks[i].capability
                and r.revision == proposal.plan.revision,
                "binding",
            )
        else:
            check(
                spec.availability == "conditional"
                and spec.key in {x.key for x in proposal.conditional},
                "unsupported",
            )
        check(r.ceiling.wall_ms <= min(spec.timeout_ms, limits.task_ms), "capacity")
    return parents


DEFAULT_LIMITS = Limits()


def coordinate(
    text,
    context,
    *,
    ledger=None,
    actor=None,
    accountant=None,
    batch=None,
    checkpoint=None,
    limits=DEFAULT_LIMITS,
    faults=(),
):
    """Trusted in-process composition. Resume accepts only a durable checkpoint pointer."""
    try:
        run = _Run(
            text, context, ledger, actor, accountant, batch, checkpoint, limits, faults
        )
        return run.run()
    except (ValueError, KeyError, TypeError):
        return Report(disposition="recovery_blocked", reason="invalid_request")


class _Run:
    report_type = Report
    accepted_event = "simulation_valid"

    def propose(self):
        return plan(self.text, self.ctx, self.registry)

    def __init__(
        self, text, ctx, ledger, actor, accountant, batch, checkpoint, limits, faults
    ):
        self.text = text
        self.ctx = Context.model_validate(ctx)
        self.ledger = ledger
        self.actor = actor
        self.accountant = accountant
        self.batch = Batch.model_validate(batch) if batch is not None else None
        self.resume = (
            Pointer.model_validate(checkpoint) if checkpoint is not None else None
        )
        self.limits = Limits.model_validate(limits)
        self.faults = TypeAdapter(tuple[Fault, ...]).validate_python(
            faults, strict=True
        )
        check(len(self.faults) <= 24)
        self.registry = CapabilityRegistry.standard()
        self.worker = uuid4()
        self.results = ()
        self.missing = ()
        self.view = self.pointer = None
        self.skips = {}
        self.nodes = []
        self.index = 0
        self.disposition = "failed"
        self.reason = "invalid_request"
        self.started = monotonic()

    def finish(self, outcome, reason):
        self.disposition, self.reason = outcome, reason
        return "project"

    routes = ROUTES

    def run(self):
        routes = self.routes
        graph = StateGraph(_Channel)

        def node(name):
            def advance(state):
                check(state["stage"] == name and state["state"] == self.view)
                self.nodes.append(name)
                try:
                    if (
                        len(self.nodes) >= self.limits.transitions
                        or (monotonic() - self.started) * 1000 > self.limits.workflow_ms
                    ):
                        nxt = self.finish("resource_blocked", "transition_limit")
                    else:
                        nxt = self.advance(name)
                except Rejected as exc:
                    reason = str(exc)
                    if reason in ("capacity", "overrun", "limit drift"):
                        nxt = self.finish(
                            "partially_executed"
                            if self.view and self.view.completed
                            else "resource_blocked",
                            "capacity",
                        )
                    elif reason in (
                        "authority",
                        "expired",
                        "permission",
                        "identity",
                        "denied",
                        "revoked",
                        "quote",
                        "effect",
                    ):
                        nxt = self.finish("authorization_denied", reason)
                    elif reason == "prerequisite":
                        nxt = self.finish("evidence_required", reason)
                    else:
                        nxt = self.finish(
                            "recovery_blocked",
                            reason
                            if reason
                            in (
                                "superseded",
                                "attempt_limit",
                                "stale_worker",
                                "checkpoint",
                            )
                            else "recovery_conflict",
                        )
                except (KeyError, ValueError):
                    nxt = self.finish("replanning_required", "invalid_binding")
                check(nxt in (*routes[name], "project"))
                return {"stage": nxt, "state": self.view}

            return advance

        for name, edges in routes.items():
            graph.add_node(name, node(name))
            graph.add_conditional_edges(
                name, lambda s: s["stage"], list(edges) + ["project"]
            )
        graph.add_edge(START, "initialize")
        graph.add_node("project", lambda s: {"stage": "end"})
        graph.add_edge("project", END)
        graph.compile().invoke(
            {"stage": "initialize", "state": None},
            {"recursion_limit": self.limits.transitions + 5},
        )
        return self.report_type(
            trace=tuple(enumerate([*self.nodes, "project"])),
            disposition=self.disposition,
            reason=self.reason,
            state=self.view,
            checkpoint=self.pointer,
            results=self.results,
            missing=self.missing,
        )

    def advance(self, name):
        if name == "initialize":
            if self.text is None or (self.resume and not self.batch):
                return self.finish("recovery_blocked", "missing_payload")
            return "interpret"
        if name == "interpret":
            self.objective = interpret(self.text, self.ctx)
            if self.objective.disposition == "unsupported":
                return self.finish("replanning_required", "unsupported")
            if self.objective.disposition == "invalid":
                return self.finish("failed", "invalid_request")
            return (
                "clarification"
                if any(q.blocking for q in self.objective.questions)
                or not self.objective.objective
                else "planning"
            )
        if name == "clarification":
            return self.finish("clarification_required", "objective")
        if name == "planning":
            self.proposal = self.propose()
            self.missing = tuple(
                n.label
                for n in self.proposal.needs
                if not n.optional and n.status != "supplied"
            )
            return "validate_plan"
        if name == "validate_plan":
            if self.proposal.status == "resource_blocked":
                return self.finish("resource_blocked", "capacity")
            if not self.batch:
                return self.finish(
                    "evidence_required" if self.missing else "replanning_required",
                    "unbound",
                )
            try:
                self.parents = validate_batch(
                    self.batch, self.proposal, self.ctx, self.limits, self.registry
                )
            except (ValueError, KeyError) as exc:
                if str(exc) == "capacity":
                    raise
                return self.finish(
                    "recovery_blocked" if self.resume else "replanning_required",
                    "invalid_plan",
                )
            check(type(self.ledger) is Ledger, "authority")
            a = self.ledger._policy
            r = self.batch.items[0]
            p = a._people.get(self.actor)
            check(
                p
                and p.actor == r.actor
                and p.session == r.session
                and p.role in ("admin", "analyst")
                and p.scope == r.scope == a._budget.scope
                and r.workflow == a._budget.workflow_id
                and r.policy == a._policy
                and r.registry == a._registry.digest,
                "authority",
            )
            self.original = self.ctx.identity(
                "objective:" + sha256(self.text.encode()).hexdigest()
            )
            self.normalized = self.objective.objective.id
            check(self.ctx.budget == a._budget, "authority")
            for item in self.batch.items:
                binding = a._bindings.get(item.nonce)
                check(binding and binding.request == item, "binding")
                if binding.proposal:
                    check(binding.proposal == self.proposal, "binding")
            self.initialize_flow()
            return "recover"
        return self.durable(name)

    def initialize_flow(self):
        l = self.ledger
        r = self.batch.items[0]
        with l.engine.begin() as db:
            check(
                db.get_isolation_level() == "READ COMMITTED"
                and db.dialect.name == "postgresql"
            )
            tx = _Transaction(db, l._policy, self.actor, r, l.limits)
            if not self.resume:
                tx.configure()
            tx.lock()
            if not tx.flow:
                check(not self.resume)
                tx.execute("create", original=self.original, normalized=self.normalized)
                tx.lock()
            check(
                tx.flow["original"] == self.original
                and tx.flow["normalized"] == self.normalized
            )
            check(
                tx.flow["scope_hash"]
                == sha256(r.scope.model_dump_json().encode()).hexdigest()
            )
            check(
                tx.flow["ceiling"] == l._policy._budget.limit.model_dump()
                and tx.flow["deadline"] == l._policy._budget.deadline
            )
            if not tx.flow["rev"]:
                check(not self.resume)
                for target in ("interpreting", "planning"):
                    tx.execute("move", target=target, version=tx.flow["version"])
                    tx.lock()
                tx.execute(
                    "plan",
                    plan_id=self.batch.plan_id,
                    items=self.batch.items,
                    edges=self.batch.edges,
                    version=tx.flow["version"],
                )
            else:
                check(tx.flow["rev"] == r.revision, "superseded")
                self.check_plan(tx)

    def check_plan(self, tx):
        row = tx.sql("select * from sg_plan where " + CURRENT).one_or_none()
        r = tx.r
        check(
            row
            and tx.flow["rev"] == r.revision
            and row["plan"] == self.batch.plan_id
            and row["digest"] == r.plan_digest
            and row["policy"] == r.policy
            and row["registry"] == r.registry
            and tx.flow["actor"] == r.actor
        )
        tasks = tx.sql("select task,evidence from sg_task where " + CURRENT).all()
        check(
            {x["task"]: x["evidence"]["digest"] for x in tasks}
            == {x.task: x.digest for x in self.batch.items}
        )
        check(
            {
                (x["parent"], x["task"])
                for x in tx.sql("select parent,task from sg_edge where " + CURRENT)
            }
            == set(self.batch.edges)
        )

    def project(self, tx, node):
        f = tx.flow
        items = self.batch.items
        self.ops = {
            x["nonce"]: x for x in tx.sql("select * from sg_op where " + CURRENT)
        }
        accepted = {
            x["nonce"]
            for x in tx.sql(
                "select nonce from sg_event where tenant=:t and property=:p and workflow=:w and kind=:accepted",
                accepted=self.accepted_event,
            )
        }
        states = []
        waiting = []
        for i, r in enumerate(items):
            row = self.ops.get(r.nonce)
            phase = row["phase"] if row else None
            if phase in ("partial", "unresolved", "possible"):
                state = "P"
            elif (
                row is None
                and r.task in getattr(self, "reused", ())
                or phase == "consumed"
                and r.nonce in accepted
            ):
                state = "D"
            elif phase in ("consumed", "released", "overrun"):
                state = "F"
            elif (
                row
                and row["review"] in ("denied", "revoked", "invalidated")
                or i in self.skips
            ):
                state = "B"
            else:
                state = "-"
            if row and row["review"] == "requested":
                waiting.append(row["approval"])
            states.append(state)
        self.states = states
        self.ready, blocked = schedule(self.parents, states)

        def ids(s):
            return tuple(
                r.task
                for i, r in enumerate(items)
                if states[i] in s and i not in blocked
            )

        self.view = Projection(
            node=node,
            scope=tx.r.scope,
            workflow=tx.r.workflow,
            actor=tx.r.actor,
            original=f["original"],
            normalized=f["normalized"],
            plan=self.batch.plan_id,
            revision=tx.r.revision,
            registry=tx.r.registry,
            policy=tx.r.policy,
            version=f["version"],
            budget=tx.a._budget.limit,
            limits=self.limits,
            eligible=tuple(items[i].task for i in self.ready if not f["cancelled"]),
            pending=ids("-P"),
            completed=ids("D"),
            failed=ids("F"),
            blocked=ids("B") + tuple(items[i].task for i in blocked),
            skipped=tuple(items[i].task for i in blocked),
            approval=tuple(waiting),
            evidence=tuple(dict.fromkeys(e.id for r in items for e in r.evidence)),
            operations=tuple(sorted(self.ops)),
            cancelled=f["cancelled"],
            recovery=f["recovery"],
        )

    def bridge(self, tx):
        # A graph savepoint always restarts at recovery, never at an effect node.
        snap = tx.execute("checkpoint")
        token = pointer(snap)
        check(
            tx.sql(
                "select payload from sg_checkpoint where "
                + CURRENT
                + " and version=:ver",
                ver=token.version,
            ).one()["payload"]
            == snap
        )
        if token != self.pointer:
            tx.event(
                f"graph_v1_recover_{token.thread.hex}_{token.version}_{tx.flow['recovery']}",
                False,
            )
        self.pointer = token

    def durable(self, name):
        l = self.ledger
        r = self.batch.items[self.index]
        with l.engine.begin() as db:
            tx = _Transaction(db, l._policy, self.actor, r, l.limits)
            tx.lock()
            self.check_plan(tx)
            if name == "recover" and self.resume:
                saved = tx.sql(
                    "select payload from sg_checkpoint where "
                    + CURRENT
                    + " and version=:ver",
                    ver=self.resume.version,
                ).one_or_none()
                check(
                    saved
                    and pointer(saved["payload"]) == self.resume
                    and self.resume.version <= tx.flow["version"]
                )
                marker = (
                    f"graph_v1_recover_{self.resume.thread.hex}_{self.resume.version}_"
                )
                check(
                    tx.sql(
                        "select 1 from sg_event where tenant=:t and property=:p and workflow=:w and left(kind,:size)=:marker",
                        size=len(marker),
                        marker=marker,
                    ).first(),
                    "checkpoint",
                )
                if self.resume.version == tx.flow["version"]:
                    tx.execute("restore", payload=saved["payload"])
                else:
                    tx.event("stale_rebuilt", False)
            self.project(tx, name)
            if tx.flow["cancelled"]:
                self.bridge(tx)
                return (
                    self.finish("cancelled", "cancelled")
                    if name == "cancel"
                    else "cancel"
                    if name in ("recover", "resolve")
                    else self.finish("cancelled", "cancelled")
                )
            counts = tx.sql("""select count(*) as steps,count(*) filter(where kind='node_recover') as resumes
                from sg_event where tenant=:t and property=:p and workflow=:w and kind like 'node_%'""").one()
            if name == "recover" and counts["resumes"] >= self.limits.recoveries:
                return self.finish("recovery_blocked", "recovery_limit")
            if (
                counts["steps"] >= self.limits.transitions
                or (tx.now - tx.flow["created"]).total_seconds() * 1000
                >= self.limits.workflow_ms
            ):
                return self.finish("resource_blocked", "transition_limit")
            tx.event("node_" + name, False)
            nxt = self.step(tx, name)
            tx.lock()
            self.project(tx, name)
            self.bridge(tx)
            return nxt

    def step(self, tx, name):
        op = self.ops.get(tx.r.nonce)
        if name == "recover":
            for r in self.batch.items:
                row = self.ops.get(r.nonce)
                if row and row["phase"] == "possible":
                    other = _Transaction(tx.db, tx.a, self.actor, r, tx.limits)
                    other.lock()
                    other.execute("recover")
                    return "reconcile"
            return "resolve"
        if name == "resolve":
            if "P" in self.states:
                return "reconcile"
            for i in self.ready:
                item = self.batch.items[i]
                row = self.ops.get(item.nonce)
                if not row or row["review"] != "requested" or tx.now >= row["expires"]:
                    self.index = i
                    return "prerequisites"
            if self.view.approval:
                return "approval_wait"
            if len(self.view.completed) == len(self.states):
                return "verify"
            return "replan"
        if name == "approval_wait":
            return self.finish("approval_required", "review")
        if name == "verify":
            check(
                tx.flow["status"] == "verifying" and all(x == "D" for x in self.states)
            )
            return self.finish("ready_for_verification", "verification_required")
        if name == "reconcile":
            return self.finish("reconciliation_required", "unknown_effect")
        if name == "replan":
            if self.view.completed:
                return self.finish("partially_executed", "blocked_dependency")
            if self.view.failed:
                reason = next(
                    (
                        x.status
                        for x in self.results
                        if x.status in ("permanent", "transient")
                    ),
                    "invalid_result",
                )
                return self.finish("replanning_required", reason)
            return self.finish("authorization_denied", "denied")
        if name in ("prerequisites", "authorize", "prepare", "reserve", "claim"):
            check(self.index in self.ready and "P" not in self.states)
            if op and op["expires"] <= tx.now:
                raise Rejected("expired")
            if name == "prerequisites":
                try:
                    tx.validate()
                except Rejected as exc:
                    if str(exc) != "prerequisite":
                        raise
                    self.skips[self.index] = "missing"
                    if len(self.states) == 1:
                        return self.finish("evidence_required", "prerequisite")
                    return "resolve"
                return "authorize"
            if name == "authorize":
                if not op:
                    return "prepare"
                if op["phase"] == "prepared":
                    return "reserve" if op["review"] == "granted" else "resolve"
                if op["phase"] in ("intent", "claimed"):
                    return "claim"
                raise Rejected("conflict")
            if name == "prepare":
                tx.execute("prepare")
                return "resolve"
            if name == "reserve":
                check(
                    not any(
                        x["phase"]
                        in ("intent", "claimed", "possible", "unresolved", "partial")
                        for x in self.ops.values()
                    )
                )
                tx.execute("reserve")
                return "claim"
            check(op and op["fence"] < self.limits.claims, "attempt_limit")
            check(
                not any(
                    x["phase"] in ("claimed", "possible", "unresolved", "partial")
                    and x["nonce"] != tx.r.nonce
                    for x in self.ops.values()
                )
            )
            self.fence = tx.execute("claim", worker=self.worker)
            return "possible"
        if name == "possible":
            tx.execute("possible", worker=self.worker, fence=self.fence)
            return "simulate"
        check(
            op
            and op["phase"] == "possible"
            and hasattr(self, "fence")
            and op["fence"] == self.fence,
            "stale_worker",
        )
        tx.execute("beat", worker=self.worker, fence=self.fence)
        lease = tx.lease(op)
        check(
            (tx.now - lease["issued"]).total_seconds() * 1000
            < min(tx.r.ceiling.wall_ms, self.limits.task_ms)
        )
        if name == "simulate":
            check(self.nodes[-2:] == ["possible", "simulate"])
            check(
                op["decision"]["dispatchable"] is False
                and op["decision"]["operation"] == tx.r.model_dump(mode="json")
            )
            check(
                not any(
                    x["phase"] in ("claimed", "possible", "unresolved", "partial")
                    and x["nonce"] != tx.r.nonce
                    for x in self.ops.values()
                )
            )
            tx.capacity(existing=True)
            check(
                not tx.sql(
                    "select 1 from sg_event where " + OP + " and kind='simulated'"
                ).first()
            )
        return self.effect(tx, name)

    def effect(self, tx, name):
        if name == "simulate":
            tx.event("simulated")
            fault = self.faults[self.index] if self.index < len(self.faults) else "ok"
            self.raw = observation(
                tx.r,
                self.worker,
                self.fence,
                "ok" if fault in ("malformed", "invalidscope") else fault,
            ).model_dump()
            if fault == "malformed":
                self.raw.pop("digest")
            if fault == "invalidscope":
                self.raw["workflow"] = uuid4()
            return "validate_result"
        if name == "validate_result":
            try:
                self.result = validate_result(self.raw, tx.r, self.worker, self.fence)
                self.results = merge(self.results, self.result)
            except ValueError:
                self.result = None
            return "settle"
        check(name == "settle")
        account = _Transaction(tx.db, tx.a, self.accountant, tx.r, tx.limits)
        account.lock()
        x = self.result
        status = x.status if x else "invalid"
        if status == "timeout":
            account.execute("unknown")
        else:
            # Synthetic billing is independent of whether the returned payload was valid.
            amount = (
                x.known if x else observation(tx.r, self.worker, self.fence, "ok").known
            )
            account.execute(
                "partial" if status == "partial" else "settle",
                actual=amount,
                receipt=uuid5(tx.r.nonce, "fixture-receipt"),
                result=uuid5(tx.r.nonce, "synthetic") if status == "ok" else None,
            )
        if status in ("invalid", "transient", "permanent"):
            tx.task("failed")
        tx.event("simulation_" + ("valid" if status == "ok" else status))
        return "resolve"
