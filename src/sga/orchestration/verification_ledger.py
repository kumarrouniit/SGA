"""Transactional continuation of the offline graph. Private synthetic ledger only."""

from dataclasses import dataclass
from hashlib import sha256
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .adapters import digest, encoded
from .decision_context import Context as PriorityContext
from .evidence import Vault, registered_parents
from .execution import validate_batch
from .execution_models import Batch, Limits
from .offline import compile_offline, coordinate_offline, inventory, revision_plan
from .persistence import CURRENT, SCOPE, Ledger, Rejected, _Transaction, check
from .planning_models import Context
from .verification import Assessment, RevisionGate, assess, propose


@dataclass(frozen=True)
class Session:
    text: str
    ctx: Context
    ledger: Ledger
    batch: Batch
    vault: Vault
    actor: object
    accountant: object
    custody: bytes | None = None
    priorities: tuple[PriorityContext, ...] = ()

    def run(self, *, compact=False):
        return coordinate_offline(
            self.text,
            self.ctx,
            ledger=self.ledger,
            batch=self.batch,
            vault=self.vault,
            actor=self.actor,
            accountant=self.accountant,
            compact=compact,
        )

    def locked(self, cx, *, candidate=False):
        r = self.batch.items[0]
        check(
            cx.get_isolation_level() == "READ COMMITTED"
            and cx.exec_driver_sql("select current_database()").scalar_one()
            == "sga_test_g",
            "scope",
        )
        a = self.ledger._policy
        tx = _Transaction(cx, a, self.actor, r, self.ledger.limits)
        tx.lock()
        f = tx.flow
        check(
            type(self.vault) is Vault
            and f
            and not f["cancelled"]
            and f["actor"] == r.actor == tx.person.actor
            and tx.person.scope == r.scope
            and tx.person.session == r.session
            and tx.person.role in ("analyst", "admin")
            and f["rev"] + int(candidate) == r.revision
            and f["deadline"] > tx.now
            and f["deadline"] == a._budget.deadline
            and f["ceiling"] == a._budget.limit.model_dump()
            and a._budget == self.ctx.budget
            and self.ctx.scope == r.scope
            and f["original"]
            == self.ctx.identity("objective:" + sha256(self.text.encode()).hexdigest()),
            "stale",
        )
        check(inventory(self.text, self.ctx, self.vault) == self.ctx, "binding")
        p = revision_plan(
            compile_offline(self.text, self.ctx, a._registry, r.revision), r.revision
        )
        validate_batch(self.batch, p, self.ctx, Limits(), a._registry)
        check(
            p.plan.objective == f["normalized"]
            and all(
                a._bindings[x.nonce].request == x and a._bindings[x.nonce].proposal == p
                for x in self.batch.items
            ),
            "binding",
        )
        return tx, p


def contract(session):
    from .investigation import OBJECTIVE

    r = session.batch.items[0]
    return {
        **(
            {
                "investigation": "3.0.0",
                "context_digest": digest(
                    [x.model_dump(mode="json") for x in session.priorities]
                ),
            }
            if session.text.casefold().strip() == OBJECTIVE
            else {}
        ),
        "verification": "1.2.0",
        "interpretation": "1.0.0",
        "deliverable": "1.0.0",
        "capabilities": {x.capability: x.version for x in session.batch.items},
        "registry": r.registry,
        "policy": r.policy,
        "evidence": "1.0.0",
        "report": "1.0.0",
        "revision": r.revision,
        "observations": [session.vault.source.digest],
    }


def compatibility(
    saved,
    expected,
    *,
    missing=False,
    stale=False,
    replaced=False,
    historical=False,
    uncertain=False,
):
    if uncertain:
        return "reconciliation_required"
    if not saved or set(saved) != set(expected):
        return "missing_metadata"
    if missing:
        return "missing_payload"
    if replaced or saved["observations"] != expected["observations"]:
        return "superseded"
    if saved != expected:
        if (
            saved["verification"] == "1.2.0"
            and expected["verification"] == "1.2.1"
            and saved | {"verification": "1.2.1"} == expected
        ):
            return "reverify"
        return "incompatible"
    if historical:
        return "historical_only"
    return "stale" if stale else "reusable"


