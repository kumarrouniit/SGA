"""Synthetic Phase 1 cases and disposable workflow measurements."""

import json
import resource
import time
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import event
from test_boundary_h1 import ACT, NOW, PG, REV, SCOPE, a, b, create, fixture, message
from test_offline_graph import db, record  # noqa: F401
from test_technical_audit import make_crawl, make_page

from sga.crawler.schemas import (
    CrawlFailure,
    PageFetchAttempt,
    RedirectEvidence,
    RobotsPolicyEvidence,
)
from sga.orchestration import investigation as inv
from sga.orchestration import offline, verification_ledger

ROOT = "https://guavatrees.com/"
ALLOW = "User-agent: *\nDisallow: /\nUser-agent: Googlebot\nAllow: /\nSitemap: https://guavatrees.com/map.xml"


def page(path="/", **kw):
    p = make_page(path, **kw)
    p.fetched_at = NOW - timedelta(hours=1)
    p.indexability_declarations_complete = True
    return p


def capture(*pages, policy=ALLOW):
    crawl = make_crawl(list(pages))
    crawl.completed_at = NOW
    if policy is not None:
        crawl.robots_evidence = [
            RobotsPolicyEvidence(
                url=ROOT + "robots.txt",
                final_url=ROOT + "robots.txt",
                http_status=200,
                user_agent="fixture",
                content=policy,
                captured_at=NOW,
            )
        ]
    return crawl


def rows(crawl):
    inv.validate(crawl, SCOPE, NOW)
    result = tuple(inv.observations(crawl, NOW))
    inv.verify(crawl, result, a.analyze("technical", a.Dataset(crawl=crawl), {}), NOW)
    return result


@PG
@pytest.mark.parametrize("partial", [False, True])
def test_workflow(db, partial, monkeypatch):  # noqa: F811
    b.bootstrap(db)
    app, q, _ = fixture(db, uuid4().int >> 64)
    crawl = (
        capture(page(canonicals=["/old"]), page("/old", status=410))
        if not partial
        else capture(page(canonicals=["/lost"]))
    )
    payload = (
        a.Dataset(crawl=crawl).model_dump_json(exclude_computed_fields=True).encode()
    )
    h = sha256(payload).hexdigest()
    permit = next(iter(app.permits.values()))
    app.permits = {h: permit.model_copy(update={"checksum": h})}
    q = q.model_copy(update={"objective": inv.OBJECTIVE, "inventory": (h,)})
    data = (payload,)
    assert create(app, q, data, property=str(uuid4())).error == "forbidden_scope"
    assert create(app, q, data, key=str(uuid4())).error == "invalid_evidence"
    assert create(app, q, data, authorized=True).error
    metrics = {}

    def wrap(module, name):
        fn = getattr(module, name)

        def timed(*args, **kwargs):
            start = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                metrics.setdefault(
                    module.__name__.split(".")[-1] + "." + name, []
                ).append(round((time.perf_counter() - start) * 1000, 3))

        monkeypatch.setattr(module, name, timed)

    for m, k in [
        (offline, "register"),
        (inv, "render"),
        (verification_ledger, "verify"),
        (inv, "verify"),
    ]:
        wrap(m, k)
    sql = []

    def counted(cx, cursor, statement, *args):
        sql.append(statement.split()[0])

    event.listen(db, "before_cursor_execute", counted)
    start = time.perf_counter()
    try:
        r = create(app, q, data)
        assert r.binding, r.error
        assert create(app, q, data).binding == r.binding
        r = app.request(ACT, message(r, "advance"))
        assert r.error == "approval_required", r.error
        assert app.request(ACT, message(r, "grant")).error
        r = app.request(REV, message(r, "grant"))
        assert not r.error, r.error
        r = app.request(ACT, message(r, "advance"))
        assert r.state and r.state.execution_completed, (r.error, r.disposition)
        result = app.request(ACT, message(r, "result"))
        doc = result.investigation
        assert doc, (result.error, result.disposition)
        assert result.state.objective_satisfied is not partial
        assert doc.findings[0].target == (
            "unobserved" if partial else "cross / explicitly non-indexable / 410"
        )
        assert doc.investigation.workflow == r.binding.workflow
        assert doc.investigation.artifact in result.state.artifacts
        assert all(x.ref in doc.markdown for x in doc.findings)
        assert doc.markdown.count("## ") == 15
        assert all(x.approval_required for x in doc.reviews)
        assert (
            not result.authorized
            and not result.dispatchable
            and result.state.transitions <= 128
        )
        duration = time.perf_counter() - start
        record(
            "p1_" + str(partial),
            {
                "sql": len(sql),
                "seconds": duration,
                "transitions": result.state.transitions,
                "rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "metrics": metrics,
                "report": doc.markdown,
            },
        )
        assert app.request(ACT, message(r, "result")).investigation == doc
    finally:
        event.remove(db, "before_cursor_execute", counted)


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        (ALLOW, "allow"),
        ("User-agent: *\nDisallow: /private", "disallow"),
        (None, "unknown"),
        ("Disallow: /", "invalid"),
    ],
)
def test_access(policy, expected):
    x = rows(capture(page("/private"), policy=policy))[0]
    assert x.access == expected
    assert x.indexability == {
        "allow": "technically indexable",
        "disallow": "potentially restricted",
    }.get(expected, "insufficient")
    assert "noindex" not in x.directives
    assert x.sitemaps == int(expected == "allow")


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("googlebot: noindex", "explicitly non-indexable"),
        ("other: noindex", "technically indexable"),
        ("index, noindex", "conflicting"),
    ],
)
def test_directives(header, expected):
    p = page()
    p.x_robots_tags = [header]
    assert rows(capture(p))[0].indexability == expected


