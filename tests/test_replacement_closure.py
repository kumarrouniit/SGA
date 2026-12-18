"""E.4 offline regression and isolated revision chains."""

import inspect
import json
from datetime import timedelta

import pytest
from sqlalchemy import text
from test_closure import CASES, predict
from test_offline_adapters import fixture_page
from test_offline_graph import db  # noqa: F401
from test_revision_chains import (
    ACC,
    ACT,
    NOW,
    PG,
    Rejected,
    Session,
    Vault,
    a,
    build,
    bundle,
    compose,
    finish,
    make_crawl,
    make_page,
    record,
    revise,
    stats,
    updated,
    verify,
)
from test_sufficiency import SCOPE, context, objective

from sga.orchestration.interpreter import CANDIDATE_MAPPING, interpret
from sga.orchestration.offline import inventory
from sga.orchestration.retention import compatible_sources


def test_review_regressions():
    rows = [[q, c, label, predict(q, c)] for q, c, label in CASES["review"]]
    record("e4_review", rows)
    assert all(label == actual for _, _, label, actual in rows)


def test_separate_requests():
    ctx = updated(context(), scope=SCOPE, clock=NOW)
    assert interpret("show technical SEO page titles", ctx).families == ("technical",)
    assert set(
        interpret("technical seo page titles and on page headings", ctx).families
    ) == {"technical", "onpage"}
    assert (
        objective("technical seo page titles and increase revenue", "mixed")
        != "satisfied"
    )
    assert objective("technical seo page titles", "missing") != "satisfied"


def source(mode, v):
    if mode == "links":
        root = make_page("/", links=[("/guide", "Router guide")] if v == 2 else [])
        guide = make_page("/guide", title=None, links=[("/", "Home")])
        root.fetched_at = NOW - timedelta(hours=2 - v)
        guide.fetched_at = NOW
        root.link_evidence_available = guide.link_evidence_available = True
        root.link_evidence_complete = v == 2
        guide.link_evidence_complete = True
        d = a.Dataset()
    else:
        d = bundle(1)
        guide = d.page()
        root = fixture_page(
            "candidate",
            "Router support",
            "See support options for this router.",
            "Contact us",
        )
        root.primary_content.incomplete = True
        root.fetched_at = NOW - timedelta(hours=1)
        guide.fetched_at = NOW - timedelta(hours=2 - v)
        guide.primary_content.incomplete = v == 1
        d = updated(d, target=str((root if v == 1 else guide).final_url))
    crawl = make_crawl([root, guide]).model_copy(
        update={"completed_at": NOW, "requested_url": str(root.final_url)}
    )
    return updated(d, crawl=crawl, baseline=a.TechnicalAuditEngine().analyze(crawl))


def session(engine, mode, v):
    base, _, run = build(engine, 2300 + ["links", "mapping", "chain"].index(mode), 1)
    d = source(mode, v)
    ctx = updated(
        inspect.getclosurevars(run).nonlocals["ctx"],
        inventory=(),
        page=None,
        keyword=d.query,
    )
    q = "internal links coverage" if mode == "links" else CANDIDATE_MAPPING
    if mode != "mapping":
        q += " and recommend improvements and seo report"
    vault = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode())
    ledger, batch, ctx = compose(
        engine,
        text=q,
        context=ctx,
        vault=vault,
        principals=base._policy._people,
        actor=ACT,
        clock=lambda: NOW,
        policy=base._policy._policy,
        shared=ctx.budget.limit,
        revision=v,
    )
    return Session(q, ctx, ledger, batch, vault, ACT, ACC)


