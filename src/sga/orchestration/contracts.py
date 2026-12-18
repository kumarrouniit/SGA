"""Version 1 wire contracts. Structural validation conveys no authority."""

from datetime import UTC, datetime
from graphlib import TopologicalSorter
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from sga.schemas import StrictModel


def require(ok, message):
    if not ok:
        raise ValueError(message)


def utc(t: datetime):
    require(
        t.tzinfo is not None and t.utcoffset() is not None, "aware timestamp required"
    )
    return t.astimezone(UTC)


Instant = Annotated[datetime, AfterValidator(utc)]
N = Annotated[int, Field(ge=0, le=2**63 - 1)]
Positive = Annotated[int, Field(gt=0, le=2**63 - 1)]
Text = Annotated[str, Field(min_length=1, max_length=4096)]
Code = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{0,79}$")]
Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Version = Literal["1.0.0"]
Effect = Literal[
    "local_read",
    "external_read",
    "paid_acquisition",
    "internal_write",
    "external_modify",
    "destructive",
]
Availability = Literal["available", "conditional", "incomplete", "unavailable"]
Kind = Literal[
    "observation",
    "source_statement",
    "business",
    "inference",
    "hypothesis",
    "intervention",
    "verified_outcome",
]
Quality = Literal["unknown", "limited", "medium", "high", "direct"]
Coverage = Literal["complete", "partial", "absent"]
Verdict = Literal["pass", "fail", "unknown"]
Terminal = Literal["completed", "partially_completed", "failed", "blocked", "cancelled"]
Active = Literal[
    "created",
    "awaiting_clarification",
    "awaiting_evidence",
    "ready",
    "running",
    "awaiting_approval",
    "verifying",
]
TaskState = Terminal | Active | Literal["skipped"]
WorkflowStatus = Terminal | Active | Literal["interpreting", "planning"]
TERMINAL = ("completed", "partially_completed", "failed", "blocked", "cancelled")
ObjectiveKind = Literal[
    "audit",
    "technical",
    "traffic_decline",
    "ranking_decline",
    "ctr",
    "conversions",
    "cannibalization",
    "competitors",
    "intent",
    "map_query",
    "local",
    "business",
    "evidence",
    "content",
    "performance",
    "links",
    "research",
    "report",
    "recheck",
    "publish",
]
Predicate = Literal[
    "verified",
    "coverage",
    "classification",
    "diagnosis",
    "report",
    "review",
    "comparison",
    "resolved",
    "partial_allowed",
    "evidence",
    "approval",
    "applicable",
]
ID = Annotated[UUID, AfterValidator(lambda v: v if v.int else invalid_id())]


def invalid_id():
    raise ValueError("nil identifier")


class Value(StrictModel):
    model_config = ConfigDict(
        strict=True, frozen=True, revalidate_instances="always", allow_inf_nan=False
    )

    @model_validator(mode="after")
    def bounded(self):
        for name in type(self).model_fields:
            seq = getattr(self, name)
            if isinstance(seq, tuple):
                require(len(seq) <= 1024, "collection too large")
                ids = [getattr(item, "id", item) for item in seq]
                require(len(set(ids)) == len(ids), f"duplicate {name}")
        return self


class Interval(Value):
    start: Instant
    end: Instant

    @model_validator(mode="after")
    def ordered(self):
        require(self.start < self.end, "invalid interval")
        return self


class Scope(Value):
    tenant: ID
    property: ID
    subject: ID
    hosts: Annotated[
        tuple[
            Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]$")], ...
        ],
        Field(min_length=1),
    ]
    market: Code | None = None
    language: Code | None = None
    device: Literal["desktop", "mobile", "tablet"] | None = None
    window: Interval | None = None

    def contains(self, other):
        return (
            (self.tenant, self.property) == (other.tenant, other.property)
            and set(other.hosts) <= set(self.hosts)
            and all(
                getattr(self, k) is None or getattr(self, k) == getattr(other, k)
                for k in ("market", "language", "device", "window")
            )
        )


class Schema(Value):
    name: Annotated[str, Field(pattern=r"^[A-Z][A-Za-z0-9]{1,79}$")]
    version: Version


class Ref(Value):
    id: ID
    scope: Scope
    binding: Schema
    digest: Hash