def hop(a, b, status):
    return RedirectEvidence(source_url=a, destination_url=b, status_code=status)


def test_chain():
    start = ROOT.replace("https", "http")
    chain = [
        hop(start, ROOT, 301),
        hop(ROOT, ROOT + "b", 302),
        hop(ROOT + "b", ROOT + "c", 307),
        hop(ROOT + "c", ROOT + "d", 308),
    ]
    p = page("/d", requested_url=start, redirects=chain)
    x, y = rows(capture(p, page("/source", canonicals=["/b"])))
    assert len(x.chain) == 4 and x.indexability == "technically indexable"
    assert y.target.startswith("redirect via pages[0]") and y.basis == "unresolved"
    p.redirects = chain[:1]
    assert rows(capture(p))[0].limitation == "destination missing"
    p.redirects = [hop(start, start, 301)]
    assert rows(capture(p))[0].limitation == "loop"


@pytest.mark.parametrize("status", [404, 410, 503])
def test_error(status):
    x, y = rows(
        capture(page("/a", canonicals=["../gone"]), page("/gone", status=status))
    )
    assert x.target.endswith(str(status)) and y.response == str(status)
    assert x.declared == (ROOT + "gone",) and y.ref in x.evidence
    assert (x.severity == "high") == (status != 503)


@pytest.mark.parametrize(
    ("kind", "stage"),
    [
        ("ConnectError", None),
        ("ConnectTimeout", None),
        ("ReadTimeout", "http11.send_request_headers"),
        ("ReadTimeout", "http11.receive_response_headers"),
    ],
)
def test_transport(kind, stage):
    crawl = capture(page(canonicals=["/lost"]))
    crawl.failures = [
        CrawlFailure(
            url=ROOT + "lost",
            code="timeout" if "Timeout" in kind else "request_failed",
            message="fixture",
            http_status=404,
        )
    ]
    crawl.page_attempts = [
        PageFetchAttempt(
            url=ROOT + "lost",
            retry_count=0,
            exception_type=kind,
            last_completed_stage=stage,
        )
    ]
    x, y = rows(crawl)
    assert (
        "404" not in x.target
        and y.indexability == "insufficient"
        and kind in y.chain[0]
    )
    assert not stage or stage in y.chain[0]


