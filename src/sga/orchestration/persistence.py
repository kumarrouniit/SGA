"""Internal synthetic simulation only. No executor, fallback grant or provider IO."""

import json
from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4, uuid5

from sqlalchemy import text

from . import contracts as c
from .authorization import Controls
from .control_models import Decision, Request
from .resources import FIELDS

EDGES = {
    "created": {"interpreting", "failed", "cancelled"},
    "interpreting": {"planning", "awaiting_clarification", "failed", "cancelled"},
    "planning": {
        "awaiting_evidence",
        "awaiting_clarification",
        "blocked",
        "failed",
        "cancelled",
    },
    "awaiting_clarification": {"interpreting", "failed", "cancelled"},
    "awaiting_evidence": {"planning", "blocked", "failed", "cancelled"},
    "awaiting_approval": {"ready", "blocked", "cancelled"},
    "ready": {"running", "cancelled"},
    "running": {"verifying", "failed", "cancelled"},
    "verifying": {"completed", "partially_completed", "failed", "cancelled"},
}
SCOPE = "tenant=:t and property=:p and workflow=:w"
CURRENT = SCOPE + " and rev=:v"
OP = SCOPE + " and nonce=:n"
OPEN = ("intent", "claimed", "possible", "partial", "unresolved")
ZERO = c.Usage()


class Rejected(ValueError):
    pass


def check(ok, reason="conflict"):
    if not ok:
        raise Rejected(reason)


def transition(old, new):
    check(new in EDGES.get(old, ()), "transition")
    return new


def balance(limit, rows):
    """Cumulative receipt totals. Partial holds the unused remainder."""
    totals = {}
    for k in FIELDS:
        reserved = known = unknown = released = 0
        for row in rows:
            amount = row["ceiling"][k]
            used = row["actual"][k] if k != "concurrent" else 0
            known += used
            if row["phase"] in ("intent", "claimed", "possible"):
                reserved += amount
            elif row["phase"] in ("partial", "unresolved"):
                unknown += max(0, amount - used)
            else:
                released += max(0, amount - used)
        totals[k] = {
            "limit": limit[k],
            "reserved": reserved,
            "consumed": known,
            "unresolved": unknown,
            "released": released,
            "remaining": limit[k] - reserved - known - unknown,
        }
    return totals


class Ledger:
    """Construct only in trusted composition. Caller cannot supply principal records per command."""

    def __init__(
        self,
        engine,
        *,
        tenant_limit=ZERO,
        property_limit=ZERO,
        provider_limit=ZERO,
        **authority,
    ):
        check(
            engine.dialect.name == "postgresql" and engine.url.database == "sga_test_g",
            "simulation only",
        )
        self.engine = engine
        # Never evaluate/reserve via Controls. Only reuse its read-only policy predicates.
        self._policy = Controls(**authority)
        self.limits = tuple(
            c.Usage.model_validate(x)
            for x in (tenant_limit, property_limit, provider_limit)
        )
        b = self._policy._budget
        check(b.consumed == b.reserved == b.unresolved == ZERO, "fresh ledger required")

    def apply(self, handle, request, action, **args):
        r = Request.model_validate(request)
        a = self._policy
        b = a._budget
        principal = a._people.get(handle)
        check(principal and principal.scope == b.scope, "identity")
        with self.engine.begin() as db:
            check(
                db.get_isolation_level() == "READ COMMITTED"
                and db.scalar(text("select current_database()")) == "sga_test_g"
            )
            tx = _Transaction(db, a, handle, r, self.limits)
            if action == "create":
                check(
                    not a._identity(handle, c.utc(a._clock()))
                    and principal.actor == r.actor
                    and r.scope == b.scope
                    and b.workflow_id == r.workflow
                )
                tx.configure()
            tx.lock()
            try:
                with db.begin_nested():
                    result = tx.execute(action, **args)
            except Rejected as exc:
                if tx.flow:
                    tx.event(
                        "replay"
                        if str(exc) == "replay"
                        else "scope_conflict"
                        if str(exc) == "scope"
                        else "denied",
                        False,
                    )
                error = exc
            else:
                return result
        raise error


