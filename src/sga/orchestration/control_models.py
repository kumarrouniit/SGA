"""Internal synthetic authority inputs and public snapshots. No bearer grants."""

from hashlib import sha256
from typing import Literal

from pydantic import model_validator

from . import contracts as c
from .planning_models import Proposal
from .registry import CapabilityRegistry

Reason = Literal[
    "allowed",
    "identity",
    "expired",
    "revoked",
    "permission",
    "denied",
    "scope",
    "stale",
    "effect",
    "prerequisite",
    "capacity",
    "binding",
    "replay",
    "authority",
    "approval",
    "quote",
    "unsupported",
    "unresolved",
    "reconciled",
    "released",
    "partial",
    "overrun",
    "consumed",
    "granted",
    "invalidated",
    "requested",
    "reserved",
    "rejected",
    "clock",
    "conflict",
    "possible_dispatch",
    "revalidated",
]
ApprovalState = Literal[
    "requested", "granted", "denied", "expired", "revoked", "consumed", "invalidated"
]
ReservationState = Literal[
    "reserved",
    "possible_dispatch",
    "unresolved",
    "consumed",
    "released",
    "expired",
    "partial",
    "reconciled",
    "overrun",
]


class Principal(c.Value):
    actor: c.ID
    session: c.ID
    scope: c.Scope
    authenticated: bool
    source: Literal["synthetic"]
    role: Literal["analyst", "admin", "reviewer", "budget_approver", "accountant"]
    permissions: tuple[c.Code, ...]
    denies: tuple[c.Code, ...] = ()
    effects: tuple[c.Effect, ...]
    policy: c.Hash
    issued: c.Instant
    expires: c.Instant

    @model_validator(mode="after")
    def window(self):
        c.require(self.issued < self.expires, "invalid session")
        return self


class Request(c.Value):
    scope: c.Scope
    actor: c.ID
    session: c.ID
    workflow: c.ID
    task: c.ID
    revision: c.Revision
    plan_digest: c.Hash
    capability: c.Code
    version: c.Text
    registry: c.Hash
    policy: c.Hash
    params: c.Hash
    effects: c.Effects
    ceiling: c.Usage
    depth: c.Positive
    nonce: c.ID
    provider: c.Code | None = None
    quantity: c.Positive = 1
    evidence: tuple[c.Ref, ...]

    @property
    def digest(self):
        return sha256(self.model_dump_json().encode()).hexdigest()


class Attestation(c.Value):
    """Only provisioned through the trusted synthetic fixture boundary."""

    request: Request
    proposal: Proposal | None = None
    adapter: bool
    prerequisites: tuple[c.Code, ...]
    evidence_labels: tuple[c.Code, ...]
    expires: c.Instant

    def matches(self, spec, registry: CapabilityRegistry):
        r = self.request
        if spec.availability == "conditional":
            return self.proposal is None
        p = self.proposal
        if not p or p.status != "valid" or not p.plan or p.authorized:
            return False
        plan = p.plan
        registry.validate_plan(plan)
        c.validate_links(plan, p.interpretation.objective, *plan.tasks, *p.requirements)
        task = next((x for x in plan.tasks if x.id == r.task), None)
        if not task:
            return False
        return (
            plan.workflow_id == r.workflow
            and plan.revision == r.revision
            and plan.scope == task.scope == p.interpretation.objective.scope == r.scope
            and r.plan_digest == sha256(plan.model_dump_json().encode()).hexdigest()
            and task.input.digest == r.params
            and task.capability == spec.key
            and task.status == "created"
            and all(x.scope == r.scope for x in p.requirements)
            and set(spec.evidence)
            <= {x.kind for x in p.requirements if x.task == r.task and x.mandatory}
            and all(x.scope == r.scope and x.input.scope == r.scope for x in plan.tasks)
            and all(x.scope == r.scope for x in plan.dependencies)
            and all(
                x.scope == r.scope
                for x in p.interpretation.objective.targets
                + p.interpretation.objective.supplied
            )
            and {x.id for x in p.requirements if x.task == task.id}
            == set(task.requirements)
            and all(
                any(n.label == label and ref.id in n.matches for n in p.needs)
                for label, ref in zip(self.evidence_labels, r.evidence, strict=True)
            )
            and all(n.optional or n.status == "supplied" for n in p.needs)
        )


class Quote(c.Value):
    id: c.ID
    scope: c.Scope
    operation: c.Hash
    provider: c.Code
    unit: c.Code
    quantity: c.Positive
    currency: Literal["USD"] = "USD"
    maximum: c.Positive | None
    source: Literal["synthetic", "estimate"]
    pricing: c.Version
    issued: c.Instant
    expires: c.Instant

    @model_validator(mode="after")
    def window(self):
        c.require(self.issued < self.expires, "invalid quotation")
        return self


class Approval(c.Value):
    id: c.ID
    operation: Request
    quote: Quote | None
    created: c.Instant
    expires: c.Instant
    state: ApprovalState
    reviewer: c.ID | None = None
    decided: c.Instant | None = None


class Reservation(c.Value):
    operation: Request
    id: c.ID
    state: ReservationState
    expires: c.Instant
    actual: c.Usage | None = None


class Decision(c.Value):
    operation: Request
    reason: Reason
    issued: c.Instant
    expires: c.Instant | None = None
    approval: c.ID | None = None
    reservation: c.ID | None = None
    dispatchable: Literal[False] = False

    @property
    def explanation(self):
        return {
            "allowed": "Reserved for simulation only",
            "binding": "Operation differs from trusted binding",
            "quote": "Trusted bounded pricing required",
            "capacity": "Insufficient remaining resources",
            "clock": "Trusted time moved backwards",
            "prerequisite": "Required evidence or runtime prerequisite absent",
            "approval": "Single-use approval required",
            "authority": "Independent authority required",
            "scope": "Scope inconsistent",
            "stale": "Version no longer valid",
            "replay": "Duplicate operation",
        }.get(self.reason, self.reason.replace("_", " "))


class Event(c.Value):
    sequence: c.Positive
    at: c.Instant
    tenant: c.ID
    property_id: c.ID
    workflow: c.ID
    task: c.ID
    actor: c.ID
    policy: c.Hash
    digest: c.Hash
    reason: Reason


def updated(obj, **kwargs):
    return type(obj).model_validate({**obj.model_dump(), **kwargs})
