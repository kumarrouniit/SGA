"""Revision-local references to verified, dependency-bound offline work."""

from datetime import datetime, timedelta
from uuid import uuid5

from sga.technical_audit.indexability import _canonical_declarations

from .adapters import digest, encoded
from .control_models import Request
from .evidence import EDGES, Artifact, registered_parents, validate_link
from .persistence import CURRENT, SCOPE, _Transaction, check
from .verification import observations


def projection(key, data):
    """Only dependencies read by reviewed local adapters. No remote or historical work."""
    if key == "intent":
        return digest(data.query)
    if key == "claims" and data.claim and data.crawl:
        matches = [p for p in data.crawl.pages if str(p.final_url) == data.claim.url]
        if (
            len(matches) == 1
            and data.claim.excerpt
            and data.claim.excerpt in matches[0].main_text
        ):
            return digest(
                [
                    data.crawl.completed_at.isoformat(),
                    data.claim.model_dump(mode="json"),
                    matches[0].model_dump(mode="json", exclude_computed_fields=True),
                ]
            )
    if key == "purpose":
        from sga.keyword_audit.decisions import repeated_copy

        page = data.page()
        return digest(
            [
                data.target,
                data.crawl.pages.index(page),
                page.model_dump(mode="json", exclude_computed_fields=True),
                sorted(repeated_copy(data.crawl.pages)),
            ]
        )
    if key == "alignment":
        return digest(
            [
                data.query,
                list(data.entities),
                data.target,
                data.crawl.model_dump(mode="json", exclude_computed_fields=True),
            ]
        )
    if key in ("technical", "onpage", "structured", "links"):
        return digest(data.crawl.model_dump(mode="json", exclude_computed_fields=True))
    return None


def improvement(before, after, result, now):
    old = {str(p.final_url): p for p in before.crawl.pages}
    new = {str(p.final_url): p for p in after.crawl.pages}
    check(
        len(old) == len(before.crawl.pages)
        and len(new) == len(after.crawl.pages)
        and old.keys() <= new.keys()
        and before.crawl.requested_url == after.crawl.requested_url
        and before.crawl.completed_at <= after.crawl.completed_at <= now,
        "scope",
    )
    gained = False
    if before.search != after.search:
        a, b = before.search, after.search
        check(
            "serp" in result.unmet
            and a
            and b
            and (a.query, a.device, a.market, a.language)
            == (b.query, b.device, b.market, b.language)
            and a.observed < now - timedelta(days=2) <= b.observed <= now
            and len(b.results) >= 2,
            "no_progress",
        )
        gained = True
    for url, b in new.items():
        check(
            now - timedelta(days=7) <= b.fetched_at <= now
            and len({x["resolved_target"] for x in _canonical_declarations(b)}) <= 1
            and (
                not b.title_declarations
                or bool(b.page_title) == any(b.title_declarations)
            ),
            "no_progress",
        )
        if url not in old:
            # Only expand to a previously recorded crawl destination.
            check(
                "links" in result.unmet
                and b.http_status == 200
                and any(
                    str(x.url) == url for p in old.values() for x in p.internal_links
                ),
                "scope",
            )
            gained = True
            continue
        a = old[url]
        if a == b:
            continue
        check(
            a.fetched_at < b.fetched_at
            and b.http_status == 200
            and (
                not a.metadata_declarations_available
                or b.metadata_declarations_available
            )
            and (not a.link_evidence_complete or b.link_evidence_complete)
            and (
                not a.primary_content
                or a.primary_content.incomplete
                or (b.primary_content and not b.primary_content.incomplete)
            ),
            "no_progress",
        )
        gained |= bool(
            "structured" in result.unmet
            and not a.structured_data_markup
            and len(b.structured_data_markup) == 1
            and b.structured_data_markup[0].format == "json_ld"
            and (b.structured_data_markup[0].markup or "").strip()
        )
        gained |= bool(
            (
                not a.metadata_declarations_available
                and b.metadata_declarations_available
                and {"technical", "onpage", "title_inventory"}.intersection(
                    result.unmet
                )
            )
            or (
                not a.link_evidence_complete
                and b.link_evidence_complete
                and "links" in result.unmet
            )
            or (
                a.primary_content
                and a.primary_content.incomplete
                and b.primary_content
                and not b.primary_content.incomplete
                and b.main_text
                and "purpose" in result.unmet
                and after.target == url
            )
        )
    return gained


