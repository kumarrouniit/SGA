"""Offline only. Trusted boot code supplies an opaque identity and sealed fixture sessions."""

import json
import os
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, get_args
from uuid import UUID, uuid5

from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from sga.keyword_audit.validation import INJECTION

from . import contracts as c
from . import interface as api
from .action_review import review
from .adapters import BINDINGS, digest, encoded
from .deliverables import syntax
from .evidence import Vault
from .evidence_plan import minimum_plan
from .execution import validate_batch
from .execution_models import Limits
from .offline import compile_offline, inventory, revision_plan
from .persistence import CURRENT, SCOPE, Ledger, Rejected, _Transaction, balance, check
from .planner import plan
from .planning_rules import RULEBOOK
from .registry import CapabilityRegistry
from .verification import PREDICATES, Assessment, observations
from .verification_ledger import (
    Session,
    _decision,
    cancel_review,
    coordinate_verified,
    revise,
)


def gate(engine):
    root = Path.cwd().parent
    sock = str(root / "socket")
    url = engine.url
    check(
        root.parent == Path("/private/tmp")
        and root.name.startswith("SGA005G-H-")
        and root.stat().st_uid == os.getuid()
        and not root.stat().st_mode & 0o077
        and (root / "socket").resolve() == root / "socket"
        and not Path(".env").exists()
        and not any(
            name.startswith("SGA_")
            and name
            not in {
                "SGA_G_PRIVATE",
                "SGA_TEST_DATABASE_DISPOSABLE",
                "SGA_TEST_DATABASE_URL",
                "SGA_COORDINATION_LOCK_FILE",
            }
            for name in os.environ
        )
        and os.getenv("SGA_G_PRIVATE") == "1"
        and os.getenv("SGA_TEST_DATABASE_DISPOSABLE") == "1"
        and os.getenv("PGHOST") == sock
        and os.getenv("PGDATABASE") == "sga_test_g"
        and not any(
            k in os.environ
            for k in (
                "DATABASE_URL",
                "SGA_DATABASE_URL",
                "ANTHROPIC_API_KEY",
                "GOOGLE_APPLICATION_CREDENTIALS",
                "DATAFORSEO_LOGIN",
                "DATAFORSEO_PASSWORD",
                "SGA_ENV",
                "ENVIRONMENT",
                "SGA_ENVIRONMENT",
                "PGSERVICE",
                "PGPASSWORD",
            )
        )
        and os.getenv("SGA_TEST_DATABASE_URL")
        == f"postgresql+psycopg://synthetic@/sga_test_g?host={sock}&port=59591"
        and url.database == "sga_test_g"
        and url.username == "synthetic"
        and not url.host
        and not url.password
        and url.query == {"host": sock, "port": "59591"}
        and url.drivername == "postgresql+psycopg",
        "unauthorized",
    )
    return root


def binding(s):
    r = s.batch.items[0]
    return api.Current(
        version="1.0",
        tenant=r.scope.tenant,
        property=r.scope.property,
        workflow=r.workflow,
        revision=r.revision,
        plan=s.batch.plan_id,
        policy=r.policy,
        evidence=s.vault.source.digest,
    )


def proposal(s, now):
    r = s.batch.items[0]
    check(
        type(s.vault) is Vault
        and s.vault.source.origin == "fixture"
        and s.vault.source.complete,
        "invalid_evidence",
    )
    try:
        data = s.vault.resolve(s.vault.source, s.ctx, now)
        check(
            not INJECTION.search(data.model_dump_json(exclude_computed_fields=True)),
            "invalid_evidence",
        )
        from .investigation import OBJECTIVE, validate

        if s.text.casefold().strip() == OBJECTIVE:
            check(
                tuple(i.capability for i in s.batch.items) == ("seo.technical",),
                "incompatible_capability",
            )
            validate(data.crawl, s.ctx.scope, s.vault.source.observed)
        check(inventory(s.text, s.ctx, s.vault) == s.ctx, "binding")
        for item in s.batch.items:
            check(
                item.capability[4:] in BINDINGS
                and item.effects == ("local_read",)
                and not item.provider
                and not item.ceiling.cost_micros,
                "incompatible_capability",
            )
            data.validate_for(item.capability[4:], s.ctx.scope, now)
    except (ValueError, KeyError, TypeError) as exc:
        raise Rejected("invalid_evidence") from exc
    registry = CapabilityRegistry.standard()
    p = revision_plan(compile_offline(s.text, s.ctx, registry, r.revision), r.revision)
    validate_batch(s.batch, p, s.ctx, Limits(), registry)
    check(
        p.plan.id == s.batch.plan_id
        and p.registry_digest == r.registry
        and not p.authorized,
        "incompatible_capability",
    )
    return p


