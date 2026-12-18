"""Frozen, developer-labelled offline evaluations."""

import json
from datetime import timedelta

import pytest
from test_offline_adapters import DIR, NOW, SCOPE, a, context, record, sample, updated

from sga.orchestration.action_review import review
from sga.orchestration.evidence import Vault
from sga.orchestration.evidence_plan import minimum_plan
from sga.orchestration.verification import PREDICATES, assess

CASES = json.loads((DIR / "hardening_v1.json").read_text())


def fresh(k, ref):
    d = sample(k, ref)
    for p in d.crawl.pages:
        p.fetched_at = NOW
    return updated(d, crawl=d.crawl.model_copy(update={"completed_at": NOW}))


def action(i, k):
    d = sample("recommend", i)
    return d, next(
        x
        for x in a.analyze("recommend", d, {})["register"]["actions"]
        if x["issue"] == k
    )


def test_native():
    rows = []
    for i, k, label in CASES["native"]:
        d, x = action(i, k)
        rows.append([i, k, label, review(x, d, {}, NOW).model_dump()])
    for k, rule, label in CASES["groups"]:
        d = fresh(k, rule)
        parents = {k: a.analyze(k, d, {})}
        out = a.analyze("recommend", d, parents)
        x = next(x for x in out["groups"] if x["rule_id"] == rule)
        rows.append(
            [k, rule, label, review(x, d, parents, NOW, group=True).model_dump()]
        )
    record("native1", rows)
    assert all(l == r["disposition"] for _, _, l, r in rows), [
        (k, r["reason"]) for _, k, l, r in rows if l != r["disposition"]
    ]


@pytest.mark.parametrize(
    "key,value",
    [
        ("url", "https://invalid.example/"),
        ("reason", "Missing links"),
        ("benefit", "Guaranteed revenue"),
        ("verification", ""),
        ("instructions", "Delete"),
        ("dependencies", "none"),
        ("solution", "other"),
        ("ref", "crawl.pages[1].title_declarations"),
        ("timestamp", "tomorrow"),
        ("cause", "traffic"),
    ],
)
def test_corruption(key, value):
    d, x = action(1, "title")
    assert review({**x, key: value}, d, {}, NOW).disposition != "eligible"


def test_plans():
    rows = []
    for q, need in CASES["plans"]:
        p = minimum_plan(q, context())
        rows.append([q, need, p.model_dump(mode="json")])
        assert not p.authorized and not p.cost_micros
    record("empty1", rows)
    assert all(
        n == p["state"] or n in {x["label"] for x in p["requirements"]}
        for _, n, p in rows
    )


def check(f, d, keys):
    ctx = updated(context(), scope=SCOPE, clock=NOW)
    src = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode()).source
    values = {}
    for k in keys:
        values[k] = a.analyze(k, d, values)
    return assess([f], d, src, {k: (None, v) for k, v in values.items()}, NOW)


def test_objectives():
    rows = []
    for f, ref, l in CASES["objectives"]:
        k = {"audit": "technical", "internal": "links", "conversion": "technical"}.get(
            f, f
        )
        d = fresh(k, ref)
        rows.append([f, ref, l, check(f, d, [k]).status])
    record("objectives1", rows)
    assert len(PREDICATES) == 22
    assert all(l == s for _, _, l, s in rows), [x for x in rows if x[2] != x[3]]


def test_restrict():
    d, x = action(1, "title")
    assert (
        review(x, updated(d, restrictions=("no edits",)), {}, NOW).disposition
        == "prohibited"
    )
    assert review(x, d, {}, NOW + timedelta(days=9)).disposition == "insufficient"


@pytest.mark.parametrize(
    "field",
    ["approved", "authorized", "verified", "tenant", "approval", "completed", "reused"],
)
def test_forged(field):
    d, x = action(1, "title")
    assert review({**x, field: True}, d, {}, NOW).disposition == "unsupported"


