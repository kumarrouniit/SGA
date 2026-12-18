"""Trusted fixture-only composition for the existing state graph. Never accepts live clients."""

from datetime import timedelta
from hashlib import sha256
from time import monotonic
from typing import Literal
from uuid import uuid5

from sqlalchemy.exc import SQLAlchemyError

from . import contracts as c
from .adapters import BINDINGS, analyze, digest, encoded, host, validate_output
from .control_models import Attestation, Request, updated
from .evidence import EDGES, Artifact, Vault, register, registered_parents
from .execution import ROUTES, _Run
from .execution_models import Batch, Limits, Report
from .interpreter import candidate_mapping, interpret
from .persistence import Ledger, _Transaction, check
from .planner import plan
from .planning_models import InventoryItem
from .planning_validation import check_plan
from .registry import CapabilityRegistry


class AnalysisReport(Report):
    simulation: Literal[False] = False
    results: tuple[Artifact, ...] = ()


def inventory(text, ctx, vault):
    src = vault.source
    data = vault.resolve(src, ctx, ctx.clock)
    check(src.complete, "prerequisite")
    labels = set()
    if data.crawl:
        labels.update(("crawl", "owned_crawl", "site"))
    if data.baseline:
        check(
            data.crawl
            and str(data.baseline.requested_url) == str(data.crawl.requested_url)
            and data.baseline.audited_at <= ctx.clock
            and all(
                host(x.affected_url) in ctx.scope.hosts for x in data.baseline.findings
            ),
            "scope",
        )
        labels.add("report")
        if data.baseline.findings:
            labels.add("findings")
    if data.query:
        check(data.query == ctx.keyword, "binding")
        labels.update(("query", "query_source"))
    selectable = candidate_mapping(text)
    if selectable:
        check(
            ctx.page is None
            and data.query
            and data.target
            and data.crawl
            and len({str(p.final_url) for p in data.crawl.pages})
            == len(data.crawl.pages)
            >= 2,
            "binding",
        )
        data.validate_for("alignment", ctx.scope, ctx.clock)
    if data.target:
        check(selectable or data.target == ctx.page, "binding")
        data.page()
        labels.update(("page", "index", "scoped_page"))
    if data.competitors:
        labels.add("cohort")
    if data.backlinks or data.search:
        labels.add("observations")
    if data.performance:
        labels.add("measurements")
    if data.claim:
        check(
            data.crawl
            and any(
                str(p.final_url) == data.claim.url
                and data.claim.excerpt
                and data.claim.excerpt in p.main_text
                for p in data.crawl.pages
            ),
            "scope",
        )
        labels.update(("claim", "sources"))
    subject = interpret(text, ctx).subject_key
    items = []
    for label in sorted(labels):
        ref = c.Ref(
            id=ctx.identity("payload:" + label),
            scope=ctx.scope,
            binding=c.Schema(name="OfflineFixture", version=src.version),
            digest=src.digest,
        )
        row = c.EvidenceRecord(
            **ctx.base("record:" + label),
            requirement=ctx.identity(label),
            kind="observation",
            source_id=src.origin,
            locator=str(src.id),
            observed=src.observed,
            acquired=ctx.clock,
            expires=src.observed + timedelta(days=1),
            payload=ref,
            completeness="complete",
            polarity="positive",
            quality="direct",
            parents=(),
            contradicts=(),
            verification="pass",
        )
        items.append(
            InventoryItem(
                label=label, subject_key=subject, record=row, resolved_digest=src.digest
            )
        )
    return updated(ctx, inventory=tuple(items))


def compile_offline(text, ctx, registry, revision=1):
    """Refine only the existing planner's selected static tasks."""
    p = plan(text, ctx, registry, supplement=revision > 1)
    check(p.status == "valid" and p.plan and not p.authorized, "prerequisite")
    order = (
        "technical",
        "onpage",
        "keywords",
        "intent",
        "purpose",
        "alignment",
        "competitors",
        "serp",
        "links",
        "backlinks",
        "performance",
        "structured",
        "claims",
        "recommend",
        "report",
    )
    tasks = {t.capability.id: t for t in p.plan.tasks}
    check(all(k[4:] in BINDINGS for k in tasks), "unsupported")
    edges = sorted((a, b) for a, b in EDGES if a in tasks and b in tasks)
    check(
        all(
            (d.source, d.target) in {(tasks[a].id, tasks[b].id) for a, b in edges}
            for d in p.plan.dependencies
        ),
        "dependency",
    )
    if "seo.report" in tasks:
        check(any(b == "seo.report" for _, b in edges), "prerequisite")
    dependencies = tuple(
        c.TaskDependency(
            **ctx.base("derivation:" + a + ":" + b),
            source=tasks[a].id,
            target=tasks[b].id,
            kind="evidence",
            predicate="evidence",
            required=True,
        )
        for a, b in edges
    )
    arranged = tuple(tasks["seo." + n] for n in order if "seo." + n in tasks)
    selected = {s.key: s for s in p.selected}
    compiled = updated(
        p.plan,
        id=ctx.identity("offline:" + str(p.plan.id)),
        tasks=arranged,
        dependencies=dependencies,
    )
    check_plan(
        compiled,
        p.interpretation,
        registry,
        p.requirements,
        [(a[4:], b[4:]) for a, b in edges],
    )
    return updated(
        p, plan=compiled, selected=tuple(selected[t.capability] for t in arranged)
    )