def _decision(session, cx, *, records=None):
    tx, p = session.locked(cx)
    check(
        tx.flow["status"] == "verifying" and tx.flow["recovery"] != "reconcile",
        "unresolved",
    )
    check(
        not tx.sql(
            "select 1 from sg_op where "
            + SCOPE
            + " and phase in ('partial','unresolved','possible','claimed','intent','overrun')"
        ).first(),
        "unresolved",
    )
    src = session.vault.source
    data = session.vault.resolve(src, session.ctx, tx.now)
    if records is None:
        records = {}
    for r in session.batch.items:
        child = _Transaction(cx, tx.a, session.actor, r, tx.limits)
        child.now, child.flow = tx.now, tx.flow
        from .retention import retained

        carry = retained(child, r.task, data=data)
        if carry:
            records[r.capability[4:]] = carry
            continue
        obj, val = registered_parents(child, include_self=True)[r.task]
        check(
            obj.source == src and obj.operation == r.nonce and obj.binding == r.digest,
            "binding",
        )
        records[r.capability[4:]] = obj, val
    result = assess(
        p.interpretation.families,
        data,
        src,
        records,
        tx.now,
        p.interpretation.period or session.ctx.scope.window,
    )
    from .deliverables import qualify

    result, dimensions = qualify(
        p.interpretation.normalized,
        p.interpretation.families,
        result,
        data,
        values={k: v for k, (_, v) in records.items()},
        source=src,
        now=tx.now,
        window=p.interpretation.period or session.ctx.scope.window,
    )
    from .investigation import OBJECTIVE, investigate
    from .report_review import sections

    specialist = {}
    if session.text.casefold().strip() == OBJECTIVE:
        check(
            set(records) == {"technical"} and src.origin == "fixture" and src.complete,
            "invalid_evidence",
        )
        report = investigate(session, src, data.crawl, records["technical"], tx.now)
        specialist["investigation"] = report.model_dump(mode="json")
        result = Assessment(
            status=report.coverage,
            established=("observations",),
            unmet=("complete_evidence",) if report.coverage == "partial" else (),
        )
        from .deliverables import Dimension

        dimensions = (
            Dimension(
                family="technical",
                claim="investigation",
                subjects=tuple(x.ref for x in report.findings),
                required=report.investigation.dimensions,
                evidence=("crawl",),
                observed=tuple(sorted({x.fetched_at for x in data.crawl.pages})),
                source_digest=src.digest,
                conflicts=(),
                satisfied=result.status == "satisfied",
                method="derivation",
                status="supported" if result.status == "satisfied" else "missing",
            ),
        )

    # A report references its actual direct inputs. Upstream dependencies
    # remain separately checked by registered_parents and assess.
    direct = {
        parent
        for parent, child in session.batch.edges
        if "report" in records and child == records["report"][0].task
    }
    checks = (
        sections(
            records["report"][1],
            {k: v for k, (obj, v) in records.items() if obj.task in direct},
            data,
            src,
            tx.now,
        )
        if "report" in records
        else {}
    )
    body = {
        **specialist,
        **({"report_checks": checks} if checks else {}),
        "rules": "1.2.0",
        "contract": contract(session),
        "dimensions": [x.model_dump(mode="json") for x in dimensions],
        "source": src.digest,
        "artifacts": [
            [str(x.task), str(x.operation), x.checksum] for x, _ in records.values()
        ],
        "assessment": result.model_dump(mode="json"),
        "limitations": [
            "Supplied offline evidence only",
            "Shared native schemas, canonical parsing and remedy dictionary. Independent accuracy unknown.",
            "No implementation or business verification",
        ],
        "previous": tx.r.revision - 1 or None,
        "objective": str(tx.flow["normalized"]),
        "registered": src.observed.isoformat(),
        "origin": src.origin,
    }
    return tx, result, body


