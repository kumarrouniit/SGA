"""Offline source resolution and transaction-bound derivation validation."""

from datetime import timedelta
from types import MappingProxyType
from typing import Literal
from uuid import uuid5

from . import contracts as c
from .adapters import decode, digest, encoded, validate_output
from .control_models import Request
from .persistence import CURRENT, check

Origin = Literal["fixture", "historical_fixture"]
# Only reviewed producer / consumer pairs. A report cannot act as an input grant.
EDGES = frozenset(
    tuple("seo." + k for k in row.split(":"))
    for row in (
        "technical:recommend",
        "intent:purpose",
        "intent:alignment",
        "purpose:alignment",
        "alignment:recommend",
        "links:recommend",
        "competitors:serp",
        "performance:recommend",
        "structured:report",
        "claims:report",
        "recommend:report",
        "onpage:recommend",
        "keywords:recommend",
        "backlinks:report",
        "serp:recommend",
    )
)


class Source(c.Value):
    workflow: c.ID
    scope: c.Scope
    id: c.ID
    observed: c.Instant
    origin: Origin
    digest: c.Hash
    complete: bool
    version: c.Version = "1.0.0"


def source_hash(data, origin, observed, complete):
    return digest(
        [
            origin,
            observed.isoformat(),
            complete,
            data.model_dump(mode="json", exclude_computed_fields=True),
        ]
    )


class Vault:
    """Trusted fixture provisioning only. No lookup by URL or filename."""

    def __init__(self, ctx, payload, *, historical=False, complete=True):
        data = decode(payload)
        raw = data.model_dump_json(exclude_computed_fields=True).encode()
        origin = "historical_fixture" if historical else "fixture"
        h = source_hash(data, origin, ctx.clock, complete)
        self.source = Source(
            workflow=ctx.workflow_id,
            scope=ctx.scope,
            id=ctx.identity("dataset:" + h),
            observed=ctx.clock,
            origin="historical_fixture" if historical else "fixture",
            digest=h,
            complete=complete,
        )
        self._payloads = MappingProxyType({self.source.id: raw})

    def recover(self, source, ctx, now, *, superseded=False, window=None):
        """Diagnostic only. Never revive, register or return a historical payload."""

        def result(reason, partial=False):
            return Recovery(status="partial" if partial else "blocked", reason=reason)

        if (
            source.scope != ctx.scope
            or source.workflow != ctx.workflow_id
            or source != self.source
            or source.id != ctx.identity("dataset:" + source.digest)
        ):
            return result("invalid_scope")
        raw = self._payloads.get(source.id)
        if raw is None:
            return result("missing_payload")
        try:
            data = decode(raw)
            if (
                source_hash(data, source.origin, source.observed, source.complete)
                != source.digest
            ):
                return result("digest_mismatch")
        except (ValueError, TypeError, KeyError):
            return result("digest_mismatch")
        if superseded:
            return result("superseded")
        if now < source.observed:
            return result("future")
        if window:
            stamps = [p.fetched_at for p in data.crawl.pages] if data.crawl else []
            if (
                stamps
                and window.end <= now
                and all(
                    window.start <= t < window.end and t <= source.observed
                    for t in stamps
                )
            ):
                return result("historical_pages", True)
            return result("period_mismatch")
        if source.origin != "fixture" or now >= source.observed + timedelta(days=1):
            return result("expired")
        return result("payload_available", True)

    def resolve(self, source, ctx, now):
        check(
            source == self.source
            and source.workflow == ctx.workflow_id
            and ctx.scope == source.scope,
            "scope",
        )
        check(source.observed <= now < source.observed + timedelta(days=1), "expired")
        raw = self._payloads.get(source.id)
        check(raw, "missing")
        data = decode(raw)
        check(
            source_hash(data, source.origin, source.observed, source.complete)
            == source.digest,
            "digest",
        )
        return data


class Recovery(c.Value):
    status: Literal["partial", "blocked"]
    reason: c.Code
    authorized: Literal[False] = False


class Artifact(c.Value):
    schema_version: c.Version = "1.0.0"
    method: Literal["deterministic_offline_v1"] = "deterministic_offline_v1"
    provenance: Origin
    source: Source
    workflow: c.ID
    scope: c.Scope
    plan: c.ID
    revision: c.Revision
    task: c.ID
    operation: c.ID
    fence: c.Positive
    binding: c.Hash
    capability: c.Key
    output_schema: c.Schema
    inputs: tuple[c.Ref, ...]
    parents: tuple[c.Hash, ...]
    output_digest: c.Hash
    input_bytes: c.Positive
    output: str
    complete: bool
    gaps: tuple[c.Text, ...]
    verification_required: Literal[True] = True
    verified_business_outcome: Literal[False] = False

    @property
    def status(self):
        return "analytical"

    @property
    def checksum(self):
        return digest(self.model_dump(mode="json"))