class Key(Value):
    id: Annotated[str, Field(pattern=r"^seo\.[a-z][a-z0-9_]{0,47}$")]
    version: Version


class Record(Value):
    id: ID
    scope: Scope
    workflow_id: ID
    schema_version: Version
    created_at: Instant

    @model_validator(mode="after")
    def scoped(self):
        refs = {}
        for field in type(self).model_fields:
            value = getattr(self, field)
            for item in value if isinstance(value, tuple) else (value,):
                if isinstance(item, (Ref, Record)):
                    require(self.scope.contains(item.scope), "scope mismatch")
                    require(
                        item.id != self.id and refs.setdefault(item.id, item) == item,
                        "ambiguous reference",
                    )
                    if isinstance(item, Record):
                        require(
                            item.workflow_id == self.workflow_id, "workflow mismatch"
                        )
        return self


Predicates = Annotated[tuple[Predicate, ...], Field(min_length=1)]
Codes = Annotated[tuple[Code, ...], Field(min_length=1)]
Effects = Annotated[tuple[Effect, ...], Field(min_length=1)]
Refs = Annotated[tuple[Ref, ...], Field(min_length=1)]
Revision = Annotated[int, Field(ge=1, le=3)]


class Objective(Record):
    origin: Literal["api", "dashboard", "operator"]
    text: Text
    business: Text
    kind: ObjectiveKind
    targets: Refs
    questions: tuple[Text, ...]
    success: Predicates
    constraints: tuple[Code, ...]
    assumptions: tuple[Text, ...]
    supplied: tuple[Ref, ...]
    ambiguity: tuple[Text, ...]


class Task(Record):
    goal: ObjectiveKind
    capability: Key
    input: Ref
    status: TaskState
    required: bool
    requirements: tuple[ID, ...]
    approvals: tuple[ID, ...]
    completion: Predicates
    attempt: N
    effect_key: Hash
    deadline: Instant
    lease_epoch: N

    @model_validator(mode="after")
    def valid_task(self):
        require(self.deadline > self.created_at, "deadline")
        require(
            self.status != "awaiting_approval" or self.approvals, "approval missing"
        )
        require(
            self.status != "awaiting_evidence" or self.requirements,
            "requirements missing",
        )
        require(
            self.status
            not in ("running", "verifying", "completed", "partially_completed")
            or self.attempt,
            "missing attempt",
        )
        require(not self.required or self.status != "skipped", "required task skipped")
        return self


class TaskDependency(Record):
    source: ID
    target: ID
    kind: Literal["success", "settled", "evidence", "approval", "branch"]
    predicate: Predicate
    required: bool

    @model_validator(mode="after")
    def edge(self):
        require(self.source != self.target, "self dependency")
        require(
            self.predicate
            in {
                "success": {"verified"},
                "settled": {"partial_allowed"},
                "evidence": {"evidence"},
                "approval": {"approval"},
                "branch": {"applicable"},
            }[self.kind],
            "predicate mismatch",
        )
        return self


class ExecutionPlan(Record):
    objective: ID
    revision: Revision
    parent_revision: Revision | None = None
    registry_digest: Hash
    tasks: Annotated[tuple[Task, ...], Field(min_length=1, max_length=24)]
    dependencies: tuple[TaskDependency, ...]
    budget: ID
    success: Predicates
    reason: Literal["initial", "clarification", "evidence", "recovery"]

    @model_validator(mode="after")
    def dag(self):
        require(
            self.parent_revision == (self.revision - 1 or None)
            and (self.reason == "initial") == (self.revision == 1),
            "revision chain",
        )
        graph = {t.id: set() for t in self.tasks}
        for d in self.dependencies:
            require(d.source in graph and d.target in graph, "unknown task")
            require(d.source not in graph[d.target], "duplicate edge")
            graph[d.target].add(d.source)
        depths = {}
        for k in TopologicalSorter(graph).static_order():
            depths[k] = 1 + max((depths[p] for p in graph[k]), default=0)
            require(depths[k] <= 6, "dependency depth")
        return self


class Usage(Value):
    tasks: N = 0
    revisions: N = 0
    steps: N = 0
    concurrent: N = 0
    wall_ms: N = 0
    pages: N = 0
    crawl_ms: N = 0
    api_calls: N = 0
    proposals: N = 0
    tokens_in: N = 0
    tokens_out: N = 0
    currency: Literal["USD"] = "USD"
    cost_micros: N = 0
    retries: N = 0
    db_rows: N = 0
    storage_bytes: N = 0

    def covers(self, *amounts):
        return all(
            sum(getattr(a, k) for a in amounts) <= getattr(self, k)
            for k in type(self).model_fields
            if k != "currency"
        )


