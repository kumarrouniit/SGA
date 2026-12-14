from pathlib import Path
from types import SimpleNamespace

import pytest

from sga.keyword_audit.decision_eval import benchmark, fixture_page
from sga.keyword_audit.decisions import DEFECT, READY, evaluate
from sga.keyword_audit.onpage import audit_pages
from sga.keyword_audit.purpose import (
    align,
    concepts,
    index_page,
    profile,
    protocol_aliases,
    query_task,
)


def fixture():
    return fixture_page(
        "guide",
        "Repair guide",
        "Learn how to replace a bicycle chain.",
        "Buy now",
        extra="<h2>Related articles</h2><p>Buy a subscription today</p>",
    )


def test_labelled():
    result = benchmark(Path("tests/fixtures/seo_decisions.json"))
    assert result["intent"]["n"] == 20 and result["intent"]["accuracy"] >= 0.85
    assert result["defect"]["labels"]["True"]["fp"] == 0
    assert result["defect"]["labels"]["True"]["tp"] >= 2


def test_cta():
    pg = fixture()
    info = profile(pg, 0)
    assert info["intent"] == "informational" and info["cta"][0]["purpose"] == [
        "transactional"
    ]
    assert "subscription" not in str(info["basis"])


@pytest.mark.parametrize(
    "q",
    [
        "साइकिल के नियम",
        "cycle ke niyam",
        "cycle rules",
        "cycle kaise chalaye",
        "how to ride a bike",
    ],
)
def test_language(q):
    assert query_task(q) == "informational"


def test_concepts():
    assert concepts("खेल के नियम") == concepts("game ke niyam") == concepts("game rules")
    assert concepts("heart doctor", {"heart doctor": "cardiologist"}) == {
        "cardiologist"
    }


def test_protocol():
    pg = fixture()
    u = str(pg.final_url)
    src = u.replace("https:", "http:")
    proof = {
        "checked": pg.fetched_at.isoformat(),
        "steps": [[src, 301, u], [u, 200, None]],
        u: [u],
    }
    assert protocol_aliases({u: pg}, proof)[src]["target"] == u
    for bad in [
        {u: []},
        {"steps": [[src, 302, u], [u, 200, None]]},
        {"steps": [[src + "?a", 301, u], [u, 200, None]]},
        {"checked": "2020-01-01"},
    ]:
        assert not protocol_aliases({u: pg}, {**proof, **bad})
    pg.canonical_declarations.append("https://elsewhere.example/")
    assert not protocol_aliases({u: pg}, proof)


def test_broken_and_timeout():
    pg = fixture_page(
        "guide",
        "Repair guide",
        "How to fix a bike",
        "Buy",
        extra='<a href="/parts/">Parts</a>',
    )
    for code, status in [("timeout", None), ("http_error", 410)]:
        fail = SimpleNamespace(
            code=code,
            http_status=status,
            url="https://guavatrees.com/parts/",
            final_url=None,
        )
        result = evaluate(
            SimpleNamespace(pages=[pg], failures=[fail]), {"records": []}, {}
        )
        assert any(x["category"] == DEFECT for x in result["actions"]) == (
            status == 410
        )


def test_safe_ready():
    pg = fixture_page(
        "guide",
        "Python guide",
        "Learn Python with this tutorial",
        "Subscribe",
        "missing title",
    )
    plan = {"records": [], "onpage": audit_pages([pg], [], {})}
    result = evaluate(SimpleNamespace(pages=[pg]), plan, {})
    assert any(
        a["category"] == READY and a["solution"] == "Python guide"
        for a in result["actions"]
    )
    pg.meta_robots = ["noindex"]
    assert not any(
        a["category"] == READY
        for a in evaluate(SimpleNamespace(pages=[pg]), plan, {})["actions"]
    )


def test_semantic_cases():
    p = fixture()
    page = index_page(p, profile(p, 0), 0, {}, set())
    market = {
        "ref": "S1",
        "language": "en",
        "confidence": "medium",
        "intent": "informational",
    }
    page["lang"] = "en"

    def decide(q, markets=None):
        return align(
            {"id": "K1", "query": q, "gsc_total": {"impressions": 2}},
            page,
            markets or [],
            {},
        )["classification"]

    assert decide("how to repair bicycle chain") == "Partial alignment"
    assert (
        decide("what is weather forecasting", [market]) == "Missing content opportunity"
    )
    assert decide("xyz") == "Insufficient evidence"
    assert decide("how to book airport transport") == "Weak alignment"
    assert decide("bicycle chain price") == "Weak alignment"
    page["complete"] = False
    assert decide("bicycle chain") == "Insufficient evidence"


def test_generic_nasal_transliteration():
    from sga.keyword_audit.purpose import skeleton

    assert skeleton("संबंध") == skeleton("samband")
    assert skeleton("कंपनी") == skeleton("kampani")


def test_protocol_deduplication():
    pg = fixture()
    u = str(pg.final_url)
    src = u.replace("https:", "http:")
    proof = {
        "checked": pg.fetched_at.isoformat(),
        "steps": [[src, 301, u], [u, 200, None]],
        u: [u],
    }
    history = {
        "rows": [
            {
                "day": "2026-12-01",
                "query": "bike",
                "page_url": url,
                "country": "us",
                "device": "mobile",
                "impressions": 10,
            }
            for url in [src, u]
        ]
    }
    result = evaluate(SimpleNamespace(pages=[pg]), {"records": []}, history, proof)
    assert result["quarantined_indices"] == [0, 1]
    assert not result["ranking_impressions"]


def test_normal_markdown_gate():
    from sga.keyword_audit.decisions import render

    pg = fixture_page(
        "guide",
        "Python guide",
        "Learn Python with this tutorial",
        "Subscribe",
        "missing title",
    )
    result = evaluate(SimpleNamespace(pages=[pg]), {"records": []}, {})
    md = "\n".join(render(result, str))
    assert READY in md and "Python guide" in md and "Verification" in md


def test_workflow_export():
    from sga.keyword_audit.strategy import build_strategy
    from sga.markdown_report import render_markdown

    pg = fixture_page(
        "guide",
        "Python guide",
        "Learn Python with this tutorial",
        "Subscribe",
        "missing title",
    )
    u = str(pg.final_url)
    history = {
        "rows": [
            {
                "day": "2026-01-01",
                "query": "python guide",
                "page_url": u,
                "clicks": 1,
                "impressions": 10,
                "average_position": 3.0,
            }
        ]
    }
    plan = build_strategy(
        {"search_console_history": history}, u, SimpleNamespace(pages=[pg])
    )
    text = render_markdown({"requested_url": u, "report": {"keyword_strategy": plan}})
    assert READY in text and "Query and landing-page evidence" in text


def test_mismatch_requires_known_task():
    pg = fixture_page(
        "pricing",
        "Ski rental pricing",
        "Compare ski rentals and prices",
        "View packages",
    )
    idx = index_page(pg, profile(pg, 0), 0, {}, set())
    record = {"id": "K1", "query": "how to ski"}
    assert align(record, idx, [], {})["classification"] == "Intent mismatch"
    assert (
        align({**record, "query": "ski"}, idx, [], {})["classification"]
        == "Partial alignment"
    )
