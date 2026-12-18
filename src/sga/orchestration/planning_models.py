"""Immutable proposals only. Callers supply the clock, identity and inventory."""

from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from . import contracts as c

RULES = "1.0.0"
Family = Literal[
    "audit",
    "technical",
    "onpage",
    "traffic",
    "ranking",
    "research",
    "intent",
    "mapping",
    "content",
    "competitor",
    "serp",
    "internal",
    "backlink",
    "performance",
    "structured",
    "recommend",
    "claims",
    "report",
    "verify",
    "conversion",
    "ctr",
    "cannibalization",
]
Disposition = Literal[
    "specified", "clarification", "partial", "unsupported", "conflicting", "invalid"
]
Status = Literal[
    "valid",
    "partial",
    "clarification_blocked",
    "evidence_blocked",
    "resource_blocked",
    "unsupported",
]
Gap = Literal[
    "missing", "stale", "contradictory", "incompatible", "unverified", "supplied"
]


def digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


class InventoryItem(c.Value):
    label: c.Code
    record: c.EvidenceRecord
    # A trusted index must independently attest resolution of this exact payload.
    resolved_digest: c.Hash | None = None
    subject_key: c.Hash | None = None


class Context(c.Value):
    workflow_id: c.ID
    scope: c.Scope | None
    clock: datetime
    inventory: Annotated[tuple[InventoryItem, ...], Field(max_length=128)] = ()
    budget: c.ResourceBudget | None = None
    max_depth: Annotated[int, Field(ge=0, le=6)] = 6
    comparison: c.Interval | None = None
    keyword: c.Text | None = None
    page: c.Text | None = None
    business: c.Text | None = None

    @model_validator(mode="after")
    def check(self):
        c.utc(self.clock)
        c.require(
            len({x.record.id for x in self.inventory}) == len(self.inventory),
            "duplicate inventory record",
        )
        if self.budget:
            c.require(
                self.budget.scope == self.scope
                and self.workflow_id == self.budget.workflow_id,
                "budget scope",
            )
        return self

    def identity(self, label: str) -> UUID:
        c.require(self.scope is not None, "no property")
        return uuid5(self.workflow_id, self.scope.model_dump_json() + "|" + label)

    def base(self, label: str):
        return {
            "id": self.identity(label),
            "scope": self.scope,
            "workflow_id": self.workflow_id,
            "schema_version": RULES,
            "created_at": self.clock,
        }


class Fact(c.Value):
    field: c.Code
    value: c.Text
    source: Literal["trusted", "statement", "constraint", "inferred"]
    excerpt: c.Text


class Question(c.Value):
    field: c.Code
    prompt: c.Text
    blocking: bool


class Interpretation(c.Value):
    normalized: c.Text | None = None
    rules: c.Version = RULES
    disposition: Disposition
    families: tuple[Family, ...] = ()
    facts: tuple[Fact, ...] = ()
    questions: tuple[Question, ...] = ()
    unsupported: tuple[c.Text, ...] = ()
    objective: c.Objective | None = None
    period: c.Interval | None = None
    comparison: c.Interval | None = None
    limits: c.Usage | None = None
    subject_key: c.Hash | None = None


class Need(c.Value):
    label: c.Code
    status: Gap
    optional: bool
    matches: tuple[c.ID, ...]
    producers: tuple[c.Key, ...]


class Conditional(c.Value):
    key: c.Key
    prerequisites: c.Codes
    effects: c.Effects
    reason: c.Text
    quote_known: Literal[False] = False


class Selection(c.Value):
    key: c.Key
    output: c.Schema
    resources: c.Usage
    reason: c.Text
    pending: tuple[c.Code, ...]


class Proposal(c.Value):
    interpretation: Interpretation
    status: Status
    registry_digest: c.Hash
    plan: c.ExecutionPlan | None = None
    requirements: tuple[c.EvidenceRequirement, ...] = ()
    needs: tuple[Need, ...] = ()
    selected: tuple[Selection, ...] = ()
    conditional: tuple[Conditional, ...] = ()
    omissions: tuple[c.Text, ...] = ()
    limitations: tuple[c.Text, ...] = ()
    resource_blocks: tuple[c.Code, ...] = ()
    estimate: c.Usage = c.Usage()
    authorized: Literal[False] = False

    @model_validator(mode="after")
    def consistency(self):
        c.require(
            self.status != "valid"
            or (
                self.plan
                and not self.resource_blocks
                and not self.interpretation.unsupported
                and all(n.optional or n.status == "supplied" for n in self.needs)
            ),
            "invalid complete proposal",
        )
        if self.plan:
            c.require(
                self.interpretation.objective
                and self.interpretation.objective.id == self.plan.objective,
                "objective mismatch",
            )
            c.require(
                self.registry_digest == self.plan.registry_digest
                and tuple(t.capability for t in self.plan.tasks)
                == tuple(s.key for s in self.selected),
                "selection mismatch",
            )
        return self
