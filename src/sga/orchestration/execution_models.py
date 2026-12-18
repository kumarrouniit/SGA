"""Bounded projections. None of these values carry authority."""

from hashlib import sha256
from typing import Literal
from uuid import uuid5

from pydantic import Field

from . import contracts as c
from .control_models import Request

Outcome = Literal[
    "clarification_required",
    "approval_required",
    "evidence_required",
    "resource_blocked",
    "authorization_denied",
    "recovery_blocked",
    "reconciliation_required",
    "replanning_required",
    "cancelled",
    "failed",
    "partially_executed",
    "ready_for_verification",
]
Fault = Literal[
    "ok", "timeout", "partial", "malformed", "invalidscope", "permanent", "transient"
]


class Limits(c.Value):
    transitions: int = Field(default=128, ge=1, le=128)
    tasks: int = Field(default=24, ge=1, le=24)
    depth: int = Field(default=6, ge=1, le=6)
    recoveries: int = Field(default=32, ge=1, le=32)
    claims: int = Field(default=2, ge=1, le=2)
    task_ms: int = Field(default=180000, ge=1, le=180000)
    workflow_ms: int = Field(default=900000, ge=1, le=900000)


class Batch(c.Value):
    items: tuple[Request, ...] = Field(min_length=1, max_length=24)
    edges: tuple[tuple[c.ID, c.ID], ...] = ()
    plan_id: c.ID


class Pointer(c.Value):
    schema_version: Literal[1] = 1
    node: Literal["recover"] = "recover"
    thread: c.ID
    revision: c.Revision
    version: c.Positive
    digest: c.Hash


def pointer(snapshot):
    import json

    thread = uuid5(
        c.UUID(snapshot["workflow"]), snapshot["tenant"] + "/" + snapshot["property"]
    )
    digest = sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return Pointer(
        thread=thread,
        revision=snapshot["revision"],
        version=snapshot["version"],
        digest=digest,
    )


class Result(c.Value):
    provenance: Literal["synthetic"] = "synthetic"
    operation: c.ID
    digest: c.Hash
    task: c.ID
    workflow: c.ID
    scope: c.Scope
    revision: c.Revision
    capability: c.Code
    version: c.Version
    attempt: c.Positive
    worker: c.ID
    fence: c.Positive
    status: Literal["ok", "timeout", "partial", "permanent", "transient"]
    known: c.Usage
    held: c.Usage
    evidence: tuple[c.ID, ...]
    complete: bool
    retry: Literal[False] = False
    requires_verification: Literal[True] = True


def observation(r, worker, fence, status):
    """Pure fixture data. No client, callbacks, tools, or result acceptance."""
    known = c.Usage()
    held = c.Usage()
    if status == "timeout":
        held = r.ceiling
    elif status == "partial":
        half = r.ceiling.cost_micros // 2
        known = c.Usage(cost_micros=half, tasks=1)
        held = c.Usage(
            **{
                k: getattr(r.ceiling, k) - getattr(known, k)
                for k in c.Usage.model_fields
                if k != "currency"
            }
        )
    else:
        known = c.Usage(**(r.ceiling.model_dump() | {"concurrent": 0}))
    return Result(
        operation=r.nonce,
        digest=r.digest,
        task=r.task,
        workflow=r.workflow,
        scope=r.scope,
        revision=r.revision,
        capability=r.capability,
        version=r.version,
        attempt=fence,
        worker=worker,
        fence=fence,
        status=status,
        known=known,
        held=held,
        evidence=tuple(e.id for e in r.evidence),
        complete=status == "ok",
    )


def validate_result(value, r, worker, fence):
    x = Result.model_validate(value)
    c.require(x == observation(r, worker, fence, x.status), "invalid synthetic binding")
    return x


def merge(results, x):
    old = next((v for v in results if v.operation == x.operation), None)
    c.require(old is None or old == x, "conflicting result")
    return results if old else (*results, x)


class Projection(c.Value):
    schema_version: Literal[1] = 1
    node: c.Code
    workflow: c.ID
    scope: c.Scope
    actor: c.ID
    original: c.ID
    normalized: c.ID
    plan: c.ID
    revision: c.Revision
    policy: c.Hash
    registry: c.Hash
    version: c.Positive
    limits: Limits
    budget: c.Usage
    pending: tuple[c.ID, ...]
    eligible: tuple[c.ID, ...]
    completed: tuple[c.ID, ...]
    failed: tuple[c.ID, ...]
    blocked: tuple[c.ID, ...]
    skipped: tuple[c.ID, ...]
    approval: tuple[c.ID, ...]
    evidence: tuple[c.ID, ...]
    operations: tuple[c.ID, ...]
    cancelled: bool
    recovery: c.Code


class Report(c.Value):
    trace: tuple[tuple[int, c.Code], ...] = ()
    disposition: Outcome
    reason: c.Code
    state: Projection | None = None
    checkpoint: Pointer | None = None
    results: tuple[Result, ...] = ()
    missing: tuple[c.Code, ...] = ()
    verified: Literal[False] = False
    simulation: Literal[True] = True


def schedule(parents, states):
    """Stable topological order. P=partial, B=blocked, F=failed, D=done."""
    ready = []
    blocked = []
    for i, needs in enumerate(parents):
        c.require(all(0 <= p < i for p in needs), "invalid dependency")
        if states[i] != "-":
            continue
        if any(states[p] in "FBP" or p in blocked for p in needs):
            blocked.append(i)
        elif all(states[p] == "D" for p in needs):
            ready.append(i)
    return ready, blocked
