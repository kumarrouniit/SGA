"""Single-process control simulation. Never invokes a capability."""

from datetime import timedelta
from threading import RLock
from uuid import uuid5

from . import contracts as c
from .control_models import (
    Approval,
    Attestation,
    Decision,
    Event,
    Principal,
    Quote,
    Request,
    Reservation,
    updated,
)
from .registry import CapabilityRegistry
from .resources import balances, fits


class Controls:
    """Trusted composition root injects opaque handles and immutable attestations.
    One owner per workflow budget. No records deserialized from callers are grants."""

    def __init__(
        self, *, clock, principals, budget, policy, bindings, quotes=(), max_depth=6
    ):
        self._lock = RLock()
        self._clock = clock
        self._last = None
        self._policy = policy
        self._registry = CapabilityRegistry.standard()
        self._budget = c.ResourceBudget.model_validate(budget)
        self._people = {k: Principal.model_validate(v) for k, v in principals.items()}
        c.require(
            all(type(k) is object for k in principals),
            "opaque trusted handles required",
        )
        c.require(
            len({p.session for p in self._people.values()}) == len(principals),
            "duplicate session",
        )
        self._bindings = {
            x.request.nonce: Attestation.model_validate(x) for x in bindings
        }
        self._quotes = {q.id: Quote.model_validate(q) for q in quotes}
        c.require(
            len(self._bindings) == len(bindings) and len(self._quotes) == len(quotes),
            "duplicate binding",
        )
        self._depth = min(max_depth, 6)
        self._approvals = {}
        self._rows = {}
        self._grants = {}
        self._revoked = set()
        self._events = []
        self._breach = False

    def _now(self):
        t = c.utc(self._clock())
        if self._last and t < self._last:
            return None
        self._last = t
        return t

    def _log(self, r, reason, actor=None):
        b = self._budget
        self._events.append(
            Event(
                sequence=len(self._events) + 1,
                at=self._last,
                tenant=b.scope.tenant,
                property_id=b.scope.property,
                workflow=b.workflow_id,
                task=r.task,
                actor=actor or r.actor,
                policy=self._policy,
                digest=r.digest,
                reason=reason,
            )
        )
        return reason

    def events(self):
        with self._lock:
            return tuple(Event.model_validate(e) for e in self._events)

    def usage(self):
        with self._lock:
            return balances(self._budget, tuple(self._rows.values()))

    def _identity(self, handle, t):
        p = self._people.get(handle) if type(handle) is object else None
        if not p or not p.authenticated:
            return "identity"
        if p.session in self._revoked:
            return "revoked"
        if p.scope != self._budget.scope:
            return "scope"
        if p.policy != self._policy:
            return "stale"
        if not p.issued <= t < p.expires:
            return "expired"
        return None

    def _check(self, handle, r, t, qid, *, verified_parents=()):
        if not t:
            return "clock"
        err = self._identity(handle, t)
        if err:
            return err
        p = self._people[handle]
        b = self._budget
        if r.actor != p.actor or r.session != p.session:
            return "identity"
        if (
            r.workflow != b.workflow_id
            or r.scope != b.scope
            or any(x.scope != b.scope for x in r.evidence)
        ):
            return "scope"
        if (
            r.policy != self._policy
            or r.registry != self._registry.digest
            or r.version != "1.0.0"
        ):
            return "stale"
        if not b.created_at <= t < b.deadline:
            return "expired"
        try:
            s = self._registry.lookup(r.capability, r.version)
        except (KeyError, ValueError):
            return "unsupported"
        if s.availability not in ("available", "conditional"):
            return "unsupported"
        if set(s.permissions) & set(p.denies):
            return "denied"
        if p.role not in ("analyst", "admin") or not set(s.permissions) <= set(
            p.permissions
        ):
            return "permission"
        if (
            r.effects != s.effects
            or not set(s.effects) <= set(p.effects)
            or set(s.effects) & {"external_modify", "destructive"}
        ):
            return "effect"
        a = self._bindings.get(r.nonce)
        if not a or a.request != r:
            return "binding"
        if t >= a.expires:
            return "expired"
        if (
            not a.adapter
            or not set(s.preconditions) <= set(a.prerequisites)
            or not set(s.evidence) <= set(a.evidence_labels)
            or len(r.evidence) != len(a.evidence_labels)
        ):
            return "prerequisite"
        try:
            if not a.matches(s, self._registry):
                return "binding"
        except (ValueError, KeyError):
            return "binding"
        if a.proposal:
            plan = a.proposal.plan
            task = next(x for x in plan.tasks if x.id == r.task)
            if t >= task.deadline:
                return "expired"
            if (
                plan.created_at > t
                or plan.budget != b.id
                or any(
                    x.source != x.target and x.target == r.task and x.source not in verified_parents
                    for x in plan.dependencies
                )
            ):
                return "prerequisite"
            if not b.limit.covers(a.proposal.estimate):
                return "capacity"
        u = r.ceiling
        if (
            r.depth > self._depth
            or not u.covers(s.resources)
            or not u.revisions
            or not u.steps
            or not u.wall_ms
            or u.wall_ms > s.timeout_ms
            or u.wall_ms > (b.deadline - t).total_seconds() * 1000
            or u.retries > s.retries
        ):
            return "capacity"
        if (s.external and r.provider not in s.external) or (
            not s.external and r.provider is not None
        ):
            return "prerequisite"
        if (
            ("crawler" in s.external and not (u.pages and u.crawl_ms))
            or (
                "claude" in s.external
                and not (u.proposals and u.tokens_in and u.tokens_out)
            )
            or ("internal_write" in s.effects and not u.storage_bytes)
        ):
            return "capacity"
        if ("external_read" in s.effects and not u.api_calls) or (
            "database.read" in s.permissions and not u.db_rows
        ):
            return "capacity"
        if "paid_acquisition" in s.effects:
            q = self._quotes.get(qid) if type(qid) is c.UUID else None
            if (
                r.provider not in ("dataforseo", "claude")
                or not q
                or q.source != "synthetic"
                or q.scope != r.scope
                or q.operation != r.digest
                or q.provider != r.provider
                or q.quantity != r.quantity
                or not q.issued <= t < q.expires
                or not q.maximum
                or q.maximum <= 1
                or q.maximum > u.cost_micros
            ):
                return "quote"
        elif qid or u.cost_micros:
            return "quote"
        return None

    def _expiry(self, r, t, qid):
        a = self._bindings[r.nonce]
        end = min(a.expires, self._budget.deadline, t + timedelta(minutes=5))
        if a.proposal:
            end = min(
                end, next(x.deadline for x in a.proposal.plan.tasks if x.id == r.task)
            )
        if qid:
            end = min(end, self._quotes[qid].expires)
        return min(
            end,
            next(p.expires for p in self._people.values() if p.session == r.session),
        )

    def evaluate(self, handle, operation: Request, *, quote_id=None, reserve=False):
        """Preview, request approval or atomically consume and reserve. Never dispatch."""
        with self._lock:
            r = Request.model_validate(operation)
            t = self._now()

            def deny(code):
                return Decision(
                    operation=r, issued=self._last, reason=self._log(r, code)
                )

            err = self._check(handle, r, t, quote_id)
            if err:
                return deny(err)
            key = r.nonce
            if key in self._rows:
                return deny("replay")
            if any(
                x.operation.task == r.task and x.state not in ("released", "expired")
                for x in self._rows.values()
            ):
                return deny("conflict")
            end = self._expiry(r, t, quote_id)
            approval = None
            if (
                self._registry.lookup(r.capability, r.version).availability
                == "conditional"
            ):
                approval = self._approvals.get(key)
                q = self._quotes.get(quote_id)
                if not approval:
                    approval = Approval(
                        id=uuid5(key, r.digest),
                        operation=r,
                        quote=q,
                        created=t,
                        expires=end,
                        state="requested",
                    )
                    self._approvals[key] = approval
                    self._log(r, "requested")
                if approval.quote != q or approval.operation != r:
                    return deny("binding")
                if t >= approval.expires:
                    self._approvals[key] = updated(approval, state="expired")
                    return deny("expired")
                if approval.state != "granted":
                    return deny(
                        "approval" if approval.state == "requested" else approval.state
                    )
                if not self._valid_reviewer(approval, t):
                    return deny("revoked")
                end = min(end, approval.expires)
            if self._breach or not fits(self._budget, tuple(self._rows.values()), r):
                return deny("capacity")
            if reserve is not True:
                return deny("allowed")
            row = Reservation(
                operation=r,
                id=uuid5(key, "reservation:" + r.digest),
                state="reserved",
                expires=end,
            )
            grant = Decision(
                operation=r,
                reason="allowed",
                issued=t,
                expires=end,
                approval=approval.id if approval else None,
                reservation=row.id,
            )
            if approval:
                self._approvals[key] = updated(approval, state="consumed")
                self._log(r, "consumed")
            self._rows[key] = row
            self._grants[key] = Decision.model_validate(grant)
            self._log(r, "reserved")
            self._log(r, "allowed")
            return grant

    def _valid_reviewer(self, a, t):
        return any(
            p.session == a.reviewer and not self._identity(k, t)
            for k, p in self._people.items()
        )

    def review(self, handle, request: Request, action):
        with self._lock:
            r = Request.model_validate(request)
            t = self._now()
            if not t:
                return self._log(r, "clock")
            a = self._approvals.get(r.nonce)
            if not a or a.operation != r:
                return self._log(r, "binding")
            if self._identity(handle, t):
                return self._log(r, "authority")
            p = self._people[handle]
            role = "budget_approver" if "paid_acquisition" in r.effects else "reviewer"
            perm = "approve." + r.capability
            if (
                p.role != role
                or p.actor == r.actor
                or perm not in p.permissions
                or perm in p.denies
                or not set(r.effects) <= set(p.effects)
            ):
                return self._log(r, "authority", p.actor)
            if t >= a.expires:
                return self._log(r, "expired", p.actor)
            if action not in ("granted", "denied", "revoked", "invalidated") or (
                a.state != "requested"
                and not (
                    a.state in ("consumed", "granted")
                    and action in ("revoked", "invalidated")
                )
            ):
                return self._log(r, "replay", p.actor)
            self._approvals[r.nonce] = updated(
                a, state=action, reviewer=p.session, decided=t
            )
            return self._log(r, action, p.actor)

    def revoke_session(self, handle):
        """Trusted source callback, never a client method."""
        with self._lock:
            self._revoked.add(self._people[handle].session)

    def revalidate(self, handle, decision, *, mark_possible=False):
        with self._lock:
            t = self._now()
            if type(decision) is not Decision:
                return False
            r = decision.operation
            row = self._rows.get(r.nonce)
            a = self._approvals.get(r.nonce)
            qid = a.quote.id if a and a.quote else None
            ok = bool(
                t
                and row
                and row.state == "reserved"
                and self._grants.get(r.nonce) == decision
                and t < row.expires
                and not self._breach
                and not self._check(handle, r, t, qid)
                and (not a or (a.state == "consumed" and self._valid_reviewer(a, t)))
            )
            if ok and mark_possible:
                self._rows[r.nonce] = updated(row, state="possible_dispatch")
            self._log(
                r,
                ("possible_dispatch" if mark_possible else "revalidated")
                if ok
                else "denied",
            )
            return ok

    def settle(self, handle, operation, action, actual=None):
        """Synthetic trusted accounting observations. Uncertainty never frees capacity."""
        with self._lock:
            t = self._now()
            r = Request.model_validate(operation)
            if not t:
                return self._log(r, "clock")
            if self._identity(handle, t):
                return self._log(r, "authority")
            p = self._people[handle]

            def log(code):
                return self._log(r, code, p.actor)

            if (
                p.role != "accountant"
                or "settle" not in p.permissions
                or "settle" in p.denies
            ):
                return log("authority")
            row = self._rows.get(r.nonce)
            if not row or row.operation != r:
                return log("binding")
            if row.state not in ("reserved", "possible_dispatch", "unresolved"):
                return log("replay")
            if action == "release" and row.state == "reserved" and actual is None:
                state = "expired" if t >= row.expires else "released"
            elif action == "unknown" and row.state != "unresolved" and actual is None:
                state = "unresolved"
            elif action == (
                "reconcile" if row.state == "unresolved" else "consume"
            ) and isinstance(actual, c.Usage):
                actual = c.Usage.model_validate(actual)
                if not r.ceiling.covers(actual):
                    state = "overrun"
                    self._breach = True
                elif action == "reconcile":
                    state = "reconciled"
                else:
                    state = "consumed" if actual == r.ceiling else "partial"
            else:
                return log("conflict")
            self._rows[r.nonce] = updated(row, state=state, actual=actual)
            return log(state)