def initialize(s, q, now):
    check(q.revision == 1 and q.objective == s.text, "idempotency_conflict")
    p = proposal(s, now)
    r = s.batch.items[0]
    marker = "api_init_" + digest(
        [str(q.idempotency_key), r.plan_digest, q.evidence, str(r.session)]
    )
    with s.ledger.engine.begin() as cx:
        tx = _Transaction(cx, s.ledger._policy, s.actor, r, s.ledger.limits)
        tx.configure()
        tx.lock()
        if s.custody is not None:
            from .boundary import persist

            persist(cx, s, bool(tx.flow))
        if tx.flow:
            check(
                tx.sql(
                    "select 1 from sg_event where " + SCOPE + " and kind=:tag",
                    tag=marker,
                ).first(),
                "idempotency_conflict",
            )
            return "replayed"
        tx.execute(
            "create",
            original=s.ctx.identity("objective:" + sha256(s.text.encode()).hexdigest()),
            normalized=p.plan.objective,
        )
        for target in ("interpreting", "planning"):
            tx.lock()
            tx.execute("move", target=target, version=tx.flow["version"])
        tx.lock()
        tx.execute(
            "plan",
            plan_id=s.batch.plan_id,
            items=s.batch.items,
            edges=s.batch.edges,
            version=tx.flow["version"],
        )
        tx.lock()
        tx.event(marker, False)
        tx.execute("checkpoint")
    return "initialized"


def snapshot(s, now):
    r = s.batch.items[0]
    with s.ledger.engine.connect().execution_options(
        isolation_level="REPEATABLE READ"
    ) as cx:
        cx.exec_driver_sql("SET TRANSACTION READ ONLY")
        tx = _Transaction(cx, s.ledger._policy, s.actor, r, s.ledger.limits)
        flow = tx.sql("select * from sg_flow where " + SCOPE).one_or_none()
        check(
            flow and flow["actor"] == r.actor and flow["rev"] == r.revision,
            "stale_revision",
        )
        p = tx.sql("select * from sg_plan where " + CURRENT).one()
        check(
            p["digest"] == r.plan_digest
            and p["plan"] == s.batch.plan_id
            and p["policy"] == r.policy
            and p["registry"] == r.registry,
            "stale_revision",
        )
        tasks = tx.sql(
            "select * from sg_task where " + CURRENT + " order by task"
        ).all()
        ops = tx.sql("select * from sg_op where " + SCOPE + " order by rev,nonce").all()
        events = tx.sql(
            "select count(*) as n,max(seq) as seq,count(*) filter(where kind like 'node_%') as steps from sg_event where "
            + SCOPE
        ).one()
        point = tx.sql(
            "select max(version) as v from sg_checkpoint where " + CURRENT
        ).one()["v"]
        receipts = tx.sql(
            "select count(*) as n from sg_receipt where " + SCOPE + " and final"
        ).one()["n"]
        saved = tx.sql("select * from sg_verification where " + CURRENT).one_or_none()
        body = saved["decision"] if saved else {}
        if saved:
            from .verification_ledger import compatibility, contract

            check(
                compatibility(body.get("contract"), contract(s)) == "reusable",
                "recovery_blocked",
            )
        check(
            not saved
            or (
                saved["digest"] == digest(body)
                and saved["plan_digest"] == r.plan_digest
                and body["source"] == s.vault.source.digest
            ),
            "recovery_blocked",
        )
        result = (
            Assessment.model_validate_json(encoded(body["assessment"]))
            if saved
            else None
        )
        source = s.vault.source
        reason = s.vault.recover(source, s.ctx, now).reason
        if reason != "payload_available":
            result = None
        return api.State(
            lifecycle=flow["status"],
            recovery="reconcile" if flow["recovery"] == "reconcile" else reason,
            sequence=events["seq"],
            checkpoint=point,
            transitions=events["steps"],
            events=events["n"],
            receipts=receipts,
            tasks=tuple(
                api.Task(
                    task=t["task"],
                    capability=c.Key(id=t["capability"], version=t["edition"]),
                    state=t["status"],
                    reused=t["evidence"].get("prior_state") == "reused",
                )
                for t in tasks
            ),
            approvals=tuple(
                api.Operation(
                    approval=o["approval"],
                    operation=o["digest"],
                    capability=c.Key(
                        id=o["binding"]["capability"], version=o["binding"]["version"]
                    ),
                    review="expired"
                    if o["review"] in ("requested", "granted") and now >= o["expires"]
                    else o["review"],
                    phase=o["phase"],
                    expires=o["expires"],
                )
                for o in ops
                if o["rev"] == r.revision
            ),
            accounting=balance(flow["ceiling"], [o for o in ops if o["reservation"]]),
            provenance=source.origin,
            observed=source.observed,
            assessment=result,
            artifacts=tuple(a[2] for a in body.get("artifacts", [])),
            coverage={
                d["family"] + "." + d["claim"]: d["status"]
                for d in body.get("dimensions", [])
            },
            report_checks=body.get("report_checks", {}),
            execution_completed=all(t["status"] == "completed" for t in tasks),
            objective_satisfied=bool(
                result and result.status == "satisfied" and not flow["cancelled"]
            ),
        )