class ProviderLimit(Value):
    id: Code
    limit: Usage


class ResourceBudget(Record):
    limit: Usage
    reserved: Usage
    consumed: Usage
    unresolved: Usage
    provider_limits: tuple[ProviderLimit, ...]
    deadline: Instant

    @model_validator(mode="after")
    def fits(self):
        require(
            self.deadline > self.created_at
            and self.limit.covers(self.reserved, self.consumed, self.unresolved),
            "budget exceeded",
        )
        require(
            all(self.limit.covers(p.limit) for p in self.provider_limits),
            "provider ceiling",
        )
        return self


class CapabilitySpec(Value):
    schema_version: Version
    key: Key
    owner: Literal["SEO"]
    description: Text
    objectives: Annotated[tuple[ObjectiveKind, ...], Field(min_length=1)]
    availability: Availability
    input_schema: Schema
    output_schema: Schema
    evidence: Codes
    optional: tuple[Code, ...]
    preconditions: Codes
    supports: Codes
    excludes: Codes
    permissions: Codes
    external: tuple[Code, ...]
    effects: Effects
    resources: Usage
    retries: Annotated[int, Field(ge=0, le=1)]
    timeout_ms: Annotated[int, Field(gt=0, le=900000)]
    failures: Codes
    validators: Codes
    completion: Predicates
    adapter_requirement: Text

    @property
    def digest(self):
        return sha256(self.model_dump_json().encode()).hexdigest()

    @model_validator(mode="after")
    def consistency(self):
        effects = set(self.effects)
        require(
            not set(self.evidence).intersection(self.optional)
            and not set(self.supports).intersection(self.excludes),
            "overlap",
        )
        require(
            not effects.intersection({"external_modify", "destructive"})
            or self.availability == "unavailable",
            "disabled effect",
        )
        require(
            not self.external
            or effects.intersection(
                {"external_read", "paid_acquisition", "external_modify"}
            ),
            "undeclared external effect",
        )
        require(
            self.availability != "available" or effects == {"local_read"},
            "nonlocal path needs gating",
        )
        require(
            "external_read" not in effects or self.external,
            "missing external dependency",
        )
        require(not self.resources.api_calls or self.external, "missing provider")
        paid = "paid_acquisition" in effects
        require(
            paid == bool(self.resources.cost_micros)
            and (
                not paid
                or (self.external and not self.retries and self.resources.api_calls)
            ),
            "invalid spend",
        )
        require(self.resources.retries == self.retries, "retry mismatch")
        require(
            not self.external or self.availability != "available",
            "external prerequisite",
        )
        return self


class TaskSnapshot(Value):
    id: ID
    status: TaskState
    required: bool


class WorkflowState(Record):
    objective: ID
    plan: Ref | None = None
    revision: Revision
    status: WorkflowStatus
    tasks: Annotated[tuple[TaskSnapshot, ...], Field(max_length=24)]
    gaps: tuple[ID, ...]
    evidence: tuple[Ref, ...]
    approvals: tuple[ID, ...]
    budget: ID
    results: tuple[Ref, ...]
    checks: tuple[Ref, ...]
    replans: Annotated[int, Field(ge=0, le=2)]
    steps: Annotated[int, Field(ge=0, le=128)]
    cancel_requested: bool
    next_event: N
    deadline: Instant
    checkpoint: Ref | None = None

    @model_validator(mode="after")
    def consistent(self):
        require(
            self.deadline > self.created_at and self.revision == self.replans + 1,
            "state bounds",
        )
        if self.tasks or self.status in (
            "ready",
            "running",
            "completed",
            "partially_completed",
        ):
            require(self.plan and self.tasks, "plan and tasks required")
        if self.status in TERMINAL:
            require(
                all(t.status in TERMINAL or t.status == "skipped" for t in self.tasks),
                "active terminal task",
            )
            require(
                self.cancel_requested == (self.status == "cancelled"),
                "cancellation mismatch",
            )
        if self.status == "completed":
            require(
                not self.gaps
                and self.checks
                and all(not t.required or t.status == "completed" for t in self.tasks),
                "unresolved completion",
            )
        if self.status == "partially_completed":
            require(self.checks and self.gaps and self.results, "partial outcome")
        if self.status == "awaiting_approval":
            require(self.approvals, "missing approval")
        if self.status == "awaiting_evidence":
            require(self.gaps, "missing gap")
        if self.status == "created":
            require(
                not (self.tasks or self.results or self.checks or self.plan),
                "premature results",
            )
        return self


