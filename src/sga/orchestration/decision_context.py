"""Bounded owner inputs and observation-level decision records."""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import contracts as c


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Context(Record):
    url: str = Field(max_length=2048)
    observed: c.Instant
    role: Literal["entry", "category", "detail", "utility", "archive"]
    importance: Literal["strategic", "standard", "low"]
    objective: Literal["discovery", "consolidation", "retirement", "unknown"]
    risk: Literal["high", "normal", "unknown"] = "unknown"
    complexity: Literal["low", "high", "unknown"] = "unknown"
    verification: Literal["direct", "dependent", "unknown"] = "unknown"


class Decision(Record):
    finding: str
    subject: str
    evidence: tuple[str, ...]
    observed: datetime
    freshness: Literal["current", "stale", "unknown"]
    conflicts: tuple[str, ...]
    context: Context | None
    context_status: Literal["current", "expired", "absent"]
    kind: Literal[
        "defect review",
        "collect evidence",
        "cleanup",
        "informational",
        "defer",
        "professional review",
    ]
    queue: Literal[1, 2, 3, 4]
    explanation: str
    affected_observations: int
    follow_up: str
    support: Literal["observed", "inferred", "unresolved"]
    verification: Literal["witnesses checked"] = "witnesses checked"
    indexing: Literal["unknown"] = "unknown"
    selected_canonical: Literal["unknown"] = "unknown"
    implementation_verified: Literal[False] = False
    remediation_supported: Literal[False] = False
    approval_required: Literal[True] = True


def validate_context(entries, crawl, at):
    available = {str(p.final_url) for p in crawl.pages}
    c.require(
        len(entries) <= 10 and len({v.url for v in entries}) == len(entries),
        "context budget",
    )
    for item in entries:
        c.require(item.url in available and item.observed <= at, "context scope")


def decisions(rows, entries, now):
    contexts = {item.url: item for item in entries}
    output = []
    for x in rows:
        supplied = contexts.get(x.url)
        context_status = (
            "absent"
            if not supplied
            else "current"
            if now - supplied.observed <= timedelta(days=30)
            else "expired"
        )
        item = supplied if context_status == "current" else None
        conflicts = []
        same = [y for y in rows if y.url == x.url]
        if len({y.declared for y in same}) > 1:
            conflicts.append("declarations differ across captures")
        if (
            x.indexability == "conflicting"
            or x.target == "conflict"
            or x.access == "conflict"
        ):
            conflicts.append("conflicting observations")
        if x.basis == "unresolved" or conflicts:
            kind, queue, why = (
                "collect evidence",
                2,
                "Resolve the evidence gap before prescribing changes.",
            )
        elif x.severity == "info":
            kind, queue, why = "informational", 4, "No intervention supported."
        elif item and (item.importance == "low" or item.objective == "retirement"):
            kind, queue, why = (
                "defer",
                3,
                "Confirm the supplied low importance or retirement plan before spending remediation effort.",
            )
        elif (
            x.severity == "high"
            and x.target.startswith("cross")
            and "non-indexable" in x.target
        ):
            kind, queue, why = (
                "defect review",
                1,
                "An observed exclusion undermines this canonical relationship.",
            )
        elif item and item.risk == "high":
            kind, queue, why = (
                "professional review",
                2,
                "High change risk requires an owner review and rollback plan.",
            )
        elif x.condition in ("duplicate canonical", "canonical review"):
            kind, queue, why = (
                "cleanup",
                3,
                "No exclusion established. Review after material risks.",
            )
        elif x.severity == "high":
            kind, queue, why = (
                "professional review",
                1,
                "Confirm whether the observed exclusion is intentional.",
            )
        else:
            kind, queue, why = (
                "professional review",
                2,
                "Resolve policy intent with the owner.",
            )
        if item:
            why += f" Owner context: {item.importance} {item.role}, objective {item.objective}, risk {item.risk}, complexity {item.complexity}, verification {item.verification}."
        else:
            why += " Business importance is provisional."
        dependencies = [v for v in rows if v.ref in x.evidence]
        dates = [t for v in dependencies for t in (v.observed, *v.policy_dates)]
        freshness = (
            "stale"
            if any(now - t > timedelta(days=7) for t in dates if t)
            else "unknown"
            if any(not v.policy_dates for v in dependencies) or x.target == "unobserved"
            else "current"
        )
        output.append(
            Decision(
                finding=x.ref,
                subject=x.url,
                evidence=x.evidence,
                observed=x.observed,
                freshness=freshness,
                conflicts=tuple(conflicts),
                context=supplied,
                context_status=context_status,
                kind=kind,
                queue=queue,
                explanation=why,
                affected_observations=len(same),
                follow_up=x.check,
                support=x.basis,
            )
        )
    return tuple(
        sorted(
            output,
            key=lambda d: (
                d.queue,
                not (
                    d.context_status == "current"
                    and d.context.importance == "strategic"
                ),
                d.context_status == "current" and d.context.importance == "low",
            ),
        )
    )


def check_decisions(rows, items):
    by_ref = {x.ref: x for x in rows}
    c.require(
        len(items) == len(rows) and {v.finding for v in items} == set(by_ref),
        "decision coverage",
    )
    for item in items:
        x = by_ref[item.finding]
        c.require(
            item.evidence == x.evidence
            and item.subject == x.url
            and item.observed == x.observed
            and item.support == x.basis
            and item.follow_up == x.check
            and item.indexing == item.selected_canonical == "unknown"
            and not item.implementation_verified
            and not item.remediation_supported
            and item.approval_required,
            "unsupported promotion",
        )
        if x.basis == "unresolved" or item.conflicts:
            c.require(
                item.kind == "collect evidence" and item.queue != 1, "unsafe remedy"
            )
        if item.queue == 1:
            c.require(
                x.severity == "high" and x.basis == "observed", "unsupported urgency"
            )
        if item.context:
            c.require(item.context.url == x.url, "foreign priority")
        if item.kind == "defect review":
            c.require(
                x.target.startswith("cross")
                and "non-indexable" in x.target
                and x.basis == "observed",
                "unconfirmed defect",
            )


def summary(items):
    return "\n".join(
        f"- Queue {d.queue} • {d.finding} • {d.kind}. {d.explanation} Capture freshness {d.freshness}. {' '.join(d.conflicts)}".rstrip()
        for d in items
    )