def retained(tx, task, *, consumer=None, data=None, stack=()):
    r = tx.r
    check(task not in stack and len(stack) < 6, "dependency")
    if r.revision == 1:
        return None
    row = tx.sql(
        "select * from sg_task where " + CURRENT + " and task=:target", target=task
    ).one()
    m = row["evidence"].get("reuse")
    if not m:
        return None
    key = row["capability"][4:]
    edges = [
        x["parent"]
        for x in tx.sql(
            "select parent from sg_edge where "
            + CURRENT
            + " and task=:target order by parent",
            target=task,
        )
    ]
    check(
        [str(x) for x in edges] == m["edges"] and 1 <= m["origin"] < r.revision,
        "dependency",
    )
    chain = []
    for parent in edges:
        pair = retained(tx, parent, data=data, stack=(*stack, task))
        check(
            pair and (pair[0].capability.id, row["capability"]) in EDGES, "dependency"
        )
        chain.append(pair[0].checksum)
    for rev in range(m["origin"] + 1, r.revision):
        link = tx.sql(
            "select t.evidence,v.decision,v.digest from sg_task t join sg_verification v using(tenant,property,workflow,rev) where "
            + SCOPE
            + " and rev=:prior and task=:target",
            prior=rev,
            target=task,
        ).one()
        info = link["evidence"].get("reuse")
        check(
            info
            and info["artifact"] == m["artifact"]
            and info["projection"] == m["projection"]
            and link["digest"] == digest(link["decision"])
            and key in link["decision"]["assessment"]["established"]
            and tx.sql(
                "select 1 from sg_event where " + SCOPE + " and kind=:kind",
                kind="reuse_" + digest(info),
            ).first(),
            "stale",
        )
    check(
        row["status"] == "completed"
        and row["deadline"] > tx.now
        and key
        in (
            "intent",
            "claims",
            "purpose",
            "alignment",
            "technical",
            "onpage",
            "structured",
            "links",
        )
        and row["evidence"]["digest"] == m["request"]
        and m["task"] == str(task)
        and m["revision"] == r.revision
        and m["plan"] == r.plan_digest
        and r.evidence
        and all(x.digest == m["source"] for x in r.evidence)
        and tx.flow["rev"] == r.revision
        and not tx.flow["cancelled"]
        and tx.sql(
            "select 1 from sg_event where " + SCOPE + " and kind=:kind",
            kind="reuse_" + digest(m),
        ).first(),
        "stale",
    )
    if consumer:
        check(
            (row["capability"], consumer.capability) in EDGES
            and consumer.plan_digest == r.plan_digest
            and consumer.revision == r.revision
            and consumer.scope == r.scope
            and consumer.workflow == r.workflow,
            "dependency",
        )
    old = tx.sql(
        """select o.binding,o.review,o.phase,o.fence,o.digest as binding_hash,a.digest,a.artifact,
            t.status,l.state,l.result,p.plan,p.digest as plan_hash,v.decision,v.digest as proof
            from sg_op o join sg_analysis a using(tenant,property,workflow,nonce,fence)
            join sg_attempt l using(tenant,property,workflow,nonce,fence)
            join sg_task t using(tenant,property,workflow,rev,task)
            join sg_plan p using(tenant,property,workflow,rev)
            join sg_verification v using(tenant,property,workflow,rev)
            join sg_receipt rc using(tenant,property,workflow,nonce)
            where o.tenant=:t and o.property=:p and o.workflow=:w and o.rev=:prior
            and o.task=:target and rc.final and rc.actual=o.actual""",
        prior=m["origin"],
        target=task,
    ).one_or_none()
    check(old, "prerequisite")
    req = Request.model_validate_json(encoded(old["binding"]))
    obj = Artifact.model_validate_json(encoded(old["artifact"]))
    check(
        req.task == task
        and req.capability == row["capability"]
        and req.version == row["edition"]
        and req.policy == r.policy
        and req.registry == r.registry
        and req.workflow == r.workflow
        and req.scope == r.scope
        and req.revision == m["origin"]
        and req.session == r.session
        and req.actor == r.actor
        and req.digest == old["binding_hash"]
        and req.plan_digest == old["plan_hash"]
        and old["proof"] == digest(old["decision"]) == m["proof"]
        and old["decision"]["source"] == obj.source.digest
        and key in old["decision"]["assessment"]["established"]
        and old["review"] == old["phase"] == "consumed"
        and old["status"] == "completed"
        and old["state"] == "closed"
        and old["result"] == uuid5(req.nonce, old["digest"])
        and old["fence"] == obj.fence
        and old["digest"] == m["artifact"]
        and tx.now < datetime.fromisoformat(m["expires"]),
        "stale",
    )
    val = validate_link(
        obj,
        req,
        None,
        old["plan"],
        obj.source,
        chain,
        tx.now,
        old["digest"],
        active=True,
        registered=True,
        registry=tx.a._registry,
    )
    if data is not None:
        check(
            projection(key, data) == m["projection"]
            and not data.restrictions
            and observations(data, key, val),
            "binding",
        )
    return obj, val