def revision_plan(proposal, number):
    if number == 1:
        return proposal
    parent = proposal.plan
    return updated(
        proposal,
        plan=updated(
            parent,
            id=uuid5(parent.id, "revision:" + str(number)),
            revision=number,
            parent_revision=number - 1,
            reason="evidence",
        ),
    )


def compose(
    engine,
    *,
    text,
    context,
    vault,
    principals,
    actor,
    clock,
    policy,
    shared,
    revision=1,
):
    check(
        type(vault) is Vault
        and context.budget
        and not context.budget.limit.cost_micros,
        "authority",
    )
    ctx = inventory(text, context, vault)
    registry = CapabilityRegistry.standard()
    p = revision_plan(compile_offline(text, ctx, registry, revision), revision)
    original = vault.resolve(vault.source, ctx, clock())
    records = {
        item.label: updated(item.record.payload, id=item.record.id)
        for item in ctx.inventory
    }
    bindings = []
    depths = {}
    for task in p.plan.tasks:
        key = task.capability
        spec = registry.lookup(key.id, key.version)
        original.validate_for(key.id[4:], ctx.scope, ctx.clock)
        depths[task.id] = 1 + max(
            (depths[d.source] for d in p.plan.dependencies if d.target == task.id),
            default=0,
        )
        check(
            depths[task.id] <= ctx.max_depth and spec.effects == ("local_read",),
            "capacity",
        )
        u = updated(
            spec.resources,
            steps=3,
            revisions=1,
            wall_ms=spec.timeout_ms,
            storage_bytes=1048576,
            pages=len(original.crawl.pages) if original.crawl else 0,
        )
        request = Request(
            scope=ctx.scope,
            actor=principals[actor].actor,
            session=principals[actor].session,
            workflow=ctx.workflow_id,
            task=task.id,
            revision=p.plan.revision,
            plan_digest=sha256(p.plan.model_dump_json().encode()).hexdigest(),
            capability=key.id,
            version=key.version,
            registry=registry.digest,
            policy=policy,
            params=task.input.digest,
            effects=spec.effects,
            ceiling=u,
            depth=depths[task.id],
            nonce=uuid5(task.id, "offline:" + vault.source.digest),
            evidence=tuple(records[k] for k in spec.evidence),
        )
        bindings.append(
            Attestation(
                request=request,
                proposal=p,
                adapter=True,
                prerequisites=spec.preconditions,
                evidence_labels=spec.evidence,
                expires=task.deadline,
            )
        )
    batch = Batch(
        items=tuple(b.request for b in bindings),
        edges=tuple((d.source, d.target) for d in p.plan.dependencies),
        plan_id=p.plan.id,
    )
    ledger = Ledger(
        engine,
        clock=clock,
        principals=principals,
        policy=policy,
        budget=ctx.budget,
        bindings=bindings,
        tenant_limit=shared,
        property_limit=shared,
        provider_limit=shared,
    )
    return ledger, batch, ctx