class EvidenceRequirement(Record):
    kind: Code
    task: ID
    subject: Ref
    acceptable_sources: Codes
    max_age_s: Positive
    min_quality: Quality
    coverage: Coverage
    mandatory: bool
    producers: tuple[Key, ...]
    conflict_rule: Literal["hold", "review", "separate"]


class EvidenceRecord(Record):
    requirement: ID
    kind: Kind
    source_id: Code
    locator: Text
    observed: Instant
    acquired: Instant
    expires: Instant
    payload: Ref
    completeness: Coverage
    polarity: Literal["positive", "negative", "absent", "unknown"]
    quality: Quality
    parents: tuple[Ref, ...]
    contradicts: tuple[Ref, ...]
    verification: Verdict

    @model_validator(mode="after")
    def provenance(self):
        require(
            self.observed <= self.acquired <= self.created_at
            and self.acquired < self.expires,
            "evidence time",
        )
        require(
            (self.completeness == "absent") == (self.polarity == "absent"),
            "absence is not negative evidence",
        )
        if self.kind in ("inference", "hypothesis", "intervention", "verified_outcome"):
            require(self.parents, "missing derivation")
        if self.kind == "verified_outcome":
            require(
                self.verification == "pass"
                and self.completeness == "complete"
                and not self.contradicts,
                "unverified outcome",
            )
        if self.completeness == "absent":
            require(self.verification != "pass", "verified absent input")
        return self


class Finding(Record):
    subject: Ref
    type: Code
    epistemic: Kind
    statement: Text
    evidence: Refs
    counterevidence: tuple[Ref, ...]
    strength: Quality
    limits: tuple[Text, ...]
    verification: Verdict

    @model_validator(mode="after")
    def grounded(self):
        require(
            not set(self.evidence).intersection(self.counterevidence),
            "contradictory citations",
        )
        if self.epistemic == "verified_outcome":
            require(
                self.verification == "pass" and not self.counterevidence,
                "unverified finding",
            )
        return self


class Recommendation(Record):
    subject: Ref
    kind: Literal[
        "technical defect",
        "content defect",
        "optimization",
        "availability",
        "restriction",
        "experiment",
        "review",
        "insufficient",
        "no action",
    ]
    public_category: Literal[
        "Implementation-ready correction",
        "Manual review required",
        "Confirmed technical defect",
        "Content optimization opportunity",
        "Strategic opportunity",
        "Experiment recommended",
        "Insufficient evidence",
        "No action required",
    ]
    findings: Annotated[tuple[ID, ...], Field(min_length=1)]
    evidence: Refs
    observed: Text
    confirmed: bool
    ready: bool
    owner: ID | None = None
    business: tuple[Ref, ...]
    relevance: Text
    alternatives: tuple[Text, ...]
    action: Text | None = None
    prerequisites: tuple[Code, ...]
    mechanism: Text
    strength: Quality
    uncertainty: tuple[Text, ...]
    verify: Codes
    measurement: Codes
    no_intervention: Text
    priority: Literal["High", "Medium", "Low", "Hold"]
    outcome: Literal["not verified", "verified", "failed"]

    @model_validator(mode="after")
    def projection(self):
        labels = {
            "technical defect": (
                "Implementation-ready correction",
                "Confirmed technical defect",
            ),
            "optimization": (
                "Content optimization opportunity",
                "Strategic opportunity",
            ),
            "experiment": ("Experiment recommended",),
            "insufficient": ("Insufficient evidence",),
            "no action": ("No action required",),
        }
        require(
            self.public_category in labels.get(self.kind, ("Manual review required",)),
            "public projection",
        )
        require(
            self.confirmed == (self.kind in ("technical defect", "content defect")),
            "defect mismatch",
        )
        require(
            self.ready == (self.public_category == "Implementation-ready correction"),
            "readiness mismatch",
        )
        require(not self.ready or (self.action and self.prerequisites), "unsafe edit")
        require(self.kind != "no action" or not self.action, "unexpected proposal")
        return self


