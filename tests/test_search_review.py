from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace as NS

from sga.audit_workflow import KeywordBrief
from sga.keyword_audit.enrichment import shortlist
from sga.keyword_audit.evaluation import evaluate
from sga.keyword_audit.search_review import totals, unique_history
from sga.keyword_audit.strategy import build_strategy
from sga.markdown_report import render_markdown


def test_reference_and_false_positives():
    report = evaluate(Path(__file__).parent / "fixtures")
    assert report["n"] == 80
    assert sum(v["support"] for v in report["metrics"].values()) == 80
    assert all(
        x["expected_review"] == x["flag"] and not x["confirmed_harm"]
        for x in report["url_cases"]
    )


def test_missing_zero_repeated_and_conflicting():
    a = {
        "day": "2026-01-02",
        "query": "A",
        "clicks": 0,
        "impressions": 1,
        "average_position": 2,
    }
    b = {
        **a,
        "day": "2026-01-03",
        "impressions": 9,
        "average_position": 12,
        "clicks": 3,
    }
    assert totals([])["clicks"] is None and totals([a])["clicks"] == 0
    assert (
        totals([a, b])["average_position"] == 11 and totals([a, b])["ctr_percent"] == 30
    )
    assert len(unique_history({"rows": [a, b, a]})[0]) == 2
    assert unique_history({"rows": [a, {**a, "clicks": 1}]}) == ([], 1)


def test_representatives_market_and_alignment():
    a = "https://example.org/"
    b = a + "store"
    pages = [
        NS(
            final_url=url,
            page_title="How to choose a bicycle",
            main_text="A bicycle travel guide",
            headings=[],
            heading_elements=[],
            http_status=200,
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        for url in [a, b]
    ]
    row = {
        "query": "road bicycle",
        "day": "2026-01-01",
        "page_url": a,
        "clicks": 1,
        "impressions": 8,
        "average_position": 6,
        "country": "ind",
        "device": "MOBILE",
    }
    history = {
        "rows": [
            row,
            row,
            {**row, "page_url": b},
            {**row, "device": "DESKTOP", "impressions": 300},
            {**row, "country": "gbr", "impressions": 1000},
            {**row, "query": "city bicycle"},
        ]
    }
    snap = {
        "query": "road bicycle",
        "device": "mobile",
        "market": "2356",
        "language": "en",
        "date": "2026-01-01T00:00:00Z",
        "source": "fixture",
        "results": [
            {
                "url": f"https://{name}.example.org",
                "content_excerpt": "Buy road bicycles",
                "content_reference": "product copy",
            }
            for name in ["one", "two"]
        ],
    }
    brief = KeywordBrief(
        selection={
            "market": 2356,
            "language": "en",
            "country": "ind",
            "device": "mobile",
        },
        snapshots=[snap],
    ).model_dump(mode="json")
    p = build_strategy({"search_console_history": history}, a, NS(pages=pages), brief)
    signal = p["query_intents"]["road bicycle"]
    assert (
        signal["intent"] == "unknown"
        and signal["markets"][0]["intent"] == "transactional"
    )
    assert p["quality"]["excluded_rows"] == 1
    picks = p["representatives"]
    assert len(picks) == 2
    cached = next(r for r in picks if r["cached"])
    assert cached["metrics"]["impressions"] == 16 and len(cached["ids"]) == 2
    assert len(shortlist(p, 2356, "en", "mobile", {})["requests"]) == 1
    assert len(shortlist(p, 2356, "hi", "mobile", {})["requests"]) == 0
    assert "Representative searches" in render_markdown(
        {"report": {"keyword_strategy": p}}
    )


def test_scoped_review_requires_evidence_and_blocks_metrics():
    import json

    import pytest

    from sga.config import Settings
    from sga.keyword_audit.enrichment import scoped_quote, validate_interpretation

    snapshot = {
        "query": "winter tires",
        "market": "2124",
        "device": "mobile",
        "language": "en",
        "results": [{"title": "Compare snow tires"}, {"title": "Winter tire reviews"}],
    }
    quote = scoped_quote(snapshot, Settings(_env_file=None))
    review = {
        "intent": "commercial",
        "confidence": "low",
        "rationale": "Results compare tire options and review products.",
        "refs": ["R1", "R2"],
    }
    assert (
        validate_interpretation(quote, json.dumps(review))["citations"]["R2"][0]
        == "Winter tire reviews"
    )
    for invalid in [
        {"refs": ["R1", "R9"]},
        {"refs": ["R1", "R1"]},
        {"confidence": "insufficient"},
        {"rationale": "CTR will rise 10%"},
        {"recommendation": "Change the page"},
    ]:
        with pytest.raises(ValueError):
            validate_interpretation(quote, json.dumps({**review, **invalid}))


def test_frozen_market_comparison():
    import pytest

    from sga.keyword_audit.comparison import compare_selection

    scope = {"market": 2356, "device": "mobile", "language": "hi", "query": "किताब"}
    info = {"markets": [], "intent": "unknown", "confidence": "insufficient"}
    before = {"query_intents": {"किताब": info}, "representatives": [scope]}
    market = {**scope, "ref": "S1", "intent": "mixed", "confidence": "low"}
    snap = {
        **scope,
        "domain_votes": {"transactional": 1, "informational": 1},
        "source": "fixture",
        "date": "2026-01-01",
        "results": [{"url": "https://a.example"}, {"url": "https://b.example"}],
    }
    after = {"query_intents": {"किताब": {**info, "markets": [market]}}, "serp": [snap]}
    pair = compare_selection(before, after)[0]
    assert pair["label_changed"] and pair["confidence_changed"]
    assert info["intent"] == "unknown"
    market["language"] = "en"
    assert not compare_selection(before, after)[0]["label_changed"]
    market["language"] = "hi"
    snap["device"] = "desktop"
    with pytest.raises(ValueError, match="scope mismatch"):
        compare_selection(before, after)