def verify(session, *, recover=False):
    with (
        session.ledger.engine.connect() if recover else session.ledger.engine.begin()
    ) as cx:
        tx, result, body = _decision(session, cx)
        row = tx.sql("select * from sg_verification where " + CURRENT).one_or_none()
        if row:
            check(
                row["digest"] == digest(body)
                and row["decision"] == body
                and row["plan_digest"] == tx.r.plan_digest
                and row["objective"] == tx.flow["normalized"],
                "verification_changed",
            )
        else:
            check(not recover, "missing")
            tx.sql(
                "insert into sg_verification values(:t,:p,:w,:v,:objective,:plan,:now,:digest,:body)",
                objective=tx.flow["normalized"],
                plan=tx.r.plan_digest,
                digest=digest(body),
                body=encoded(body),
            )
            tx.event("objective_assessed", False)
        return result


def supersede_pending(old, new):
    """Explicit owner replacement before any protected execution. Never a grant."""
    from .retention import improvement
    from .verification import empty

    check(
        type(old) is Session
        and type(new) is Session
        and old.ledger.engine is new.ledger.engine
        and old.actor is new.actor
        and old.text == new.text
        and old.ledger.limits == new.ledger.limits
        and old.ctx.model_copy(update={"inventory": ()})
        == new.ctx.model_copy(update={"inventory": ()}),
        "scope",
    )
    with old.ledger.engine.begin() as cx:
        tx, p = old.locked(cx)
        nxt, _ = new.locked(cx, candidate=True)
        check(
            tx.person == nxt.person
            and tx.flow["status"] == "awaiting_approval"
            and nxt.r.session == tx.r.session
            and tx.r.registry == nxt.r.registry
            and tx.r.policy == nxt.r.policy
            and old.batch.edges == new.batch.edges
            and [(x.task, x.capability, x.version) for x in old.batch.items]
            == [(x.task, x.capability, x.version) for x in new.batch.items],
            "binding",
        )
        before = old.vault.resolve(old.vault.source, old.ctx, tx.now)
        after = new.vault.resolve(new.vault.source, new.ctx, nxt.now)
        check(
            old.vault.source.origin == new.vault.source.origin == "fixture"
            and before.crawl
            and after.crawl
            and not after.crawl.failures
            and not after.restrictions
            and before.model_copy(update={"crawl": None, "baseline": None})
            == after.model_copy(update={"crawl": None, "baseline": None})
            and improvement(before, after, empty(p.interpretation.families), nxt.now),
            "no_progress",
        )
        return nxt.replace_pending(old.batch, new.batch)


