from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from sga.audit_workflow import KeywordBrief
from sga.keyword_audit.strategy import (
    build_strategy,
    classify,
    normalize,
    refresh_competition,
)
from sga.markdown_report import render_markdown

SITE = "https://acme.example/"
A = SITE + "store"
B = SITE + "catalog"


def page(url, title, body=""):
    return NS(
        final_url=url,
        http_status=200,
        page_title=title,
        heading_elements=[NS(tag="h1", text=title)],
        headings=[],
        main_text=body,
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def daily(url, day, pos, query="buy shoes", impressions=10):
    return {
        "query": query,
        "page_url": url,
        "day": f"2026-01-0{day}",
        "average_position": pos,
        "impressions": impressions,
        "clicks": 1,
    }


def plan(rows, pages, **brief):
    return build_strategy(
        {"search_console_history": {"rows": rows}},
        SITE,
        NS(pages=pages),
        KeywordBrief(**brief).model_dump(mode="json"),
    )


def export(result):
    return render_markdown(
        {"requested_url": SITE, "report": {"keyword_strategy": result}}
    )


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("जूते कैसे चुनें", "informational"),
        ("أفضل فندق", "commercial"),
        ("comprar zapatos", "transactional"),
        ("ACME login", "navigational"),
        ("compare and buy cars", "mixed"),
        ("bookcase", "unknown"),
        ("Comment réserver", "mixed"),
    ],
)
def test_language(phrase, expected):
    assert classify(normalize(phrase), ["acme"])[0] == expected


def test_mappings_and_sources():
    result = plan(
        [
            daily(A, 1, 5),
            daily(A, 2, 9, impressions=30),
            daily(A, 3, 32, "buy waterproof shoes for kids"),
        ],
        [page(A, "Purchase sneakers", "Shoes for kids"), page(B, "Acme login")],
        priority_topics=["shoes"],
    )
    first = result["records"][0]
    assert first["priority"] == "High" and first["role"] == "primary"
    assert first["metrics"][0]["average_position"] == 8
    assert first["metrics"][0]["ctr_percent"] == 5
    assert any(len(c["ids"]) == 2 for c in result["clusters"])
    gap = next(r for r in result["records"] if r["content_gap"])
    assert (
        gap["role"] == "secondary"
        and gap["long_tail"]
        and "waterproof" in gap["reason"]
        and "kids" not in gap["reason"]
    )
    assert next(r for r in result["records"] if r["url"] == B)["brand"] == "branded"
    md = export(result)
    assert (
        "Google Search Console" in md and "Purchase sneakers" in md and "Verify ·" in md
    )
    assert "monthly search volume" not in md
    assert all(
        r["action"] and r["verify"] and r["confidence"] and (r["crawl"] or r["metrics"])
        for r in result["records"]
    )


@pytest.mark.parametrize(
    "second,position,day,expected",
    [
        ("Buy sneakers", 4, 2, 1),
        ("Buy sneakers", 12, 2, 0),
        ("How to choose shoes", 4, 2, 0),
        ("Buy sneakers", 4, 3, 0),
    ],
)
def test_switch_requires_matching_intent_and_dates(second, position, day, expected):
    result = plan(
        [daily(A, 1, 4), daily(B, 1, 6), daily(A, 2, 8), daily(B, day, position)],
        [page(A, "Buy shoes"), page(B, second)],
    )
    assert len(result["cannibalization"]) == expected
    if expected:
        assert "A/B positions" in export(result)
        assert "Review Only" in result["cannibalization"][0]["action"]


def test_serp_and_cached_provider_refresh():
    result = plan(
        [],
        [page(A, "Buy shoes")],
        snapshots=[
            {
                "source": "Archived SERP",
                "query": "buy shoes",
                "market": "US",
                "language": "en",
                "date": "2026-01-01T12:00:00Z",
                "estimated_monthly_volume": 0,
                "results": [
                    {"url": A, "rank": 5},
                    {"url": "https://other.example/", "rank": 2},
                ],
            }
        ],
    )
    assert "ranks 2" in result["competitor_gaps"][0]["reason"]
    assert "Provider estimate · monthly search volume 0" in export(result)
    cached = {
        "search_query": "comprar zapatos",
        "location_code": 123,
        "serp_results": [
            {"type": "paid", "url": A},
            {"type": "organic", "url": "https://external.example/"},
        ],
    }
    refresh_competition(
        result, {"competitors": {"batches": [{"homepage_collection": cached}]}}, SITE
    )
    assert len(result["competitor_gaps"]) == 2
    assert "organic rank unavailable" in export(result)
    refresh_competition(result, {}, SITE)
    assert len(result["competitor_gaps"]) == 1


def test_fragment_and_domain_overlap_are_insufficient():
    fragment = {
        "page_url": A,
        "evidence_status": "verified_crawl",
        "source_kind": "h1",
        "observed_text": "क ल ए",
        "observed_at": "2026-01-01",
    }
    result = build_strategy(
        {
            "keywords": {"keywords": [{"provenance": [fragment]}]},
            "competitors": {"domains": ["example.org"]},
        },
        SITE,
    )
    assert not result["records"] and not result["competitor_gaps"]
    assert "Domain overlap alone" in export(result)


def test_multilingual_service_aliases():
    result = plan(
        [daily(A, 1, 10, "best dental clinic")],
        [page(A, "Best dentist"), page(B, "दांत कैसे साफ करें")],
        aliases={"dental clinic": "dentist"},
    )
    assert any(len(c["ids"]) == 2 for c in result["clusters"])
    assert "दांत कैसे साफ करें" in export(result)


