"""Versioned local orchestration boundary. No transport or executable callbacks."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import contracts as c
from .action_review import Review as ActionReview
from .evidence_plan import Advice
from .investigation import Report as InvestigationReport
from .planning_models import Proposal
from .verification import Assessment


class Model(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Bound(Model):
    version: Literal["1.0"]
    tenant: c.ID
    property: c.ID
    workflow: c.ID


class Preview(Bound):
    action: Literal["interpret", "plan", "requirements", "capabilities", "preview"]
    objective: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    supplied: bool = False


class Current(Bound):
    revision: int = Field(ge=1, le=3)
    plan: c.ID
    policy: c.Hash
    evidence: c.Hash


class Inspect(Current):
    action: Literal[
        "status",
        "approvals",
        "result",
        "verification",
        "revision_preview",
        "recovery",
        "audit",
    ]


class Initialize(Current):
    action: Literal["initialize"]
    objective: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    idempotency_key: c.ID


class Command(Current):
    action: Literal["advance", "cancel", "install"]
    sequence: int = Field(ge=1, lt=2**63)
    successor: c.Hash | None = None

    @model_validator(mode="after")
    def match(self):
        if (self.action == "install") != (self.successor is not None):
            raise ValueError("successor")
        return self


class Review(Current):
    action: Literal["grant", "deny", "revoke"]
    approval: c.ID
    operation: c.Hash
    capability: c.Key


class Operation(Model):
    approval: UUID
    operation: c.Hash
    capability: c.Key
    review: str
    phase: str
    expires: datetime


class Task(Model):
    task: UUID
    capability: c.Key
    state: str
    reused: bool


class Revision(Model):
    revision: int
    plan: UUID
    evidence: c.Hash
    digest: c.Hash
    trigger: tuple[str, ...]
    retained: tuple[UUID, ...]
    invalidated: tuple[UUID, ...]
    added: tuple[UUID, ...]
    previous_edges: tuple[tuple[UUID, UUID], ...]
    edges: tuple[tuple[UUID, UUID], ...]
    previous_costs: dict[UUID, c.Usage]
    costs: dict[UUID, c.Usage]
    requires_review: Literal[True] = True
    authorized: Literal[False] = False
    stop: str = (
        "No progress, unresolved effects, insufficient resources or three revisions"
    )


class Finding(Model):
    rule: Literal[
        "TITLE_MISSING_OR_EMPTY", "ONPAGE_TITLE_MISSING", "JSONLD_PARSE_ERROR"
    ]
    target_digest: c.Hash
    artifact: c.Hash


class State(Model):
    lifecycle: str
    recovery: str
    sequence: int
    checkpoint: int | None
    transitions: int
    events: int
    receipts: int
    tasks: tuple[Task, ...]
    approvals: tuple[Operation, ...]
    accounting: dict[str, dict[str, int]]
    provenance: str
    observed: datetime
    assessment: Assessment | None
    artifacts: tuple[str, ...]
    coverage: dict[str, str]
    report_checks: dict[str, bool]
    execution_completed: bool
    objective_satisfied: bool
    implementation_performed: Literal[False] = False
    outcome_observed: Literal[False] = False
    causal_improvement: Literal[False] = False


Error = Literal[
    "invalid_request",
    "unsupported_objective",
    "missing_evidence",
    "conflicting_evidence",
    "clarification_required",
    "unauthorized",
    "forbidden_scope",
    "approval_required",
    "approval_invalid",
    "stale_revision",
    "resource_exhausted",
    "invalid_evidence",
    "incompatible_capability",
    "workflow_cancelled",
    "reconciliation_required",
    "recovery_blocked",
    "internal_fault",
    "idempotency_conflict",
    "no_progress",
]


class Qualified(Model):
    identity: c.Hash
    capability: c.Key
    artifact: c.Hash
    source: c.Hash
    subjects: tuple[c.Hash, ...]
    observed: tuple[datetime, ...]
    claim: str
    supported: bool
    conflicts: tuple[str, ...]
    limitations: tuple[str, ...]
    complete: bool
    verification: str = "Recheck the scoped observation with a fresh independent source"


class AdviceLink(Model):
    review: ActionReview
    related: tuple[c.Hash, ...]
    source: c.Hash
    prerequisite: str
    follow_up: str = "Repeat the scoped audit and compare original observations before claiming remediation"


class Reply(Model):
    investigation: InvestigationReport | None = None
    qualified: tuple[Qualified, ...] = ()
    advice_links: tuple[AdviceLink, ...] = ()
    version: Literal["1.0"] = "1.0"
    disposition: str
    next_action: str
    error: Error | None = None
    binding: Current | None = None
    actor: UUID | None = None
    session: UUID | None = None
    objective_id: UUID | None = None
    limits: c.Usage | None = None
    proposal: Proposal | None = None
    requirements: Advice | None = None
    capabilities: tuple[c.CapabilitySpec, ...] = ()
    predicates: dict[str, tuple[str, ...]] = {}
    state: State | None = None
    findings: tuple[Finding, ...] = ()
    recommendations: tuple[ActionReview, ...] = ()
    revision: Revision | None = None
    authorized: Literal[False] = False
    dispatchable: Literal[False] = False
    limitations: tuple[str, ...] = (
        "Synthetic observations only",
        "No implementation or causal verification",
    )