def test_canonicals():
    p = page(canonicals=["/", "/other"])
    assert rows(capture(p))[0].condition == "conflicting declarations"
    p.canonical_declarations = ["/", "/"]
    assert rows(capture(p))[0].condition == "duplicate canonical"
    p.canonical_declarations = ["/other"]
    assert (
        rows(capture(p, page("/other", robots=["noindex"])))[0].target
        == "cross / explicitly non-indexable / 200"
    )
    p.canonical_link_headers = ['</>; rel="canonical"']
    assert rows(capture(p))[0].target == "conflict"


def test_incomplete():
    p = page()
    p.indexability_declarations_complete = False
    assert rows(capture(p))[0].basis == "unresolved"
    p.fetched_at = NOW - timedelta(days=8)
    assert rows(capture(p))[0].limitation == "stale"
    p = page()
    crawl = capture(p)
    crawl.robots_evidence[0].captured_at = NOW - timedelta(days=10)
    assert rows(crawl)[0].access == "stale"
    assert rows(capture(p, page(status=410)))[0].indexability == "conflicting"


@pytest.mark.parametrize(
    "url",
    [
        "//example.invalid/",
        "https://example.invalid/",
        "https://user@guavatrees.com/",
        "file:///x",
        "https://guavatrees.com/a b",
    ],
)
def test_scope(url):
    crawl = capture(page())
    crawl.requested_url = url
    with pytest.raises(ValueError):
        inv.validate(crawl, SCOPE, NOW)


def test_claim_guard():
    crawl = capture(page(robots=["noindex"]))
    x = rows(crawl)[0]
    native = a.analyze("technical", a.Dataset(crawl=crawl), {})
    for change in (
        {"indexability": "technically indexable"},
        {"response": "404"},
        {"declared": ("https://example.invalid/",)},
    ):
        with pytest.raises(ValueError):
            inv.verify(crawl, [x.model_copy(update=change)], native, NOW)
    with pytest.raises(ValueError):
        inv.Finding.model_validate(
            x.model_dump() | {"selected": "Google", "revenue": 1}
        )


HOLDOUT = Path(__file__).with_name("investigation_holdout.json").read_bytes()
assert (
    sha256(HOLDOUT).hexdigest()
    == "6d2e4325b84b51ba8291329c19bd7f3cb80d930bf0319429d0562fb19d48043a"
)


@pytest.mark.parametrize("case", json.loads(HOLDOUT))
def test_holdout(case):
    policy, status, canonical, rules, expected, target = case
    x = rows(
        capture(
            page("/store/", status=status, robots=rules, canonicals=[canonical]),
            policy="User-agent: *\n" + policy + ": /store/",
        )
    )[0]
    assert x.indexability == expected and x.target.startswith(target)


def test_scoped_sources():
    crawl = capture(page())
    crawl.robots_evidence[0].url = "https://example.invalid/robots.txt"
    with pytest.raises(ValueError):
        inv.validate(crawl, SCOPE, NOW)
    crawl = capture(page())
    crawl.robots_evidence[0].http_status = 503
    assert rows(crawl)[0].access == "unavailable"
    p = page(robots=["noindex nofollow"])
    assert rows(capture(p))[0].indexability == "explicitly non-indexable"
    p = page()
    p.x_robots_tags = ["unavailable_after: 12 Dec 2026 00:00:00 GMT"]
    assert rows(capture(p))[0].basis == "unresolved"


def test_priorities():
    result = rows(
        capture(page(canonicals=["/unknown"]), page("/gone", status=404), page("/ok"))
    )
    reviews = tuple(inv.recommendations(result))
    assert [(a.finding, a.priority) for a in reviews] == [
        ("pages[1]", 1),
        ("pages[0]", 2),
    ]
    for review in reviews:
        x = next(x for x in result if x.ref == review.finding)
        assert review.dependencies == x.evidence and review.reason == x.rationale
        assert (
            review.approval_required
            and review.disposition == "manual_review"
            and review.verification
        )