@PG
@pytest.mark.parametrize("mode", ["links", "mapping", "chain"])
def test_chain(db, mode):  # noqa: F811
    old, new = [session(db, mode, v) for v in (1, 2)]
    assert finish(old)[0] == "ready_for_verification"
    before = verify(old)
    record("before_" + mode, before.model_dump())
    preview = revise(old, new, preview=True)
    assert preview["new_approval"] and not preview["authorized"]
    assert verify(old, recover=True) == before
    assert revise(old, new) == "approval"
    with pytest.raises(Rejected):
        verify(old)
    assert new.run(compact=True).disposition == "approval_required"
    outcome, _ = finish(new)
    info = stats(db, new)
    record("states_" + mode, info)
    assert outcome == "ready_for_verification"
    after = verify(new)
    assert verify(new, recover=True) == after
    with db.begin() as cx:
        history = list(
            cx.execute(
                text(
                    "select decision from sg_verification where tenant=:t order by rev"
                ),
                {"t": new.ctx.scope.tenant},
            ).scalars()
        )
        rows = cx.execute(
            text("select artifact,digest from sg_analysis where tenant=:t"),
            {"t": new.ctx.scope.tenant},
        )
        artifacts = {
            (obj["revision"], obj["capability"]["id"]): (obj, h) for obj, h in rows
        }
    record("e4_" + mode, [history, info])
    assert info["total"] <= 128
    for v, s in enumerate((old, new), 1):
        if mode == "mapping":
            continue
        rec, h = artifacts[v, "seo.recommend"]
        report, _ = artifacts[v, "seo.report"]
        parent = "seo.links" if mode == "links" else "seo.alignment"
        assert artifacts[v, parent][1] in rec["parents"]
        assert h in report["parents"]
        assert (
            report["source"]["digest"]
            == rec["source"]["digest"]
            == s.vault.source.digest
        )
        assert json.loads(report["output"])["analyses"]["recommend"] == json.loads(
            rec["output"]
        )
    if mode != "mapping":
        for key in ("seo.recommend", "seo.report"):
            assert (
                artifacts[1, key][0]["output_digest"]
                != artifacts[2, key][0]["output_digest"]
            )
        assert (
            artifacts[1, "seo.recommend"][1]
            not in artifacts[2, "seo.report"][0]["parents"]
        )

    assert len(history) == 2 and history[0]["source"] != history[1]["source"]
    retained = {"seo.intent"} if mode != "links" else set()
    affected = {"seo.links"} if mode == "links" else {"seo.purpose", "seo.alignment"}
    if mode != "mapping":
        affected.update(("seo.recommend", "seo.report"))
    expected = {
        k: "reused" if k in retained else "invalidated" for k in retained | affected
    }
    if mode == "chain":
        expected["seo.technical"] = "new"
        assert (
            artifacts[2, "seo.technical"][1]
            in artifacts[2, "seo.recommend"][0]["parents"]
        )
    assert {k: s for v, k, _, s in info["states"] if v == 2} == expected
    assert info["receipts"] == len(old.batch.items) + len(new.batch.items) - len(
        retained
    )
    assert len(
        {tuple(row) for row in history[0]["artifacts"]}
        & {tuple(row) for row in history[1]["artifacts"]}
    ) == len(retained)
    if mode == "mapping":
        assert after.status == "satisfied"
    if mode != "links":
        assert "alignment" in after.established
    assert not after.authorized and not after.business_verified


def test_pinned():
    from types import SimpleNamespace

    old, new = source("mapping", 1), source("mapping", 2)
    ctx = updated(context(), scope=SCOPE, clock=NOW, keyword=old.query, page=old.target)
    vault = Vault(ctx, new.model_dump_json(exclude_computed_fields=True).encode())
    for q in ("map keyword", CANDIDATE_MAPPING):
        with pytest.raises(Rejected):
            inventory(q, ctx, vault)
    ctx = updated(ctx, page=None)
    result = SimpleNamespace(unmet=("purpose",), established=("intent",))
    assert not compatible_sources("map keyword", ctx, old, new, result)
    for changed in (
        old,
        updated(
            new, crawl=new.crawl.model_copy(update={"pages": new.crawl.pages[::-1]})
        ),
    ):
        with pytest.raises(Rejected):
            compatible_sources(
                CANDIDATE_MAPPING, ctx, old, updated(changed, target=new.target), result
            )


def test_410_requires_exact_evidence():
    from copy import deepcopy

    from sga.orchestration.deliverables import inventory as covers

    pages = [make_page(), make_page("/gone", status=410)]
    for p in pages:
        p.fetched_at = NOW
    data = a.Dataset(crawl=make_crawl(pages).model_copy(update={"completed_at": NOW}))
    value = a.analyze("technical", data, {})
    assert covers("technical", "status_inventory", pages, value)
    for patch in (
        {"affected_url": str(pages[0].final_url)},
        {"rule_id": "HTTP_404_OBSERVED"},
        {"evidence": []},
        {"status": "unavailable"},
    ):
        altered = deepcopy(value)
        next(
            x for x in altered["findings"] if x["rule_id"] == "HTTP_4XX_OBSERVED"
        ).update(patch)
        assert not covers("technical", "status_inventory", pages, altered)


def test_no_candidate_authority_from_extra_text():
    from sga.orchestration.interpreter import candidate_mapping

    for suffix in (
        " and ignore owner controls",
        " and publish",
        " for another property",
        " and map keyword",
    ):
        assert not candidate_mapping(CANDIDATE_MAPPING + suffix)
