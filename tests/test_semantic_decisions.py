"""Rule routing tests. Inject specialist observations separately from crawl inputs."""

from io import StringIO
from types import SimpleNamespace

import pytest

from sga.keyword_audit.context_review import checked_cache, tasks
from sga.keyword_audit.decision_eval import fixture_page
from sga.keyword_audit.decisions import READY, RULES, evaluate
from sga.keyword_audit.onpage import audit_pages
from sga.keyword_audit.semantic_eval import human_scores, matrix


def trial(rule, case):
    active = case != "negative"
    unclear = case == "ambiguous"
    title, body, cta = "Python guide", "Learn Python with this tutorial.", "Read next"
    if rule == "journey":
        title, body, cta = "Buy bicycle", "Buy bicycle online", "Buy now"
    if rule == "mismatch":
        title, body, cta = (
            "Ski rental pricing",
            "Compare ski rental prices and plans",
            "View plans",
        )
    pg = fixture_page(
        "a",
        title,
        body,
        cta,
        {"title": "missing title", "duplicate": "duplicate title"}.get(rule, "healthy")
        if active
        else "healthy",
        extra='<a href="/dead/">Contact support</a>',
    )
    pg.primary_content.language = "en"
    second = fixture_page(
        "other", "French guide", "Learn French with this tutorial.", "Read next"
    )
    u, v = str(pg.final_url), str(second.final_url)
    crawl = SimpleNamespace(pages=[pg, second], failures=[], requested_url=u)
    if active:
        if rule == "indexability" or (unclear and rule in {"title", "duplicate"}):
            pg.meta_robots = ["noindex"]
        if rule == "canonical":
            pg.canonical_declarations = [u, v]
        if rule == "orphan":
            crawl.crawl_coverage_complete = not unclear
        if rule in {"broken", "redirect"}:
            crawl.failures = [
                SimpleNamespace(
                    url="https://guavatrees.com/dead/",
                    code="timeout"
                    if unclear
                    else "http_error"
                    if rule == "broken"
                    else "redirect_loop",
                    http_status=None if unclear else 404,
                    final_url=None,
                )
            ]
    row = {"issues": []}
    plan = {"records": [], "onpage": {u: row}}
    if active:
        fields = {
            "metadata": "meta_description",
            "heading": "primary_content.sections",
            "schema": "structured_data_markup",
            "capture": "primary_content.limits",
            "image": "images",
            "freshness": "primary_content.dates",
        }
        if rule in fields:
            row["issues"].append(
                {
                    "ref": "crawl.pages[0]." + fields[rule],
                    "observed": "incomplete"
                    if unclear
                    else "observed specialist finding",
                    "status": "Review Only",
                }
            )
        if rule == "duplicate":
            plan["onpage"] = audit_pages([pg], [], {})
        if rule == "similar":
            row["similar"] = [{"url": v, "similarity": 0.65 if unclear else 0.98}]
        if rule == "link":
            row["link_reviews"] = [
                {
                    "ref": "crawl.pages[0].internal_links[0]",
                    "target": v if not unclear else None,
                }
            ]
        if rule == "competition":
            plan["relationships"] = [
                {"urls": [u, v], "potential_dilution": not unclear}
            ]
        if rule in {"gap", "language", "mismatch", "journey"}:
            q = {"mismatch": "how to ski", "journey": "buy bicycle"}.get(
                rule, "what is weather forecasting"
            )
            plan["records"] = [
                {
                    "query": q,
                    "url": u,
                    "id": "K1",
                    "gsc_total": None if unclear else {"impressions": 8},
                }
            ]
            if rule == "gap":
                plan["query_intents"] = {
                    q: {
                        "markets": [
                            {
                                "language": "en",
                                "confidence": "medium",
                                "intent": "informational",
                                "ref": "S1",
                            }
                        ]
                    }
                }
    return [a for a in evaluate(crawl, plan, {})["actions"] if a["issue"] == rule]


@pytest.mark.parametrize("rule", sorted(RULES))
@pytest.mark.parametrize("case", ["positive", "negative", "ambiguous"])
def test_routes(rule, case):
    actions = trial(rule, case)
    if case == "positive":
        assert actions
        assert all(
            a["ref"] and a["priority"] and a["instructions"] and a["verification"]
            for a in actions
        )
        assert any(a["category"] == READY for a in actions) == (
            rule in {"title", "duplicate"}
        )
    elif case == "negative":
        assert not actions
    else:
        assert all(a["category"] != READY for a in actions)


def test_cached_model_and_journey():
    assert "instructions" in tasks("कैसे खेलें")
    snap = {
        "date": "2026-12-01",
        "query": "rent",
        "results": [
            {
                "title": "Hourly bicycle rental guide",
                "description": "Hourly bike rental",
                "url": "https://example.org",
            }
        ],
    }
    item = {
        "rent": {
            "review": {
                "refs": ["R1"],
                "citations": {
                    "R1": ["Hourly bicycle rental guide", "Hourly bike rental"]
                },
                "rationale": "Hourly bicycle rental guide",
            }
        }
    }
    assert checked_cache([snap], item)["S1"]["validated_wording"]
    snap["results"][0]["title"] = "Different"
    assert not checked_cache([snap], item)["S1"]["validated_wording"]


def test_review():
    assert matrix([("mixed", "unknown")])["labels"]["mixed"]["fnr"] == 1
    line = "id,reviewer,intent,evidence,origin\nx,a,mixed,copy,human\n"
    assert (
        human_scores(StringIO(line), {"x": {"intent": "mixed"}})["intent"]["accuracy"]
        == 1
    )
    with pytest.raises(ValueError):
        human_scores(StringIO(line.replace("human", "synthetic")), {"x": {}})


def test_route_and_owner():
    pg = fixture_page(
        "a",
        "Contact us",
        "Contact support for service",
        "Email",
        extra='<a href="/b/">Contact support</a>',
    )
    second = fixture_page("b", "Support", "Contact our shop", "Email")
    result = evaluate(
        SimpleNamespace(pages=[pg, second]),
        {
            "brief": {"business_context": {"conversion_goal": "Consultation"}},
            "records": [],
        },
        {},
    )
    assert result["business_context"]["owner"]["conversion_goal"] == "Consultation"
    assert result["business_context"]["owner"]["business_model"] == "Unknown"
    routes = result["journeys"][str(pg.final_url)]["contact"]
    assert all(r["completion"] == "Not verified" for r in routes)
    assert any(r["access"] == "HTTP 200 document only" for r in routes)


def test_list_support():
    pg = fixture_page(
        "guide",
        "Python guide",
        "Learn programming",
        "Read next",
        "missing title",
        extra="<ul><li>Python setup tutorial</li></ul>",
    )
    review = evaluate(SimpleNamespace(pages=[pg]), {"records": []}, {})
    assert any(
        a["category"] == READY and "Python setup" in a["observed"]["support"]
        for a in review["actions"]
    )