def delivery(s, state):
    # Recompute from registered, dependency-checked outputs under the workflow lock.
    records = {}
    with s.ledger.engine.connect() as cx:
        tx, result, body = _decision(s, cx, records=records)
        saved = tx.sql("select * from sg_verification where " + CURRENT).one()
        check(
            result == state.assessment
            and saved["decision"] == body
            and saved["digest"] == digest(body)
            and saved["plan_digest"] == tx.r.plan_digest
            and saved["objective"] == tx.flow["normalized"],
            "recovery_blocked",
        )
        data = s.vault.resolve(s.vault.source, s.ctx, tx.now)
        values = {k: v for k, (_, v) in records.items()}
        findings = []
        for key, rule in (
            ("technical", "TITLE_MISSING_OR_EMPTY"),
            ("onpage", "ONPAGE_TITLE_MISSING"),
            ("structured", "JSONLD_PARSE_ERROR"),
        ):
            if key not in result.established or key not in values or result.conflicts:
                continue
            value = values[key]
            if (
                syntax(data.crawl.pages, value)
                if key == "structured"
                else observations(data, key, value)
            ):
                findings.extend(
                    api.Finding(
                        rule=rule,
                        target_digest=digest(row["affected_url"]),
                        artifact=records[key][0].checksum,
                    )
                    for row in value["findings"]
                    if row["rule_id"] == rule
                )
        rec = values.get("recommend", {})
        actions = tuple(
            review(row, data, values, tx.now, group=group)
            for group, rows in (
                (False, rec.get("register", {}).get("actions", [])),
                (True, rec.get("groups", [])),
            )
            for row in rows
        )
        qualified = []
        for key, (obj, _) in records.items():
            op = next(r for r in s.batch.items if r.capability == "seo." + key)
            dimensions = [
                d
                for d in body["dimensions"]
                if d["family"] in RULEBOOK and key in RULEBOOK[d["family"]].tools
            ]
            for dim in dimensions or [None]:
                supported = bool(
                    dim
                    and dim["satisfied"]
                    and key in result.established
                    and not result.conflicts
                )
                qualified.append(
                    api.Qualified(
                        identity=digest([obj.checksum, dim]),
                        capability=api.c.Key(id=op.capability, version=op.version),
                        artifact=obj.checksum,
                        source=obj.source.digest,
                        subjects=tuple(digest(t) for t in dim["subjects"])
                        if dim
                        else (),
                        observed=tuple(
                            datetime.fromisoformat(t) for t in dim["observed"]
                        )
                        if dim
                        else (),
                        claim=dim["claim"] if dim else "artifact_only",
                        supported=supported,
                        conflicts=tuple(
                            sorted(
                                set(result.conflicts)
                                | set(dim["conflicts"] if dim else [])
                            )
                        ),
                        limitations=(
                            "Synthetic observations only",
                            *(dim["limitations"] if dim else ["No qualified claim"]),
                        ),
                        complete=obj.source.complete,
                    )
                )
        links = tuple(
            api.AdviceLink(
                review=a,
                related=tuple(
                    f.identity
                    for f in qualified
                    if f.supported
                    and f.capability.id == "seo.recommend"
                    and a.traceable
                ),
                source=s.vault.source.digest,
                prerequisite=a.reason,
            )
            for a in actions
        )
        return {
            "investigation": api.InvestigationReport.model_validate_json(
                encoded(body["investigation"])
            )
            if "investigation" in body
            else None,
            "findings": tuple(findings),
            "recommendations": actions,
            "qualified": tuple(qualified),
            "advice_links": links,
        }