def compatible_sources(text, ctx, before, after, result):
    """A free candidate may change only inside the original ordered URL set."""
    from .interpreter import candidate_mapping

    excluded = {"crawl": None, "baseline": None, "search": None}
    if candidate_mapping(text):
        urls = lambda d: tuple(str(p.final_url) for p in d.crawl.pages)
        check(
            ctx.page is None
            and before.query == ctx.keyword
            and before.target
            and after.target
            and urls(before) == urls(after)
            and len(set(urls(before))) >= 2,
            "scope",
        )
        if before.target != after.target:
            previous = before.page()
            target = after.page()
            prior = before.crawl.pages[urls(before).index(after.target)]
            check(
                "purpose" in result.unmet
                and "purpose" not in result.established
                and previous.primary_content
                and previous.primary_content.incomplete
                and prior.primary_content
                and prior.primary_content.incomplete
                and target.primary_content
                and not target.primary_content.incomplete
                and target.fetched_at > prior.fetched_at
                and target.main_text.strip()
                and target.http_status == 200
                and target.metadata_declarations_available
                and target.page_title
                and target.headings
                and target.page_title == target.headings[0]
                and before.query.casefold().removeprefix("how to ")
                in target.page_title.casefold()
                and all(
                    a == b
                    for a, b in zip(before.crawl.pages, after.crawl.pages, strict=True)
                    if str(b.final_url) != after.target
                ),
                "no_progress",
            )
            excluded["target"] = None
    return before.model_copy(update=excluded) == after.model_copy(update=excluded)


def install(old, new, tx, nxt, result, saved, preview):
    r = nxt.r
    check(
        r.revision <= min(3, tx.flow["ceiling"]["revisions"])
        and r.policy == tx.r.policy
        and r.registry == tx.r.registry
        and r.session == tx.r.session
        and old.ctx.model_copy(update={"inventory": ()})
        == new.ctx.model_copy(update={"inventory": ()})
        and old.vault.source.origin == new.vault.source.origin == "fixture",
        "scope",
    )
    before = old.vault.resolve(old.vault.source, old.ctx, tx.now)
    after = new.vault.resolve(new.vault.source, new.ctx, nxt.now)
    check(
        result.status in ("partial", "insufficient")
        and result.unmet
        and not result.conflicts
        and before.crawl
        and after.crawl
        and not after.crawl.failures
        and not after.restrictions
        and compatible_sources(old.text, old.ctx, before, after, result)
        and improvement(before, after, result, nxt.now)
        and not tx.sql(
            "select 1 from sg_verification where "
            + SCOPE
            + " and decision->>'source'=:src",
            src=new.vault.source.digest,
        ).first(),
        "no_progress",
    )
    prior = {x.capability: x for x in old.batch.items}
    reuse = {}
    for item in new.batch.items:
        prev = prior.get(item.capability)
        check(
            not prev or (prev.nonce != item.nonce and prev.version == item.version),
            "binding",
        )
        key = item.capability[4:]
        edges = sorted(x for x, y in new.batch.edges if y == item.task)
        if (
            prev
            and prev.task == item.task
            and key in result.established
            and projection(key, before)
            and projection(key, before) == projection(key, after)
            and edges == sorted(x for x, y in old.batch.edges if y == prev.task)
            and all(parent in reuse for parent in edges)
        ):
            child = _Transaction(tx.db, tx.a, old.actor, prev, tx.limits)
            child.now, child.flow = tx.now, tx.flow
            obj, val = registered_parents(child, include_self=True)[prev.task]
            check(observations(after, key, val), "binding")
            earlier = (
                tx.sql(
                    "select evidence from sg_task where "
                    + CURRENT
                    + " and task=:target",
                    target=prev.task,
                )
                .one()["evidence"]
                .get("reuse")
            )
            reuse[item.task] = {
                "request": item.digest,
                "task": str(item.task),
                "plan": r.plan_digest,
                "revision": r.revision,
                "source": new.vault.source.digest,
                "projection": projection(key, after),
                "artifact": obj.checksum,
                "origin": obj.revision,
                "edges": list(map(str, edges)),
                "proof": earlier["proof"] if earlier else saved["digest"],
                "expires": earlier["expires"]
                if earlier
                else tx.a._bindings[prev.nonce].expires.isoformat(),
            }
        else:
            fresh = _Transaction(tx.db, nxt.a, new.actor, item, nxt.limits)
            fresh.now, fresh.flow = nxt.now, nxt.flow
            fresh.capacity()
    check(len(reuse) < len(new.batch.items), "no_progress")
    summary = {
        "revision": r.revision,
        "retained": list(map(str, reuse)),
        "unmet": result.unmet,
        "authorized": False,
        "edges": [[str(a), str(b)] for a, b in new.batch.edges],
        "new_approval": True,
    }
    if preview:
        return summary
    nxt._install_plan(new.batch.items, new.batch.edges, new.batch.plan_id)
    nxt.lock()
    for item in new.batch.items:
        m = reuse.get(item.task)
        prev = prior.get(item.capability)
        info = {
            "disposition": "retained" if m else "awaiting_evidence",
            "previous": str(prev.nonce) if prev else None,
            "prior_state": "reused" if m else "invalidated" if prev else "new",
        }
        if m:
            info["reuse"] = m
        nxt.sql(
            "update sg_task set evidence=evidence || cast(:meta as jsonb),status=:state where "
            + CURRENT
            + " and task=:target",
            meta=encoded(info),
            state="completed" if m else "created",
            target=item.task,
        )
        if m:
            nxt.event("reuse_" + digest(m), False)
            retained(nxt, item.task, data=after)
    nxt.update("awaiting_approval", "resolved")
    nxt.lock()
    nxt.execute("checkpoint")
    nxt.event("verification_revision", False)
    return "approval"