def validate_link(
    artifact,
    expected,
    consumer,
    plan_id,
    source,
    parents,
    now,
    checksum,
    *,
    active,
    registered,
    registry,
):
    import json

    x = Artifact.model_validate(artifact)
    spec = registry.lookup(expected.capability, expected.version)
    check(
        active
        and registered
        and x.checksum == checksum
        and x.complete
        and x.source.complete,
        "evidence",
    )
    check(
        x.source == source
        and x.provenance == source.origin
        and x.inputs == expected.evidence,
        "binding",
    )
    check(x.source.observed <= now < x.source.observed + timedelta(days=1), "expired")
    check(
        x.capability == spec.key
        and x.output_schema == spec.output_schema
        and spec.availability == "available",
        "schema",
    )
    check(
        x.task == expected.task
        and x.operation == expected.nonce
        and x.binding == expected.digest,
        "binding",
    )
    check(
        x.plan == plan_id
        and x.workflow == expected.workflow == source.workflow
        and x.scope == expected.scope == source.scope
        and x.revision == expected.revision
        and x.parents == tuple(parents),
        "scope",
    )
    if consumer:
        check(
            (expected.capability, consumer.capability) in EDGES
            and consumer.scope == x.scope
            and consumer.workflow == x.workflow
            and consumer.revision == x.revision
            and consumer.plan_digest == expected.plan_digest
            and consumer.registry == expected.registry
            and consumer.policy == expected.policy,
            "dependency",
        )
    payload = json.loads(x.output)
    check(digest(payload) == x.output_digest and encoded(payload) == x.output, "digest")
    return validate_output(expected.capability[4:], payload)


def registered_parents(tx, *, include_self=False):
    """Called under the tenant and workflow lock. Follow only persisted edges."""
    r = tx.r
    check(
        tx.flow and not tx.flow["cancelled"] and tx.flow["rev"] == r.revision, "stale"
    )
    stored = tx.sql(
        "select plan,digest,policy,registry from sg_plan where " + CURRENT
    ).one()
    check(
        (stored["digest"], stored["policy"], stored["registry"])
        == (r.plan_digest, r.policy, r.registry),
        "stale",
    )
    dag = {}
    for row in tx.sql(
        "select parent,task from sg_edge where " + CURRENT + " order by parent"
    ):
        dag.setdefault(row["task"], []).append(row["parent"])
    cache = {}

    def load(task, consumer, stack):
        check(task not in stack and len(stack) < 6, "dependency")
        if r.revision > 1:
            from .retention import retained

            carry = retained(tx, task, consumer=consumer)
            if carry:
                return carry
        if task not in cache:
            row = tx.sql(
                """select o.binding,o.review,o.phase,o.fence,o.digest as request_digest,
              a.digest,a.artifact,t.status,l.state,l.result
              from sg_op o join sg_analysis a using(tenant,property,workflow,nonce,fence)
              join sg_attempt l using(tenant,property,workflow,nonce,fence)
              join sg_task t using(tenant,property,workflow,rev,task)
              where o.tenant=:t and o.property=:p and o.workflow=:w and o.rev=:v and o.task=:target""",
                target=task,
            ).one_or_none()
            check(row, "prerequisite")
            req = Request.model_validate_json(encoded(row["binding"]))
            obj = Artifact.model_validate_json(encoded(row["artifact"]))
            check(
                req.task == task
                and req.digest == row["request_digest"]
                and obj.fence == row["fence"],
                "binding",
            )
            att = tx.a._bindings.get(req.nonce)
            check(att and att.request == req and tx.now < att.expires, "stale")
            parents = [
                load(k, req, stack + (task,))[0].checksum for k in dag.get(task, [])
            ]
            valid = (
                row["review"] == "consumed"
                and row["phase"] == "consumed"
                and row["status"] == "completed"
            )
            check(
                row["state"] == "closed"
                and row["result"] == uuid5(req.nonce, row["digest"]),
                "result",
            )
            cache[task] = (obj, req, parents, row["digest"], valid)
        obj, req, parents, h, active = cache[task]
        check(
            all(ref.digest == obj.source.digest for ref in r.evidence) and r.evidence,
            "source",
        )
        payload = validate_link(
            obj,
            req,
            consumer,
            stored["plan"],
            obj.source,
            parents,
            tx.now,
            h,
            active=active,
            registered=True,
            registry=tx.a._registry,
        )
        return obj, payload

    return {
        k: load(k, None if include_self else r, ())
        for k in ([r.task] if include_self else dag.get(r.task, []))
    }


def register(tx, obj):
    check(
        tx.r.digest == obj.binding
        and tx.r.nonce == obj.operation
        and tx.r.task == obj.task
    )
    tx.sql(
        "insert into sg_analysis values(:t,:p,:w,:n,:epoch,:digest,:artifact)",
        epoch=obj.fence,
        digest=obj.checksum,
        artifact=obj.model_dump_json(),
    )
    tx.event("analysis_registered")