def unique_fields(pairs):
    check(len(dict(pairs)) == len(pairs), "invalid_request")
    return dict(pairs)


def replacement(s, nxt):
    view = revise(s, nxt, preview=True)
    kept = {UUID(t) for t in view["retained"]}
    prev = {i.task: i.ceiling for i in s.batch.items}
    future = {i.task: i.ceiling for i in nxt.batch.items}
    return api.Revision(
        revision=nxt.batch.items[0].revision,
        plan=nxt.batch.plan_id,
        evidence=nxt.vault.source.digest,
        digest=nxt.batch.items[0].plan_digest,
        trigger=tuple(view["unmet"]),
        retained=tuple(sorted(kept)),
        invalidated=tuple(sorted(prev.keys() - kept)),
        added=tuple(sorted(future.keys() - prev.keys())),
        previous_edges=s.batch.edges,
        edges=nxt.batch.edges,
        previous_costs=prev,
        costs=future,
    )


ERRORS = {
    "scope": "forbidden_scope",
    "authority": "unauthorized",
    "identity": "unauthorized",
    "expired": "approval_invalid",
    "replay": "approval_invalid",
    "stale": "stale_revision",
    "capacity": "resource_exhausted",
    "unresolved": "reconciliation_required",
    "binding": "invalid_evidence",
    "unsupported": "unsupported_objective",
    "dependency": "missing_evidence",
    "prerequisite": "missing_evidence",
    "digest": "invalid_evidence",
    "missing": "missing_evidence",
}


def failure(reason):
    return api.Reply(
        disposition="blocked",
        error=reason,
        next_action="Inspect requirements or refresh trusted state",
    )