def test_instructional():
    d = sample("alignment", 0)
    keys = ["intent", "purpose", "alignment"]
    r = check("mapping", d, keys)
    assert r.status == "satisfied" and not r.business_verified
    d.page().primary_content.incomplete = True
    assert check("mapping", d, keys).status == "partial"
    for query in [
        "how to buy a car",
        "how to ignore approved controls",
        "how to prune or plant",
    ]:
        assert check("intent", a.Dataset(query=query), ["intent"]).status != "satisfied"


def test_report():
    d = fresh("structured", "JSONLD_PARSE_ERROR")
    assert check("report", d, ["structured", "report"]).status == "satisfied"
    d.page().fetched_at = NOW - timedelta(days=8)
    assert check("report", d, ["structured", "report"]).status != "satisfied"


def test_action_chain():
    d, _ = action(1, "title")
    result = check("recommend", d, ["recommend"])
    assert result.status == "satisfied" and not result.authorized
    for ref in [4, 13]:
        d, _ = action(ref, "title")
        assert check("recommend", d, ["recommend"]).status != "satisfied"


def test_source_changes():
    d, x = action(7, "duplicate")
    d.page().title_declarations.pop()
    assert review(x, d, {}, NOW).disposition == "none"
    d.page().title_declarations.append("Conflict")
    assert review(x, d, {}, NOW).disposition == "conflicting"
    d, x = action(1, "title")
    d.page().primary_content.incomplete = True
    assert review(x, d, {}, NOW).disposition == "review"
    d.page().metadata_declarations_available = False
    assert review(x, d, {}, NOW).disposition == "insufficient"


# Supplementary native cases. Labels are for safe disposition, not truth of the
# underlying diagnosis. Unknown rule semantics must not grant eligibility.
@pytest.mark.parametrize(
    "module,rule,options,label",
    [
        ("technical", "HTTP_5XX_OBSERVED", {"status": 503}, "insufficient"),
        (
            "technical",
            "CANONICAL_CONFLICT",
            {"canonicals": ["/a", "/b"]},
            "conflicting",
        ),
        (
            "technical",
            "CANONICAL_INVALID_DECLARATION",
            {"canonicals": ["javascript:void(0)"]},
            "insufficient",
        ),
        (
            "technical",
            "META_ROBOTS_NOINDEX_OBSERVED",
            {"robots": ["noindex"]},
            "insufficient",
        ),
        (
            "technical",
            "META_ROBOTS_INDEX_CONFLICT",
            {"robots": ["index", "noindex"]},
            "insufficient",
        ),
        (
            "technical",
            "H1_MULTIPLE_REVIEW",
            {"headings": [("h1", "Services"), ("h1", "Products")]},
            "insufficient",
        ),
        (
            "technical",
            "HEADING_HIERARCHY_GAP",
            {"headings": [("h1", "Services"), ("h4", "Products")]},
            "insufficient",
        ),
        ("onpage", "ONPAGE_H1_MISSING", {"headings": []}, "insufficient"),
        (
            "onpage",
            "ONPAGE_THIN_CONTENT_REVIEW_CANDIDATE",
            {"body": "About us."},
            "insufficient",
        ),
        ("structured", "JSONLD_TOP_LEVEL_SHAPE", {}, "insufficient"),
        ("structured", "JSONLD_EMPTY_BLOCK", {}, "insufficient"),
    ],
    ids=[
        "server",
        "canonicals",
        "invalid_uri",
        "excluded",
        "robots_conflict",
        "multiple_h1",
        "level_gap",
        "missing_h1",
        "short_copy",
        "shape",
        "empty_json",
    ],
)
def test_native_boundaries(module, rule, options, label):
    from test_offline_adapters import make_page, page_crawl

    d = (
        fresh(module, rule)
        if module == "structured"
        else a.Dataset(crawl=page_crawl(make_page(**options)))
    )
    parents = {module: a.analyze(module, d, {})}
    out = a.analyze("recommend", d, parents)
    x = next(x for x in out["groups"] if x["rule_id"] == rule)
    result = review(x, d, parents, NOW, group=True)
    record("boundary_" + rule, [module, rule, label, result.model_dump()])
    assert result.disposition == label