class Operation(Record):
    task: ID
    actor: ID
    plan_revision: Revision
    capability: Key
    effects: Effects
    target: Ref
    digest: Hash
    expires: Instant

    @model_validator(mode="after")
    def expiry(self):
        require(self.expires > self.created_at, "expired at request")
        return self


class PolicyDecision(Operation):
    version: Hash
    disposition: Literal["allow", "deny", "approval", "blocked"]
    reasons: Codes

    @model_validator(mode="after")
    def disabled(self):
        if set(self.effects) & {"external_modify", "destructive"}:
            require(self.disposition in ("deny", "blocked"), "operation disabled")
        return self


class ApprovalRequest(Operation):
    policy: ID
    ceiling: Usage
    allowed_role: Literal["reviewer", "budget_approver"]
    status: Literal["pending", "approved", "rejected", "expired", "revoked"]
    decider: ID | None = None
    decided_at: Instant | None = None

    @model_validator(mode="after")
    def disposition(self):
        require(not set(self.effects) & {"external_modify", "destructive"}, "disabled")
        decided = self.status in ("approved", "rejected", "revoked")
        require(
            (self.decider is not None) == decided
            and (self.decided_at is not None) == decided,
            "decision metadata",
        )
        if decided:
            require(self.created_at <= self.decided_at < self.expires, "decision time")
        if "paid_acquisition" in self.effects:
            require(
                self.allowed_role == "budget_approver"
                and self.actor != self.decider
                and self.ceiling.cost_micros,
                "paid approval",
            )
        else:
            require(not self.ceiling.cost_micros, "unexpected spend")
        return self

    def validate_binding(self, policy: PolicyDecision):
        require(
            policy.id == self.policy
            and policy.disposition == "approval"
            and policy.created_at <= self.created_at
            and self.expires <= policy.expires,
            "policy mismatch",
        )
        for field in (
            "workflow_id",
            "scope",
            "task",
            "actor",
            "plan_revision",
            "capability",
            "effects",
            "target",
            "digest",
        ):
            require(
                getattr(self, field) == getattr(policy, field), "operation mismatch"
            )


class ExecutionResult(Record):
    task: ID
    attempt: N
    fence: N
    disposition: Literal[
        "success", "partial", "failure", "unknown", "blocked", "cancelled"
    ]
    output: Ref | None = None
    observations: tuple[Ref, ...]
    usage: Usage
    error: Code | None = None
    missing: tuple[ID, ...]
    provider_receipt: Ref | None = None
    output_validity: Verdict
    sufficiency: Verdict

    @model_validator(mode="after")
    def result(self):
        if self.disposition in ("success", "partial"):
            require(
                self.attempt and self.output and self.error is None, "output required"
            )
            require(
                bool(self.missing) == (self.disposition == "partial"), "missing result"
            )
        else:
            require(
                self.error
                and not self.output
                and self.output_validity != "pass"
                and self.sufficiency != "pass",
                "contradictory failure",
            )
        require(not self.missing or self.sufficiency != "pass", "unresolved evidence")
        require(self.disposition != "unknown" or self.attempt, "undispatched effect")
        return self


class Check(Value):
    id: Code
    verdict: Verdict


class VerificationResult(Record):
    target: Ref
    validator: Key
    status: Verdict
    checks: Annotated[tuple[Check, ...], Field(min_length=1)]
    supporting: tuple[Ref, ...]
    gaps: tuple[ID, ...]
    reasons: Codes

    @model_validator(mode="after")
    def consistent(self):
        states = {c.verdict for c in self.checks}
        expected = (
            "fail"
            if "fail" in states
            else "unknown"
            if "unknown" in states or self.gaps
            else "pass"
        )
        require(
            self.status == expected and (expected != "pass" or self.supporting),
            "inconsistent verification",
        )
        return self