class _Analysis(_Run):
    report_type = AnalysisReport
    accepted_event = "analysis_registered"

    def propose(self):
        return revision_plan(
            compile_offline(
                self.text, self.ctx, self.registry, self.batch.items[0].revision
            ),
            self.batch.items[0].revision,
        )

    def check_plan(self, tx):
        super().check_plan(tx)
        check(
            all(
                e.digest == self.source.digest
                for item in self.batch.items
                for e in item.evidence
            ),
            "binding",
        )
        data = self.vault.resolve(self.source, self.ctx, tx.now)
        from .retention import retained

        self.reused = {
            item.task
            for item in self.batch.items
            if not tx.flow["cancelled"] and retained(tx, item.task, data=data)
        }
        for item in self.batch.items:
            if (
                tx.sql(
                    "select 1 from sg_analysis where tenant=:t and property=:p and workflow=:w and nonce=:id",
                    id=item.nonce,
                ).first()
                and not tx.flow["cancelled"]
            ):
                other = _Transaction(tx.db, tx.a, self.actor, item, tx.limits)
                other.flow, other.now = tx.flow, tx.now
                artifact = registered_parents(other, include_self=True)[item.task][0]
                check(artifact.source == self.source, "scope")

    compact = False

    @property
    def routes(self):
        if not self.compact:
            return ROUTES
        return {
            **ROUTES,
            "recover": tuple(dict.fromkeys((*ROUTES["recover"], *ROUTES["resolve"]))),
        }

    def step(self, tx, name):
        nxt = super().step(tx, name)
        # Only fuse pure routing decisions under the same locked projection.
        # All effects, admission and settlement retain their own transactions.
        if self.compact and (
            (name == "recover" and nxt == "resolve")
            or (name == "prerequisites" and nxt == "authorize")
            or (name == "resolve" and nxt in ("approval_wait", "verify"))
        ):
            return super().step(tx, nxt)
        return nxt

    def effect(self, tx, name):
        r = tx.r
        data = self.vault.resolve(self.source, self.ctx, tx.now)
        key = r.capability[4:]
        data.validate_for(key, r.scope, tx.now)
        spec = self.registry.lookup(r.capability, r.version)
        check(
            spec.availability == "available"
            and spec.effects == ("local_read",)
            and not r.provider
            and not r.ceiling.cost_micros
            and r.evidence
            and all(x.digest == self.source.digest for x in r.evidence),
            "authority",
        )
        parents = registered_parents(tx)
        checksums = tuple(x.checksum for x, _ in parents.values())
        check(
            all(
                x.source == self.source or x.task in self.reused
                for x, _ in parents.values()
            ),
            "scope",
        )
        if name == "simulate":
            tx.event("offline_invocation")
            start = monotonic()
            try:
                self.raw = analyze(
                    key, data, {x.capability.id[4:]: v for x, v in parents.values()}
                )
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                ArithmeticError,
                RuntimeError,
                AttributeError,
            ):
                return self.finish("reconciliation_required", "analysis_failed")
            self.elapsed = max(1, int((monotonic() - start) * 1000))
            check(self.elapsed <= r.ceiling.wall_ms, "capacity")
            self.parent_digests = checksums
            return "validate_result"
        check(self.parent_digests == checksums, "stale")
        try:
            value = validate_output(key, self.raw)
        except (ValueError, KeyError, TypeError):
            return self.finish("reconciliation_required", "invalid_output")
        if name == "validate_result":
            gaps = ["Supplied sample only. No verified business outcome."]
            if key in ("keywords", "intent", "alignment"):
                gaps.append(
                    "No independent search volume, CPC, difficulty, ranking or traffic measurements."
                )
            if key == "backlinks":
                gaps.append("Missing records do not establish absence.")
            if key == "structured":
                gaps.append("Markup does not establish search appearance.")
            if key == "links":
                gaps.append("Orphans require independent complete graph coverage.")
            self.result = Artifact(
                provenance=self.source.origin,
                source=self.source,
                workflow=r.workflow,
                scope=r.scope,
                plan=self.batch.plan_id,
                revision=r.revision,
                task=r.task,
                operation=r.nonce,
                fence=self.fence,
                binding=r.digest,
                capability=spec.key,
                output_schema=spec.output_schema,
                inputs=r.evidence,
                parents=checksums,
                input_bytes=len(
                    data.model_dump_json(exclude_computed_fields=True).encode()
                ),
                output_digest=digest(value),
                output=encoded(value),
                complete=self.source.complete,
                gaps=tuple(gaps),
            )
            return "settle"
        check(name == "settle" and self.result.output_digest == digest(value))
        account = _Transaction(tx.db, tx.a, self.accountant, r, tx.limits)
        account.lock()
        actual = c.Usage(
            tasks=1,
            steps=3,
            wall_ms=self.elapsed,
            storage_bytes=len(self.result.model_dump_json().encode()),
            pages=len(data.crawl.pages) if data.crawl else 0,
        )
        check(r.ceiling.covers(actual), "capacity")
        register(tx, self.result)
        account.execute(
            "settle",
            actual=actual,
            receipt=uuid5(r.nonce, "local-receipt"),
            result=uuid5(r.nonce, self.result.checksum),
        )
        return "resolve"

    def durable(self, name):
        nxt = super().durable(name)
        if name == "settle" and nxt == "resolve":
            self.results = (*self.results, self.result)
        return nxt


DEFAULT_LIMITS = Limits()


def coordinate_offline(
    text,
    ctx,
    *,
    ledger,
    batch,
    vault,
    actor,
    accountant,
    checkpoint=None,
    limits=DEFAULT_LIMITS,
    compact=False,
):
    try:
        check(type(vault) is Vault and type(ledger) is Ledger and text, "authority")
        run = _Analysis(
            text, ctx, ledger, actor, accountant, batch, checkpoint, limits, ()
        )
        check(type(compact) is bool, "authority")
        run.compact = compact
        run.vault = vault
        run.source = vault.source
        check(inventory(text, ctx, vault) == ctx and run.batch, "binding")
        return run.run()
    except SQLAlchemyError:
        return AnalysisReport(
            disposition="recovery_blocked", reason="ledger_unavailable"
        )
    except (ValueError, TypeError, KeyError):
        return AnalysisReport(
            disposition="recovery_blocked", reason="missing_or_invalid_evidence"
        )