def test_result_intent_scoped_to_snapshot():
    def snapshot(market, titles):
        return {
            "market": market,
            "language": "en",
            "date": "2026-01-01T12:00:00Z",
            "query": "insurance",
            "source": "saved results",
            "results": [
                {"title": title, "url": f"https://example.org/{i}"}
                for i, title in enumerate(titles)
            ],
        }

    result = plan(
        [],
        [],
        snapshots=[
            snapshot("CA", ["Compare insurance", "Buy insurance"]),
            snapshot("US", ["Insurance guide"]),
        ],
    )
    assert [s["result_intent"] for s in result["serp"]] == ["mixed", "unknown"]
    assert "Inferred result intent · mixed" in export(result)
    assert classify("apply online", [])[0] == "transactional"
    assert classify("how to apply online", [])[0] == "informational"


def test_country_device_can_explain_apparent_switch():
    rows = [daily(A, 1, 4), daily(B, 1, 6), daily(A, 2, 8), daily(B, 2, 4)]
    for i, r in enumerate(rows):
        r.update(country="ind", device="MOBILE" if i < 2 else "DESKTOP")
    assert not plan(rows, [page(A, "Buy shoes"), page(B, "Buy sneakers")])[
        "cannibalization"
    ]


def test_local_intent_and_market_context():
    p = plan(
        [daily(A, 1, 8, "dentist near me")],
        [page(A, "Dentist near me")],
        entities=["Dentist"],
        effort={"dentist near me": "low"},
    )
    r = p["records"][0]
    assert r["intent"] == "local" and r["entities"] == ["Dentist"]
    assert r["points"]["effort"] == 10 and r["points"]["difficulty"] is None
    assert "effort 10" in export(p)


def test_serp_overlap_and_entity_constraints():
    from sga.keyword_audit.intelligence import cluster

    rows = [
        {"query": q, "topic": "shoe", "id": q, "intent": "commercial"}
        for q in ["shoe", "sneaker"]
    ]
    a = {("fr", "fr", "mobile"): set("abc")}
    b = {("fr", "fr", "mobile"): set("def")}
    assert len(cluster(rows, {}, {"shoe": a, "sneaker": b})) == 2
    assert len(cluster(rows, {}, {"shoe": a, "sneaker": a})) == 1
    assert len(cluster(rows, {"entities": ["shoe"]}, {"shoe": a, "sneaker": a})) == 2


def test_unresolved_google_urls_not_competitors():
    p = plan(
        [],
        [],
        snapshots=[
            {
                "query": "buy cars",
                "market": "AE",
                "language": "ar",
                "device": "mobile",
                "date": "2026-01-01T12:00:00Z",
                "source": "SERP",
                "results": [{"url": "https://google.com/goto?url=opaque"}],
            }
        ],
    )
    assert not p["competitor_gaps"]
    assert "opaque" not in export(p)


@pytest.mark.asyncio
async def test_daily_pagination_and_segments():
    import json

    import httpx

    from sga.search_console_history import SearchConsoleRefresh, fetch_segmented

    offsets = []

    def send(req):
        body = json.loads(req.content)
        offsets.append(body["startRow"])
        assert body["dimensions"][-2:] == ["country", "device"]
        row = {
            "keys": ["2026-12-01", A, "buy shoes", "ind", "MOBILE"],
            "clicks": 1,
            "impressions": 5,
            "position": 3,
            "ctr": 0.2,
        }
        return httpx.Response(
            200,
            json={
                "rows": [row, {**row, "keys": row["keys"][:-1] + ["DESKTOP"]}]
                if body["startRow"] == 0
                else [row]
            },
        )

    for days in [28, 90, 180]:
        payload = SearchConsoleRefresh(site_url=SITE, days=days, end_date="2026-12-01")
        assert (payload.end_date - payload.start_date).days == days - 1
    rows, capped = await fetch_segmented(
        payload, "test", httpx.MockTransport(send), limit=2
    )
    assert offsets == [0, 2] and not capped and len(rows) == 2 and rows[0].ctr == 0.2


@pytest.mark.asyncio
async def test_paid_planning_and_context():
    from unittest.mock import AsyncMock

    from sga.config import Settings
    from sga.keyword_audit.enrichment import (
        collect,
        contextual_quote,
        estimate,
        review_intent,
    )

    q = estimate(["buy shoes", "BUY  shoes", "site:foo"], 2356, "en", "mobile", {})
    assert q["dataforseo_usd"] == 0.002
    cache = {}
    provider = NS(
        _items=AsyncMock(
            return_value=[
                {
                    "url": B,
                    "type": "organic",
                    "title": "Buy shoes",
                    "description": "Shoe store",
                    "rank_group": 1,
                }
            ]
        ),
        recorded_costs=[0.002],
    )
    for _ in range(2):
        await collect(provider, q, cache, 1, lambda _: None)
    assert provider._items.await_count == 1
    p = plan([daily(A, 1, 6)], [page(A, "Buy shoes")])
    record = p["records"][0]
    quote = contextual_quote(p, record, Settings(_env_file=None))
    client = NS(
        complete_json=AsyncMock(
            return_value=NS(
                text='{"intent":"commercial","confidence":"low","refs":["bogus"]}'
            )
        )
    )
    with pytest.raises(ValueError, match="citation"):
        await review_intent(record, quote, client, None, 1)
    client.complete_json.return_value = NS(
        text='{"intent":"transactional","confidence":"low","refs":["crawl.pages[0].h1"]}'
    )
    await review_intent(record, quote, client, None, 1)
    assert "Claude hypothesis" in export(p)