class OfflineService:
    """Construct in trusted composition only. Sessions are inputs, never a state cache."""

    def __init__(self, *sessions):
        check(
            sessions
            and all(type(s) is Session and type(s.ledger) is Ledger for s in sessions),
            "unauthorized",
        )
        self.engine = sessions[0].ledger.engine
        gate(self.engine)
        self.sessions = tuple(sessions)
        check(
            all(
                s.ledger.engine is self.engine
                and s.batch.items[0].revision == i
                and s.ctx.workflow_id == sessions[0].ctx.workflow_id
                and s.ctx.scope == sessions[0].ctx.scope
                and s.actor is sessions[0].actor
                and s.text == sessions[0].text
                for i, s in enumerate(sessions, 1)
            ),
            "scope",
        )

    def request(self, principal, raw):
        try:
            check(type(raw) is bytes and 0 < len(raw) <= 16384, "invalid_request")
            json.loads(raw, object_pairs_hook=unique_fields)
            msg = REQUEST.validate_json(raw)
        except ValidationError as exc:
            if any(
                err["loc"][-2:] == ("capability", "version")
                for err in exc.errors(include_input=False)
            ):
                return failure("incompatible_capability")
            return failure("invalid_request")
        except (ValueError, TypeError, RecursionError):
            return failure("invalid_request")
        try:
            return self._handle(principal, msg)
        except Rejected as exc:
            code = ERRORS.get(str(exc), str(exc))
            return failure(code if code in get_args(api.Error) else "recovery_blocked")
        except SQLAlchemyError:
            return failure("recovery_blocked")
        except Exception:  # noqa: BLE001 - redact unexpected faults at the transport boundary
            return failure("internal_fault")

    def _handle(self, principal, q):
        root = gate(self.engine)
        index = getattr(q, "revision", 1) - 1
        check(index < len(self.sessions), "stale_revision")
        s = self.sessions[index]
        r = s.batch.items[0]
        auth = s.ledger._policy
        now = auth._clock()
        check(
            type(principal) is object and not auth._identity(principal, now),
            "unauthorized",
        )
        person = auth._people[principal]
        check(
            (q.tenant, q.property, q.workflow)
            == (r.scope.tenant, r.scope.property, r.workflow)
            and person.scope == r.scope,
            "scope",
        )
        if isinstance(q, api.Review):
            check(person.role == "reviewer" and person.actor != r.actor, "unauthorized")
        else:
            check(
                principal is s.actor
                and person.actor == r.actor
                and person.session == r.session,
                "unauthorized",
            )
        info = {
            "actor": person.actor,
            "session": person.session,
            "limits": s.ctx.budget.limit,
        }
        if isinstance(q, api.Preview):
            check(
                not INJECTION.search(q.objective)
                and not any(
                    fragment in q.objective.lower()
                    for fragment in (
                        "file://",
                        "../",
                        "postgresql://",
                        "/users/",
                        "/private/",
                    )
                ),
                "invalid_request",
            )
            ctx = s.ctx.model_copy(update={"inventory": ()})
            check(not q.supplied or q.objective == s.text, "invalid_evidence")
            p = proposal(s, now) if q.supplied else plan(q.objective, ctx)
            i = p.interpretation
            reason = (
                "unsupported_objective"
                if "conversion" in i.families or i.disposition == "unsupported"
                else "clarification_required"
                if any(t.blocking for t in i.questions) or not i.families
                else "missing_evidence"
                if not q.supplied
                and any(not n.optional and n.status != "supplied" for n in p.needs)
                else None
            )
            return api.Reply(
                **info,
                disposition=i.disposition,
                error=reason,
                next_action="Review evidence and clarifications",
                proposal=p,
                requirements=minimum_plan(q.objective, ctx),
                binding=binding(s) if q.supplied else None,
                objective_id=i.objective.id if i.objective else None,
                predicates={f: PREDICATES[f] for f in i.families},
                capabilities=tuple(CapabilityRegistry.standard().discover())
                if q.action == "capabilities"
                else (),
            )
        check(q.plan == s.batch.plan_id and q.policy == r.policy, "stale_revision")
        check(q.evidence == s.vault.source.digest, "invalid_evidence")
        with self.engine.begin() as cx:
            check(
                cx.exec_driver_sql(
                    "select current_database(),current_setting('data_directory'),inet_server_addr(),current_setting('listen_addresses'),current_user"
                ).one()
                == ("sga_test_g", str(root / "data"), None, "", "synthetic"),
                "unauthorized",
            )
            if not isinstance(q, api.Inspect):
                check(
                    cx.execute(
                        text(
                            "select pg_try_advisory_xact_lock(hashtextextended(:key,0))"
                        ),
                        {"key": str(r.workflow)},
                    ).scalar_one(),
                    "recovery_blocked",
                )
            return self._workflow(s, q, principal, now, info)

    def _workflow(self, s, q, principal, now, info):
        r = s.batch.items[0]
        outcome = None
        preview = None
        if isinstance(q, api.Initialize):
            outcome = initialize(s, q, now)
        state = snapshot(s, now)
        if isinstance(q, (api.Command, api.Review)):
            check(state.lifecycle != "cancelled", "workflow_cancelled")
            if q.action != "cancel":
                check(state.recovery != "reconcile", "reconciliation_required")
                proposal(s, now)
            if isinstance(q, api.Review):
                item = next((v for v in s.batch.items if v.digest == q.operation), None)
                check(
                    item and q.approval == uuid5(item.nonce, item.digest),
                    "approval_invalid",
                )
                check(
                    (q.capability.id, q.capability.version)
                    == (item.capability, item.version),
                    "incompatible_capability",
                )
                check(
                    any(
                        o.approval == q.approval
                        and o.review
                        == ("granted" if q.action == "revoke" else "requested")
                        for o in state.approvals
                    ),
                    "approval_invalid",
                )
                outcome = s.ledger.apply(principal, item, q.action)
            else:
                check(q.sequence == state.sequence, "stale_revision")
                if q.action == "cancel":
                    outcome = (
                        cancel_review(s)
                        if state.lifecycle == "verifying"
                        else s.ledger.apply(principal, r, "cancel")
                    )
                elif q.action == "install":
                    check(q.revision < len(self.sessions), "no_progress")
                    nxt = self.sessions[q.revision]
                    check(
                        q.successor == nxt.batch.items[0].plan_digest, "stale_revision"
                    )
                    proposal(nxt, now)
                    outcome = revise(s, nxt)
                    s = nxt
                else:
                    check(
                        not any(
                            o.phase in ("possible", "unresolved", "partial", "overrun")
                            for o in state.approvals
                        ),
                        "reconciliation_required",
                    )
                    check(
                        not any(
                            o.review in ("denied", "revoked", "expired")
                            for o in state.approvals
                        ),
                        "approval_invalid",
                    )
                    check(not state.assessment, "stale_revision")
                    run = coordinate_verified(s)
                    outcome = run["status"]
                    if run.get("reason") == "capacity":
                        outcome = "resource_blocked"
            state = snapshot(s, now)
        elif q.action == "revision_preview":
            check(q.revision < len(self.sessions), "no_progress")
            proposal(self.sessions[q.revision], now)
            preview = replacement(s, self.sessions[q.revision])
        elif q.action == "result" and state.assessment:
            info.update(delivery(s, state))
        code = {
            "approval_required": "approval_required",
            "resource_blocked": "resource_exhausted",
            "reconciliation_required": "reconciliation_required",
            "authorization_denied": "approval_invalid",
            "contradictory": "conflicting_evidence",
            "recovery_blocked": "recovery_blocked",
            "evidence_required": "missing_evidence",
        }.get(outcome)
        if state.recovery == "reconcile" or any(
            op.phase in ("possible", "unresolved", "partial", "overrun")
            for op in state.approvals
        ):
            code = "reconciliation_required"
        elif state.recovery != "payload_available":
            code = "invalid_evidence"
        elif state.lifecycle == "cancelled":
            code = "workflow_cancelled"
        next_action = (
            "Inspect reconciliation"
            if code == "reconciliation_required"
            else "Stop"
            if code or state.lifecycle == "cancelled"
            else "Review assessment"
            if state.assessment
            else "Advance approved workflow"
        )
        if (
            any(o.review == "requested" for o in state.approvals)
            and state.lifecycle != "cancelled"
        ):
            next_action = "Obtain separate reviewer decision"
        if q.action in ("result", "verification"):
            info["requirements"] = minimum_plan(
                s.text, s.ctx.model_copy(update={"inventory": ()})
            )
        return api.Reply(
            **info,
            objective_id=s.ledger._policy._bindings[
                s.batch.items[0].nonce
            ].proposal.plan.objective,
            binding=binding(s),
            state=state,
            disposition=outcome or state.lifecycle,
            error=code,
            next_action=next_action,
            revision=preview,
        )


REQUEST = TypeAdapter(
    Annotated[
        api.Preview | api.Initialize | api.Inspect | api.Command | api.Review,
        Field(discriminator="action"),
    ]
)