def revise(old, new, *, preview=False):
    """Install a more complete, bounded offline revision under the workflow lock."""
    check(
        old.ledger.engine is new.ledger.engine
        and old.text == new.text
        and old.batch.items
        and new.batch.items
        and old.ctx.scope == new.ctx.scope
        and old.ctx.workflow_id == new.ctx.workflow_id
        and old.ctx.budget == new.ctx.budget
        and old.ledger.limits == new.ledger.limits
        and old.actor is new.actor,
        "scope",
    )
    # Preview acquires the same locks but rolls back even the tenant clock update.
    with old.ledger.engine.connect() if preview else old.ledger.engine.begin() as cx:
        original, successor = contract(old), contract(new)
        check(
            all(
                original[k] == successor[k]
                for k in original
                if k not in ("observations", "revision", "capabilities")
            )
            and all(
                successor["capabilities"].get(k, v) == v
                for k, v in original["capabilities"].items()
            ),
            "stale",
        )
        tx, result, body = _decision(old, cx)
        saved = tx.sql("select * from sg_verification where " + CURRENT).one()
        check(
            saved["digest"] == digest(body)
            and saved["decision"] == body
            and saved["objective"] == tx.flow["normalized"]
            and saved["plan_digest"] == tx.r.plan_digest,
            "stale",
        )
        nxt, _ = new.locked(cx, candidate=True)
        prior_crawl = old.vault.resolve(old.vault.source, old.ctx, tx.now).crawl
        if (
            len(old.batch.items) > 1
            or len(new.batch.items) > 1
            or tx.r.capability != "seo.technical"
            or (prior_crawl and len(prior_crawl.pages) > 1)
        ):
            from .retention import install

            return install(old, new, tx, nxt, result, saved, preview)
        r = nxt.r
        check(
            r.capability == tx.r.capability == "seo.technical"
            and r.registry == tx.r.registry
            and r.policy == tx.r.policy
            and r.session == tx.r.session
            and r.nonce != tx.r.nonce,
            "binding",
        )
        before = old.vault.resolve(old.vault.source, old.ctx, tx.now)
        after = new.vault.resolve(new.vault.source, new.ctx, nxt.now)
        check(
            old.vault.source.origin == new.vault.source.origin == "fixture"
            and before.restrictions == after.restrictions
            and len(before.crawl.pages) == len(after.crawl.pages) == 1,
            "scope",
        )
        a, b = before.crawl.pages[0], after.crawl.pages[0]
        seen = tx.sql(
            "select 1 from sg_verification where "
            + SCOPE
            + " and decision->>'source'=:src",
            src=new.vault.source.digest,
        ).first()
        gate = RevisionGate(
            capability="technical",
            old=old.vault.source.digest,
            new=new.vault.source.digest,
            revision=tx.r.revision,
            capacity=r.revision <= tx.flow["ceiling"]["revisions"],
            previously_seen=bool(seen),
            progresses=(
                a.final_url == b.final_url
                and a.fetched_at < b.fetched_at <= nxt.now
                and not a.metadata_declarations_available
                and b.metadata_declarations_available
                and b.http_status == 200
                and not after.crawl.failures
            ),
        )
        check(propose(gate, result) == "propose", "no_progress")
        nxt.validate()
        nxt.capacity()
        proposal = {
            "objective": str(tx.flow["normalized"]),
            "revision": r.revision,
            "trigger": saved["digest"],
            "unmet": result.unmet,
            "old_source": gate.old,
            "new_source": gate.new,
            "superseded": str(tx.r.nonce),
            "replacement": str(r.nonce),
            "ceiling": r.ceiling.model_dump(),
            "new_approval": True,
            "authorized": False,
            "retained": [],
            "edges": [],
            "reason": "More complete title evidence for same URL",
            "verification": "Recheck title declarations",
            "stop": "No change, budget or revision limit",
        }
        if preview:
            return proposal
        nxt._install_plan(new.batch.items, new.batch.edges, new.batch.plan_id)
        nxt.update("awaiting_approval", "resolved")
        nxt.lock()
        nxt.execute("checkpoint")
        nxt.event("verification_revision", False)
        return "approval"


class State(TypedDict, total=False):
    status: str
    assessment: Assessment
    requirements: object
    reason: str


def coordinate_verified(session, replacement=None):
    """No automatic grant. Each invocation can install at most one reviewed successor."""
    g = StateGraph(State)

    def execute(state):
        report = session.run(compact=True)
        if report.reason == "missing_or_invalid_evidence":
            from .evidence_plan import minimum_plan

            return {
                "status": "evidence_required",
                "requirements": minimum_plan(
                    session.text, session.ctx.model_copy(update={"inventory": ()})
                ),
            }
        if report.disposition == "partially_executed":
            return {"status": report.disposition, "reason": report.reason}
        return {"status": report.disposition}

    g.add_node("execute", execute)

    def review(state):
        x = verify(session)
        return {"status": x.status, "assessment": x}

    g.add_node("verify", review)

    def install(state):
        try:
            return {"status": revise(session, replacement)}
        except Rejected as error:
            return {
                "status": {
                    "capacity": "resource",
                    "unresolved": "reconcile",
                    "no_progress": "stop",
                }.get(str(error), "recovery_blocked")
            }

    g.add_node("revise", install)
    g.add_edge(START, "execute")
    g.add_conditional_edges(
        "execute",
        lambda s: "verify" if s["status"] == "ready_for_verification" else END,
    )
    g.add_conditional_edges(
        "verify",
        lambda s: (
            "revise"
            if replacement
            and s["status"] in ("insufficient", "partial", "contradictory")
            else END
        ),
    )
    g.add_edge("revise", END)
    return g.compile().invoke({}, {"recursion_limit": 6})


def cancel_review(session):
    """Explicit actor cancellation of an analytical verification handoff."""
    with session.ledger.engine.begin() as cx:
        tx, _ = session.locked(cx)
        check(tx.flow["status"] == "verifying", "stale")
        return tx.cancel()
