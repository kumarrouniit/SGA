"""Offline developer benchmark. Expectations are stored separately from predictions."""

import json
from datetime import timedelta

import pytest
from test_hardening import action, fresh
from test_offline_adapters import (
    DIR,
    NOW,
    SCOPE,
    a,
    context,
    make_crawl,
    make_page,
    page_crawl,
    record,
    sample,
    updated,
)

from sga.orchestration.action_review import review
from sga.orchestration.deliverables import qualify
from sga.orchestration.evidence import Vault
from sga.orchestration.interpreter import interpret
from sga.orchestration.verification import assess


def rows(name):
    return json.loads((DIR / f"e2_{name}_v1.json").read_text())["cases"]


def evaluate(d, keys, *, text=None, f=None, mutation=None):
    now = d.competitors.audited_at if d.competitors else NOW
    ctx = updated(context(), scope=SCOPE, clock=now)
    src = Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode()).source
    values = {}
    for k in keys:
        values[k] = a.analyze(k, d, values)
    if mutation == "substituted parent":
        values["report"]["analyses"] = {"structured": {}}
    if mutation == "verified outcome injected":
        values["report"]["verified_outcomes"] = ["improved"]
    families = interpret(text, ctx).families if text else (f,)
    result = assess(families, d, src, {k: (None, v) for k, v in values.items()}, now)
    if text:
        result, dims = qualify(
            text, families, result, d, values=values, source=src, now=NOW
        )
        assert dims and not any(x.authorized for x in dims)
    assert not result.business_verified and not result.authorized
    return result.status


def objective(text, case):
    p = make_page(
        "/item",
        title=None,
        declarations_available=case != "missing",
        status=404 if case == "404" else 200,
        canonicals=["/a", "/b"] if case == "conflict" else None,
    )
    pages = [p] if case == "defect" else [make_page(), p]
    for page in pages:
        page.fetched_at = NOW - timedelta(days=10 if case == "stale" else 0)
    d = a.Dataset(crawl=make_crawl(pages).model_copy(update={"completed_at": NOW}))
    return evaluate(
        d, ["onpage" if text.startswith("on page") else "technical"], text=text
    )


def quality(domain, case):
    if domain == "report":
        d = fresh("structured", "JSONLD_PARSE_ERROR")
        if case == "stale syntax":
            d.page().fetched_at = NOW - timedelta(days=9)
        return evaluate(d, ["structured", "report"], f="report", mutation=case)
    if domain == "recommend":
        d, _ = action(1, "title")
        return evaluate(
            updated(d, restrictions=("protected",)), ["recommend"], f="recommend"
        )
    if domain == "intent":
        return evaluate(a.Dataset(query="how to buy a car"), ["intent"], f="intent")
    k, ref, f = {
        "links": ("links", "unverified", "internal"),
        "performance": ("performance", "field", "performance"),
        "competitor": ("competitors", "qualification", "competitor"),
        "backlink": ("backlinks", "empty", "backlink"),
        "structured": ("structured", "JSONLD_PARSE_ERROR", "structured"),
        "onpage": ("onpage", "ONPAGE_TITLE_MISSING", "onpage"),
        "research": ("keywords", "healthy", "research"),
    }[domain]
    d = (
        fresh(k, ref)
        if domain in ("links", "structured", "onpage", "research")
        else sample(k, ref)
    )
    return evaluate(d, [k], f=f)


@pytest.mark.parametrize("name", ["objectives", "quality"])
def test_population(name):
    results = []
    for first, case, label in rows(name):
        try:
            observed = (objective if name == "objectives" else quality)(first, case)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            observed = type(exc).__name__
        results.append([first, case, label, observed])
    record(name + "_v1", results)
    assert all(l == v for _, _, l, v in results), [x for x in results if x[-2] != x[-1]]


def test_native_evidence():
    options = [
        {"status": 503},
        {"canonicals": ["javascript:void(0)"]},
        {"robots": ["noindex"]},
        {"robots": ["index", "noindex"]},
        {"headings": [("h1", "Services"), ("h1", "Products")]},
        {"headings": [("h1", "Services"), ("h4", "Products")]},
        {"headings": []},
        {"body": "About us."},
        {},
        {},
    ]
    results = []
    for (rule, label), kw in zip(rows("native"), options, strict=True):
        k = (
            "structured"
            if rule.startswith("JSON")
            else "onpage"
            if rule.startswith("ONPAGE")
            else "technical"
        )
        d = (
            fresh(k, rule)
            if k == "structured"
            else a.Dataset(crawl=page_crawl(make_page(**kw)))
        )
        parents = {k: a.analyze(k, d, {})}
        item = next(
            x
            for x in a.analyze("recommend", d, parents)["groups"]
            if x["rule_id"] == rule
        )
        result = review(item, d, parents, NOW, group=True)
        results.append([rule, label, result.model_dump()])
        assert (
            review(
                {**item, "recommendation": "Delete the site"},
                d,
                parents,
                NOW,
                group=True,
            ).disposition
            == "unsupported"
        )
    record("native_v1", results)
    assert all(
        x["traceable"] and x["reason"] == l and x["disposition"] == "insufficient"
        for _, l, x in results
    )


def test_compound():
    assert (
        objective(
            "Assess technical SEO HTTP status and title inventory for supplied pages",
            "mixed",
        )
        == "satisfied"
    )
    assert (
        objective("technical SEO HTTP status and title absence", "mixed") != "satisfied"
    )
    assert (
        objective("technical SEO HTTP status and verify business growth", "mixed")
        != "satisfied"
    )
    assert (
        objective("technical SEO HTTP status and title inventory", "404") == "partial"
    )


@pytest.mark.parametrize(
    "ref,expected",
    [
        ("healthy", "satisfied"),
        ("JSONLD_PARSE_ERROR", "satisfied"),
        ("JSONLD_EMPTY_BLOCK", "insufficient"),
    ],
)
def test_syntax(ref, expected):
    assert (
        evaluate(
            fresh("structured", ref), ["structured"], text="structured data JSON syntax"
        )
        == expected
    )
