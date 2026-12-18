"""E.3 frozen offline closure cases. No independent professional labels."""

import json
from datetime import timedelta
from types import MappingProxyType
from uuid import uuid4

from test_offline_graph import bundle
from test_sufficiency import (
    DIR,
    NOW,
    SCOPE,
    Vault,
    a,
    action,
    context,
    evaluate,
    fresh,
    make_page,
    objective,
    page_crawl,
    quality,
    record,
    review,
    updated,
)

from sga.orchestration.contracts import Interval
from sga.orchestration.report_review import sections

CASES = json.loads((DIR / "e3_closure_v1.json").read_text())


def vault(d):
    ctx = updated(context(), scope=SCOPE, clock=NOW)
    return ctx, Vault(ctx, d.model_dump_json(exclude_computed_fields=True).encode())


def predict(q, case):
    if q == "query":
        return evaluate(a.Dataset(query=case), ["intent"], f="intent")
    if q == "alignment":
        d = bundle(1)
        d.page().primary_content.incomplete = True
        return evaluate(d, ["intent", "purpose", "alignment"], text="map keyword")
    if q in ("links", "competitor", "backlink", "syntax"):
        return quality("structured" if q == "syntax" else q, case)
    if q == "report":
        d = fresh("structured", "JSONLD_PARSE_ERROR")
        parents = {"structured": a.analyze("structured", d, {})}
        x = a.analyze("report", d, parents)
        x["narrative"] = "Guaranteed conversion recovery"
        return (
            "satisfied"
            if all(sections(x, parents, d, vault(d)[1].source, NOW).values())
            else "insufficient"
        )
    if q == "recommend":
        return native("owner").disposition
    if case in ("mixed", "missing", "conflict", "404"):
        return objective(q, case)
    page = make_page(
        "/garden",
        status=410 if case == "410" else 200,
        canonicals=["/a", "/b"] if case == "canonical" else None,
        title="Garden lighting options",
    )
    d = a.Dataset(crawl=page_crawl(page))
    if case == "aged":
        page.fetched_at = NOW - timedelta(days=12)
    return evaluate(d, ["onpage" if q.startswith("on page") else "technical"], text=q)


def native(case):
    d, x = action(int(case[8:]) if case.startswith("withheld") else 1, "title")
    x.update(
        {
            "url": {"url": "https://elsewhere.example/"},
            "ref": {"ref": "crawl.pages[3].title_declarations"},
            "solution": {"solution": "Buy more ads"},
            "promise": {"benefit": "Will double rankings"},
            "owner": {"owner": ""},
            "forged": {"observed": dict(x["observed"], authorized=True)},
        }.get(case, {})
    )
    if case == "restriction":
        d = updated(d, restrictions=("no changes",))
    return review(x, d, {}, NOW + timedelta(days=9 if case == "stale" else 0))


def test_objectives():
    rows = []
    for split in ("development", "review"):
        for q, case, label in CASES[split]:
            rows.append([split, q, case, label, predict(q, case)])
    record("closure_labels", rows)
    assert not [r for r in rows if r[-1] == "satisfied" and r[-2] != "satisfied"]
    assert all(r[-1] == r[-2] for r in rows if r[0] == "development")


def test_actions():
    rows = {case: native(case).model_dump() for case in CASES["actions"]}
    record("closure_actions", rows)
    assert {k: x["disposition"] for k, x in rows.items()} == CASES["actions"]


def test_reports():
    d = fresh("structured", "JSONLD_PARSE_ERROR")
    parents = {"structured": a.analyze("structured", d, {})}
    src = vault(d)[1].source
    rows = {}
    for case in CASES["reports"]:
        x = a.analyze("report", d, parents)
        s = x["summary"]
        g = s["actions"][0]
        if case == "metric":
            s["performance_metrics"] = [{"rank": 1}]
        if case == "outcome":
            x["verified_outcomes"] = ["Traffic doubled"]
        if case == "scope":
            x["limitations"] = ["Entire site verified"]
        if case == "proportion":
            s["success_rate"] = 1
        if case == "total":
            s["raw_finding_count"] += 1
        if case == "url":
            g["affected_urls"] = ["https://other.example/"]
        if case == "reference":
            x["analyses"]["structured"]["findings"][0]["evidence_refs"] = []
        if case == "remedy":
            g["recommendation"] = "Remove page"
        if case == "period":
            s["date_range"] = "last month"
        if case == "coverage":
            s["pages_collected"] += 1
        rows[case] = sections(x, parents, d, src, NOW)
    record("closure_reports", rows)
    assert {k: all(x.values()) for k, x in rows.items()} == CASES["reports"]


def test_recovery():
    ctx, v = vault(fresh("structured", "JSONLD_PARSE_ERROR"))
    src = v.source
    late = NOW + timedelta(days=5)
    window = Interval(start=NOW - timedelta(hours=2), end=NOW + timedelta(hours=1))
    results = [
        v.recover(src, ctx, NOW),
        v.recover(src, updated(ctx, scope=updated(ctx.scope, property=uuid4())), NOW),
        v.recover(src, ctx, NOW, superseded=True),
        v.recover(src, ctx, late),
        v.recover(src, ctx, late, window=window),
    ]
    v._payloads = MappingProxyType({src.id: b"{}"})
    results.append(v.recover(src, ctx, NOW))
    v._payloads = MappingProxyType({})
    results.append(v.recover(src, ctx, NOW))
    record("closure_recovery", [x.model_dump() for x in results])
    assert [x.reason for x in results] == [
        "payload_available",
        "invalid_scope",
        "superseded",
        "expired",
        "historical_pages",
        "digest_mismatch",
        "missing_payload",
    ]
    assert not any(x.authorized for x in results)