class WorkflowOutcome(Record):
    objective: ID
    terminal: Terminal
    answered: tuple[Predicate, ...]
    mandatory: Predicates
    findings: tuple[ID, ...]
    recommendations: tuple[ID, ...]
    unresolved: tuple[ID, ...]
    verification: tuple[Ref, ...]
    limitations: tuple[Text, ...]
    usage: Usage
    next_steps: tuple[Text, ...]

    @model_validator(mode="after")
    def completion(self):
        if self.terminal == "completed":
            require(
                not self.unresolved
                and set(self.mandatory) <= set(self.answered)
                and self.verification,
                "incomplete workflow",
            )
        elif self.terminal == "partially_completed":
            require(
                self.answered
                and self.unresolved
                and self.verification
                and self.limitations,
                "missing partial evidence",
            )
        return self


def validate_links(*records: Record) -> None:
    """Validate references within a supplied snapshot. Missing records remain unresolved."""
    index = {}
    for record in records:
        require(record.id not in index, "duplicate record")
        index[record.id] = record

    def linked(source, key, expected):
        target = index.get(key)
        if target is not None:
            require(
                isinstance(target, expected)
                and source.workflow_id == target.workflow_id
                and source.scope.contains(target.scope),
                "incompatible reference",
            )
        return target

    parents = {}
    for record in records:
        for field in type(record).model_fields:
            value = getattr(record, field)
            for ref in value if isinstance(value, tuple) else (value,):
                if isinstance(ref, Ref) and ref.id in index:
                    target = linked(record, ref.id, Record)
                    require(
                        ref.scope == target.scope
                        and ref.binding.name == type(target).__name__
                        and ref.digest
                        == sha256(target.model_dump_json().encode()).hexdigest(),
                        "reference digest or binding",
                    )
        if isinstance(record, WorkflowState) and record.plan:
            plan = linked(record, record.plan.id, ExecutionPlan)
            if plan:
                require(
                    (record.revision, record.objective, record.budget)
                    == (plan.revision, plan.objective, plan.budget)
                    and {t.id: t.required for t in record.tasks}
                    == {t.id: t.required for t in plan.tasks},
                    "state plan mismatch",
                )
        if isinstance(record, ExecutionPlan):
            for task in record.tasks:
                require(index.get(task.id, task) == task, "conflicting task snapshot")
        if isinstance(record, WorkflowOutcome):
            for key in record.findings:
                linked(record, key, Finding)
            for key in record.recommendations:
                linked(record, key, Recommendation)
        if isinstance(record, (Finding, Recommendation, EvidenceRecord)):
            refs = (
                record.parents + record.contradicts
                if isinstance(record, EvidenceRecord)
                else record.evidence
                + (
                    record.counterevidence
                    if isinstance(record, Finding)
                    else record.business
                )
            )
            for ref in refs:
                linked(record, ref.id, EvidenceRecord)
            if isinstance(record, EvidenceRecord):
                parents[record.id] = {p.id for p in record.parents}
                linked(record, record.requirement, EvidenceRequirement)
            if isinstance(record, Recommendation):
                for finding in record.findings:
                    linked(record, finding, Finding)
        if isinstance(record, ApprovalRequest):
            policy = linked(record, record.policy, PolicyDecision)
            if policy:
                record.validate_binding(policy)
        if isinstance(record, (Operation, ExecutionResult, EvidenceRequirement)):
            task = linked(record, record.task, Task)
            if task and isinstance(record, Operation):
                require(task.capability == record.capability, "operation capability")
            if task and isinstance(record, ExecutionResult):
                require(
                    task.attempt == record.attempt and task.lease_epoch == record.fence,
                    "stale attempt",
                )
        if isinstance(record, Task):
            for key in record.requirements + record.approvals:
                child = linked(
                    record,
                    key,
                    EvidenceRequirement
                    if key in record.requirements
                    else ApprovalRequest,
                )
                require(
                    child is None or child.task == record.id, "prerequisite binding"
                )
        if isinstance(record, (ExecutionPlan, WorkflowState, WorkflowOutcome)):
            objective = linked(record, record.objective, Objective)
            if objective and isinstance(record, WorkflowOutcome):
                require(
                    set(record.mandatory) == set(objective.success),
                    "changed objective predicates",
                )
            if isinstance(record, WorkflowOutcome):
                for ref in record.verification:
                    check = linked(record, ref.id, VerificationResult)
                    if check and record.terminal == "completed":
                        require(check.status == "pass", "failed completion check")
            else:
                linked(record, record.budget, ResourceBudget)
    TopologicalSorter(parents).prepare()