class _Transaction:
    def __init__(self, db, a, handle, r, limits):
        self.db, self.a, self.handle, self.r, self.limits = db, a, handle, r, limits
        self.person = a._people[handle]
        b = a._budget
        self.params = {
            "t": b.scope.tenant,
            "p": b.scope.property,
            "w": b.workflow_id,
            "v": r.revision,
            "n": r.nonce,
            "task": r.task,
            "actor": self.person.actor,
            "provider": r.provider or "local",
        }
        self.flow = None

    def sql(self, stmt, **kw):
        return self.db.execute(text(stmt), self.params | kw).mappings()

    def configure(self):
        self.sql(
            "insert into sg_tenant values(:t,:val,'-infinity') on conflict do nothing",
            val=self.limits[0].model_dump_json(),
        )

    def lock(self):
        self.sql("set local lock_timeout='2s'")
        self.sql("set local statement_timeout='5s'")
        tenant = self.sql(
            "select ceiling from sg_tenant where tenant=:t for update"
        ).one_or_none()
        check(tenant, "scope")
        self.now = c.utc(self.a._clock())
        self.params["now"] = self.now
        check(
            self.sql(
                "update sg_tenant set last_at=:now where tenant=:t and last_at<=:now returning tenant"
            ).first(),
            "clock",
        )
        check(not self.a._identity(self.handle, self.now), "authority")
        self.flow = self.sql(
            "select * from sg_flow where " + SCOPE + " for update"
        ).one_or_none()

    def event(self, kind, bound=True):
        self.sql(
            "insert into sg_event(tenant,property,workflow,actor,kind,at,nonce) values(:t,:p,:w,:actor,:kind,:now,:ref)",
            kind=kind,
            ref=self.r.nonce if bound else None,
        )

    def validate(self):
        r = self.r
        actor = next(
            (k for k, p in self.a._people.items() if p.session == r.session), None
        )
        quotes = [q for q in self.a._quotes.values() if q.operation == r.digest]
        check(len(quotes) <= 1, "quote")
        quote = quotes[0] if quotes else None
        qid = quote.id if quote else None
        # Only a scoped, registered analytical derivation may discharge a dependency.
        parents = ()
        binding = self.a._bindings.get(r.nonce)
        if binding and binding.proposal and binding.proposal.plan and any(
            edge.target == r.task for edge in binding.proposal.plan.dependencies
        ):
            from .evidence import registered_parents
            parents = tuple(registered_parents(self))
        reason = self.a._check(actor, r, self.now, qid, verified_parents=parents)
        check(not reason, reason)
        return quote, self.a._expiry(r, self.now, qid)

    def reviewer(self, p):
        r = self.r
        perm = "approve." + r.capability
        check(
            p.actor != r.actor
            and p.role
            == ("budget_approver" if "paid_acquisition" in r.effects else "reviewer")
            and perm in p.permissions
            and perm not in p.denies
            and set(r.effects) <= set(p.effects),
            "authority",
        )

    def create(self, original, normalized):
        r = self.r
        self.validate()
        check(
            not self.flow
            and all(type(x) is UUID and x.int for x in (original, normalized))
        )
        self.sql(
            "insert into sg_property values(:t,:p,:val) on conflict do nothing",
            val=self.limits[1].model_dump_json(),
        )
        b = self.a._budget
        self.sql(
            """insert into sg_flow(tenant,property,workflow,actor,original,normalized,scope_hash,ceiling,deadline,status,created,updated)
        values(:t,:p,:w,:actor,:o,:z,:scope,:limit,:deadline,'created',:now,:now)""",
            o=original,
            z=normalized,
            scope=sha256(r.scope.model_dump_json().encode()).hexdigest(),
            limit=b.limit.model_dump_json(),
            deadline=b.deadline,
        )
        self.event("created", False)
        return "created"

    def replace_pending(self, prior, batch):
        """Called inside the existing tenant/flow transaction, never after reservation."""
        f = self.flow
        check(
            f
            and f["status"] == "awaiting_approval"
            and not f["cancelled"]
            and f["recovery"] != "reconcile"
            and self.r.revision == f["rev"] + 1
            and self.r.revision <= min(3, f["ceiling"]["revisions"]),
            "stale",
        )
        old = {r.nonce: r for r in prior.items}
        check(
            self.sql(
                "select digest from sg_plan where " + SCOPE + " and rev=:prior",
                prior=f["rev"],
            ).one()["digest"]
            == prior.items[0].plan_digest,
            "binding",
        )
        ops = self.sql(
            "select * from sg_op where " + SCOPE + " order by nonce for update"
        ).all()
        current = [x for x in ops if x["rev"] == f["rev"]]
        check(
            current
            and all(
                x["reservation"] is None
                and x["phase"] == "prepared"
                and not x["fence"]
                and x["actual"] == ZERO.model_dump()
                for x in ops
            ),
            "unresolved",
        )
        for x in current:
            req = old.get(x["nonce"])
            check(
                req
                and x["review"] in ("requested", "granted")
                and self.now < x["expires"]
                and x["binding"] == req.model_dump(mode="json")
                and x["digest"] == req.digest
                and x["approval"] == uuid5(req.nonce, req.digest),
                "authority",
            )
        for item in batch.items:
            spec = self.a._registry.lookup(item.capability, item.version)
            check(
                item.effects == ("local_read",)
                and not item.provider
                and not item.ceiling.cost_micros
                and item.nonce not in old
                and set(spec.permissions) <= set(self.person.permissions)
                and not set(spec.permissions).intersection(self.person.denies)
                and set(item.effects) <= set(self.person.effects),
                "authority",
            )
            child = _Transaction(self.db, self.a, self.handle, item, self.limits)
            child.now, child.flow = self.now, f
            child.capacity()
        self.validate()
        self.update(self.plan(batch.items, batch.edges, batch.plan_id))
        self.lock()
        for x in current:
            check(
                self.sql(
                    "select review from sg_op where " + SCOPE + " and nonce=:prior",
                    prior=x["nonce"],
                ).one()["review"]
                == "invalidated",
                "replay",
            )
            self.event("superseded_" + x["approval"].hex, False)
        self.execute("checkpoint")
        self.event("pending_replaced", False)
        return "approval"

    def plan(self, items, edges, plan_id):
        r = self.r
        check(
            self.flow["status"] in ("planning", "awaiting_approval")
            and r.revision == self.flow["rev"] + 1
        )
        check(
            type(plan_id) is UUID
            and plan_id.int
            and 0 < len(items) <= 256
            and r in items
        )
        check(
            not self.sql(
                "select 1 from sg_op where " + SCOPE + " and reservation is not null"
            ).first()
        )
        return self._install_plan(items, edges, plan_id)

    def _install_plan(self, items, edges, plan_id):
        # Caller holds both locks and has checked the lifecycle and parent.
        r = self.r
        check(r.revision == self.flow["rev"] + 1 and not self.flow["cancelled"])
        self.sql(
            """insert into sg_plan values(:t,:p,:w,:v,:plan,:digest,:registry,:policy,:now)""",
            plan=plan_id,
            digest=r.plan_digest,
            registry=r.registry,
            policy=r.policy,
        )
        seen = set()
        for item in items:
            x = Request.model_validate(item)
            check(
                (
                    x.scope,
                    x.workflow,
                    x.revision,
                    x.plan_digest,
                    x.registry,
                    x.policy,
                    x.actor,
                )
                == (
                    r.scope,
                    r.workflow,
                    r.revision,
                    r.plan_digest,
                    r.registry,
                    r.policy,
                    r.actor,
                )
                and x.task not in seen,
                "scope",
            )
            att = self.a._bindings.get(x.nonce)
            check(
                att
                and att.request == x
                and all(e.scope == r.scope for e in x.evidence),
                "binding",
            )
            deadline = min(att.expires, self.a._budget.deadline)
            if att.proposal:
                plan = att.proposal.plan
                check(
                    plan
                    and plan.id == plan_id
                    and {t.id for t in plan.tasks} == {i.task for i in items}
                    and {(d.source, d.target) for d in plan.dependencies} == set(edges)
                )
                deadline = min(
                    deadline, next(t.deadline for t in plan.tasks if t.id == x.task)
                )
            self.sql(
                "insert into sg_task values(:t,:p,:w,:v,:task,:cap,:edition,:refs,:end,:retry,'created')",
                task=x.task,
                cap=x.capability,
                edition=x.version,
                refs=json.dumps(
                    {
                        "digest": x.digest,
                        "evidence": [e.model_dump(mode="json") for e in x.evidence],
                    }
                ),
                end=deadline,
                retry=x.ceiling.retries,
            )
            seen.add(x.task)
        order = [x.task for x in items]
        for parent, child in edges:
            check(
                parent in seen
                and child in seen
                and order.index(parent) < order.index(child),
                "dependency",
            )
            self.sql(
                "insert into sg_edge values(:t,:p,:w,:v,:child,:parent)",
                child=child,
                parent=parent,
            )
        self.sql(
            "update sg_op set review='invalidated' where "
            + SCOPE
            + " and review in ('requested','granted')"
        )
        self.sql("update sg_flow set rev=:v where " + SCOPE)
        self.event("plan_revision", False)
        return "awaiting_approval"

    def capacity(self, existing=False):
        r = self.r
        rows = self.sql(
            "select property,workflow,provider,phase,ceiling,actual from sg_op where tenant=:t and reservation is not null"
        ).all()
        provider = self.params["provider"]
        checks = [
            (
                self.sql("select ceiling from sg_tenant where tenant=:t").one()[
                    "ceiling"
                ],
                rows,
            ),
            (
                self.sql(
                    "select ceiling from sg_property where tenant=:t and property=:p"
                ).one()["ceiling"],
                [x for x in rows if x["property"] == r.scope.property],
            ),
            (
                self.sql(
                    "select ceiling from sg_provider where tenant=:t and provider=:provider"
                ).one()["ceiling"],
                [x for x in rows if x["provider"] == provider],
            ),
        ]
        local = [x for x in checks[1][1] if x["workflow"] == r.workflow]
        for i, (limit, subset) in enumerate(checks):
            check(limit == self.limits[i].model_dump(), "limit drift")
        checks.append((self.flow["ceiling"], local))
        for cap in self.a._budget.provider_limits:
            if cap.id == provider:
                checks.append(
                    (
                        cap.limit.model_dump(),
                        [x for x in local if x["provider"] == provider],
                    )
                )
        for limit, subset in checks:
            check(
                not any(
                    x["phase"] == "overrun"
                    or any(x["actual"][k] > x["ceiling"][k] for k in FIELDS)
                    for x in subset
                ),
                "overrun",
            )
            check(
                all(
                    (0 if existing else getattr(r.ceiling, k)) <= v["remaining"]
                    for k, v in balance(limit, subset).items()
                ),
                "capacity",
            )

    def snapshot(self):
        def refs(table, cols, order):
            return [
                dict(row)
                for row in self.sql(
                    f"select {cols} from sg_{table} where "
                    + CURRENT
                    + " order by "
                    + order
                )
            ]

        plan = self.sql(
            "select digest,registry,policy from sg_plan where " + CURRENT
        ).one()
        return json.loads(
            json.dumps(
                {
                    "schema": 1,
                    "tenant": self.params["t"],
                    "property": self.params["p"],
                    "workflow": self.params["w"],
                    "revision": self.r.revision,
                    "version": self.flow["version"],
                    "cancelled": self.flow["cancelled"],
                    "status": self.flow["status"],
                    "plan": dict(plan),
                    "tasks": refs("task", "task,status,evidence", "task"),
                    "operations": refs(
                        "op",
                        "nonce,approval,reservation,phase,fence,review,digest",
                        "nonce",
                    ),
                },
                default=str,
            )
        )

    def execute(
        self,
        action,
        *,
        version=None,
        worker=None,
        fence=None,
        receipt=None,
        actual=None,
        result=None,
        **kw,
    ):
        f, r, p = self.flow, self.r, self.person
        b = self.a._budget
        owner = (
            p.actor == r.actor
            and p.session == r.session
            and p.role in ("admin", "analyst")
        )
        check(
            r.scope == b.scope
            and r.workflow == b.workflow_id
            and all(x.scope == r.scope for x in r.evidence),
            "scope",
        )
        if action == "create":
            check(owner)
            return self.create(**kw)
        check(
            f
            and f["actor"] == r.actor
            and f["scope_hash"]
            == sha256(r.scope.model_dump_json().encode()).hexdigest(),
            "scope",
        )
        if action in ("move", "plan"):
            check(
                owner
                and type(version) is int
                and version == f["version"]
                and not f["cancelled"]
            )
            self.validate()
            if action == "move":
                check(not f["rev"] and kw["target"] != "cancelled")
                status = transition(f["status"], kw["target"])
            else:
                check(not f["rev"] or not getattr(self.a._bindings[r.nonce],"proposal",None),"stale")
                status = self.plan(**kw)
            self.update(status)
            return status
        if action == "cancel" and not f["rev"]:
            check(
                owner
                and f["status"] not in c.TERMINAL
                and type(version) is int
                and f["version"] == version
            )
            return self.cancel()
        check(f["rev"] == r.revision, "stale")
        task = self.sql(
            "select * from sg_task where " + CURRENT + " and task=:task"
        ).one_or_none()
        check(task and task["evidence"]["digest"] == r.digest, "scope")
        op = self.sql("select * from sg_op where " + OP).one_or_none()
        if op:
            check(
                op["digest"] == r.digest and op["binding"] == r.model_dump(mode="json"),
                "binding",
            )
        if action in ("checkpoint", "restore"):
            check(
                owner
                and r.policy == self.a._policy
                and r.registry == self.a._registry.digest
            )
            snap = self.snapshot()
            if action == "restore":
                dbsnap = self.sql(
                    "select payload from sg_checkpoint where "
                    + CURRENT
                    + " and version=:ver",
                    ver=f["version"],
                ).one_or_none()
                check(
                    dbsnap
                    and dbsnap["payload"] == snap
                    and json.dumps(kw["payload"], sort_keys=True)
                    == json.dumps(snap, sort_keys=True),
                    "checkpoint",
                )
                return "checked"
            self.sql(
                "insert into sg_checkpoint values(:t,:p,:w,:v,:ver,:snap,:now) on conflict do nothing",
                ver=f["version"],
                snap=json.dumps(snap),
            )
            self.event("checkpoint", False)
            return snap
        if action == "cancel":
            check(
                owner
                and not f["cancelled"]
                and f["status"] not in (*c.TERMINAL, "verifying")
            )
            return self.cancel()
        if action in (
            "prepare",
            "grant",
            "deny",
            "reserve",
            "claim",
            "possible",
            "beat",
        ):
            check(not f["cancelled"] and f["status"] not in (*c.TERMINAL, "verifying"))
            check(f["ceiling"] == b.limit.model_dump() and f["deadline"] == b.deadline)
            quote, end = self.validate()
            if op:
                check(
                    op["expires"] > self.now
                    and op["quote"]
                    == (quote.model_dump(mode="json") if quote else None),
                    "expired",
                )
        if action == "prepare":
            check(
                not self.sql(
                    "select 1 from sg_op where tenant=:t and property=:p and nonce=:n"
                ).first(),
                "replay",
            )
            check(owner and not op and task["status"] == "created", "replay")
            self.sql(
                "insert into sg_provider values(:t,:provider,:val) on conflict do nothing",
                val=self.limits[2].model_dump_json(),
            )
            self.sql(
                """insert into sg_op(tenant,property,workflow,rev,task,nonce,digest,provider,binding,quote,approval,review,issued,expires,ceiling,actual,phase)
            values(:t,:p,:w,:v,:task,:n,:digest,:provider,:binding,:quote,:aid,'requested',:now,:end,:cap,:zero,'prepared')""",
                digest=r.digest,
                binding=r.model_dump_json(),
                quote=quote.model_dump_json() if quote else None,
                aid=uuid5(r.nonce, r.digest),
                end=end,
                cap=r.ceiling.model_dump_json(),
                zero=ZERO.model_dump_json(),
            )
            self.task("awaiting_approval")
            self.event("requested")
            self.update(f["status"])
            return "prepared"
        check(op, "binding")
        phase = op["phase"]
        if action in ("grant", "deny", "revoke", "invalidate"):
            self.reviewer(p)
            review = {
                "grant": "granted",
                "deny": "denied",
                "revoke": "revoked",
                "invalidate": "invalidated",
            }[action]
            if action in ("grant", "deny"):
                check(op["review"] == "requested", "replay")
                self.sql(
                    "update sg_op set review=:s,reviewer=:actor,reviewer_session=:session,reviewed=:now where "
                    + OP,
                    s=review,
                    session=p.session,
                )
            else:
                check(op["review"] in ("granted", "consumed"))
                self.sql("update sg_op set review=:s where " + OP, s=review)
            self.event(review)
            self.update(f["status"])
            return review
        if action in ("settle", "partial", "release", "unknown"):
            check(
                p.role == "accountant"
                and "settle" in p.permissions
                and "settle" not in p.denies,
                "authority",
            )
            return self.account(op, action, receipt, actual, result)
        check(owner)
        if action == "recover":
            check(phase in OPEN)
            if phase in ("possible", "partial", "unresolved"):
                self.close("uncertain")
                self.phase("unresolved")
                self.update(f["status"], "reconcile")
                phase = "unresolved"
            elif phase == "claimed" and self.lease(op)["expires"] <= self.now:
                self.close("expired")
                self.phase("intent")
                self.update(f["status"], "inspect")
                phase = "intent"
            self.event("recovery_" + phase)
            return phase
        check(action in ("reserve", "claim", "beat", "possible"))
        check(
            op["review"] == ("granted" if action == "reserve" else "consumed"), "replay"
        )
        reviewers = [
            x
            for k, x in self.a._people.items()
            if x.actor == op["reviewer"]
            and x.session == op["reviewer_session"]
            and not self.a._identity(k, self.now)
        ]
        check(len(reviewers) == 1, "authority")
        self.reviewer(reviewers[0])
        if action == "reserve":
            check(phase == "prepared", "replay")
            check(
                not self.sql("""select 1 from sg_edge e join sg_task t using(tenant,property,workflow,rev)
              where e.tenant=:t and e.property=:p and e.workflow=:w and e.rev=:v and e.task=:task and e.parent=t.task and t.status<>'completed'""").first(),
                "dependency",
            )
            self.capacity()
            decision = Decision(
                operation=r,
                reason="allowed",
                issued=self.now,
                expires=min(end, op["expires"]),
                approval=op["approval"],
                reservation=uuid4(),
            )
            self.sql(
                "update sg_op set review='consumed',reservation=:res,decision=:d,phase='intent' where "
                + OP,
                res=decision.reservation,
                d=decision.model_dump_json(),
            )
            self.task("ready")
            for kind in (
                "approval_consumed",
                "reserved",
                "authorized_simulation",
                "intent",
            ):
                self.event(kind)
            self.update("ready" if f["status"] != "running" else "running")
            return "intent"
        check(type(worker) is UUID and worker.int)
        if action in ("claim", "possible"):
            self.capacity(existing=True)
            decision = Decision.model_validate_json(json.dumps(op["decision"]))
            check(
                decision.reason == "allowed"
                and decision.operation == r
                and decision.approval == op["approval"]
                and decision.reservation == op["reservation"]
                and decision.expires
                and self.now < decision.expires,
                "binding",
            )
        if action == "claim":
            check(phase in ("intent", "claimed"))
            if phase == "claimed":
                check(self.lease(op)["expires"] <= self.now)
                self.close("expired")
            epoch = op["fence"] + 1
            self.sql(
                "insert into sg_attempt(tenant,property,workflow,nonce,fence,worker,issued,beat,expires,state) values(:t,:p,:w,:n,:epoch,:worker,:now,:now,:end,'active')",
                epoch=epoch,
                worker=worker,
                end=min(op["expires"], self.now + timedelta(seconds=15)),
            )
            self.sql(
                "update sg_op set fence=:epoch,phase='claimed' where " + OP, epoch=epoch
            )
            self.task("running")
            self.event("replaced" if epoch > 1 else "claimed")
            self.update("running")
            return epoch
        check(
            phase in ("claimed", "possible")
            and type(fence) is int
            and fence == op["fence"]
        )
        lease = self.lease(op)
        check(worker == lease["worker"] and self.now < lease["expires"])
        if action == "beat":
            self.sql(
                "update sg_attempt set beat=:now,expires=:end where "
                + OP
                + " and state='active'",
                end=min(op["expires"], self.now + timedelta(seconds=15)),
            )
            self.event("heartbeat")
            return "heartbeat"
        check(phase == "claimed")
        self.phase("possible")
        self.update("running")
        return "possible"

    def update(self, status, recovery=None):
        self.sql(
            "update sg_flow set status=:s,updated=:now,version=version+1,recovery=coalesce(:rec,recovery) where "
            + SCOPE,
            s=status,
            rec=recovery,
        )
        self.event("state_" + status, False)

    def task(self, status):
        self.sql(
            "update sg_task set status=:s where " + CURRENT + " and task=:task",
            s=status,
        )

    def lease(self, op):
        row = self.sql(
            "select * from sg_attempt where "
            + OP
            + " and state='active' and fence=:epoch",
            epoch=op["fence"],
        ).one_or_none()
        check(row)
        return row

    def close(self, reason, result=None):
        self.sql(
            "update sg_attempt set state=:state,failure=:reason,result=:result where "
            + OP
            + " and state='active'",
            state="expired" if reason == "expired" else "closed",
            reason=reason,
            result=result,
        )

    def phase(self, state):
        self.sql("update sg_op set phase=:s where " + OP, s=state)
        self.event(state)

    def account(self, op, action, receipt, actual, result):
        phase = op["phase"]
        status = self.flow["status"]
        if action == "release":
            check(phase == "intent" and actual is None, "replay")
            self.phase("released")
            self.task("cancelled")
            self.update("blocked" if status == "ready" else status)
            return "released"
        check(phase in ("possible", "partial", "unresolved"), "replay")
        if action == "unknown":
            check(phase != "unresolved" and actual is None)
            self.close("unknown")
            self.phase("unresolved")
            self.update(status, "reconcile")
            return "unresolved"
        check(type(receipt) is UUID and receipt.int and isinstance(actual, c.Usage))
        actual = c.Usage.model_validate(actual)
        check(
            actual.covers(c.Usage.model_validate(op["actual"]))
            and not actual.concurrent
        )
        final = action == "settle"
        check(final or actual.model_dump() != op["actual"], "replay")
        check(
            result is None
            or (
                final
                and type(result) is UUID
                and result.int
                and not self.flow["cancelled"]
            )
        )
        self.sql(
            "insert into sg_receipt values(:t,:p,:w,:n,:id,:actual,:final,:now)",
            id=receipt,
            actual=actual.model_dump_json(),
            final=final,
        )
        self.sql(
            "update sg_op set actual=:actual where " + OP,
            actual=actual.model_dump_json(),
        )
        self.close(None if final else "partial", result)
        state = (
            ("consumed" if self.r.ceiling.covers(actual) else "overrun")
            if final
            else "partial"
        )
        self.phase(state)
        if phase != "possible":
            self.event("reconciled" if final else "partial_receipt")
        pending = self.sql(
            "select phase from sg_op where "
            + CURRENT
            + " and phase in ('intent','claimed','possible','partial','unresolved')"
        ).all()
        if final and not self.flow["cancelled"]:
            self.task("completed")
            if not self.sql(
                "select 1 from sg_task where " + CURRENT + " and status!='completed'"
            ).first():
                status = "verifying"
        self.update(
            status,
            "reconcile"
            if any(x["phase"] in ("partial", "unresolved") for x in pending)
            else "resolved",
        )
        return state

    def cancel(self):
        unknown = False
        for row in self.sql("select nonce,phase from sg_op where " + CURRENT).all():
            self.params["n"] = row["nonce"]
            if row["phase"] in OPEN:
                self.close("cancelled")
                if row["phase"] in ("intent", "claimed"):
                    self.phase("released")
                else:
                    unknown = True
                    self.phase("unresolved")
            self.sql(
                "update sg_op set review='invalidated' where "
                + OP
                + " and review in ('requested','granted','consumed')"
            )
            self.event("cancel_fence")
        self.sql(
            "update sg_task set status='cancelled' where "
            + CURRENT
            + " and status!='completed'"
        )
        self.sql("update sg_flow set cancelled=true where " + SCOPE)
        self.update("cancelled", "reconcile" if unknown else "resolved")
        return "unresolved" if unknown else "cancelled"
