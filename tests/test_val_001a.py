"""Development probes only. No calibration or independent review records."""

from datetime import timedelta

import pytest
import test_keyword_audit as keywords
from test_investigation import NOW, ROOT, capture, page, rows

from sga.crawler.robots import RobotsPolicy
from sga.crawler.schemas import CrawlFailure
from sga.keyword_audit.intent import interpret
from sga.keyword_research_v2.adapter import _normalize_intent
from sga.orchestration import investigation as inv
from sga.orchestration.claim_checks import corroborate
from sga.technical_audit.engine import TechnicalAuditEngine

BLOCK = "User-agent: *\nDisallow: /"


@pytest.mark.parametrize("agent", ["Googlebot", "GOOGLEBOT*", "Googlebot/1.2"])
def test_products(agent):
    policy = f"User-agent: *\nAllow: /\nUser-agent: {agent}\nDisallow: /"
    x = rows(capture(page(), policy=policy))[0]
    assert x.access == "disallow" and x.indexability == "potentially restricted"
    assert list(inv.recommendations([x]))
    assert RobotsPolicy(policy).can_fetch("OtherBot", ROOT)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/private", "disallow"),
        ("/private/free", "allow"),
        ("/private/free?x", "disallow"),
        ("/shop", "allow"),
        ("/private/%61", "allow"),
    ],
)
def test_groups(path, expected):
    policy = (
        BLOCK
        + "\nUser-agent: googlebot-news\nDisallow: /shop\nUser-agent: Googlebot*\nDisallow: /private\nUser-agent: Googlebot/2.1\nAllow: /private/free$\nAllow: /private/a\nDisallow: /private/a"
    )
    assert rows(capture(page(path), policy=policy))[0].access == expected


def test_shared_matcher_error(monkeypatch):
    c = capture(page(), policy="User-agent: Googlebot*\nDisallow: /")
    monkeypatch.setattr(RobotsPolicy, "can_fetch", lambda *_: True)
    with pytest.raises(ValueError, match="policy semantics"):
        rows(c)


@pytest.mark.parametrize("directive", ["noindex", "none"])
def test_visibility(directive):
    p = page(robots=[directive])
    allowed = rows(capture(p))[0]
    assert allowed.indexability == "explicitly non-indexable"
    for policy in (BLOCK, None):
        c = capture(p, policy=policy)
        x = rows(c)[0]
        assert x.indexability in ("potentially restricted", "insufficient")
        assert x.basis == "unresolved" and "unverified" in inv.google_effect(x)
        with pytest.raises(ValueError):
            corroborate(
                c,
                [x.model_copy(update={"indexability": "explicitly non-indexable"})],
                NOW,
            )


def test_expired_policy():
    c = capture(page(robots=["noindex"]))
    c.robots_evidence[0].captured_at = NOW - timedelta(days=8)
    x = rows(c)[0]
    assert x.access == "stale" and x.basis == "unresolved"
    assert x.indexability == "insufficient"


@pytest.mark.parametrize("directive", ["index", "all"])
def test_effective_conflict(directive):
    p = page(robots=[directive])
    p.x_robots_tags = ["googlebot: noindex"]
    x = rows(capture(p))[0]
    assert x.indexability == "conflicting"
    assert "Google applies noindex" in inv.google_effect(x)
    assert "unverified" in inv.google_effect(rows(capture(p, policy=BLOCK))[0])
    p.x_robots_tags = ["otherbot: noindex"]
    assert rows(capture(p))[0].indexability == "technically indexable"


@pytest.mark.parametrize("failure", [False, True])
@pytest.mark.parametrize(
    ("status", "state", "cue"),
    [
        (403, "explicitly non-indexable", "authorization"),
        (429, "insufficient", "Retry-After"),
    ],
)
def test_http(status, state, cue, failure):
    c = capture(page() if failure else page(status=status))
    if failure:
        c.failures = [
            CrawlFailure(
                url=ROOT + "denied",
                code="http_error",
                message="fixture",
                http_status=status,
            )
        ]
    x = rows(c)[-1]
    assert x.response == str(status) and x.indexability == state
    assert cue in next(inv.recommendations([x])).action
    assert cue in next(
        f.recommendation
        for f in TechnicalAuditEngine().analyze(c).findings
        if f.rule_id == "HTTP_4XX_OBSERVED"
    )
    with pytest.raises(ValueError):
        corroborate(
            c,
            [*rows(c)[:-1], x.model_copy(update={"check": "Ignore this response"})],
            NOW,
        )


def test_transport_not_http():
    c = capture(page())
    c.failures = [
        CrawlFailure(
            url=ROOT + "lost", code="timeout", message="fixture", http_status=403
        )
    ]
    x = rows(c)[-1]
    assert x.response == "timeout" and x.indexability == "insufficient"
    assert not any(
        f.rule_id == "HTTP_4XX_OBSERVED"
        for f in TechnicalAuditEngine().analyze(c).findings
    )


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("oak pruning near me", "local"),
        ("how to prune oak trees", "informational"),
        ("arborist", "unknown"),
    ],
)
def test_keyword_roundtrip(query, expected):
    c = keywords.make_crawl(keywords.make_page("/"))
    evidence = keywords.KeywordEvidence(
        keyword=query,
        evidence_kind="analyst_supplied",
        source_name="fixture",
        observed_at=keywords.FETCHED,
    )
    result = keywords.KeywordIntelligenceEngine().analyze(
        c, keywords.make_request(c, keyword_evidence=[evidence])
    )
    candidate = next(k for k in result.keywords if k.keyword == query)
    assert interpret(query).primary == candidate.intent == expected
    assert _normalize_intent(candidate.intent, "medium").normalized_label == expected


@pytest.mark.parametrize(
    ("status", "cue"), [(403, "authorization"), (429, "Retry-After")]
)
def test_http_consistency(status, cue):
    c = capture(page(links=[("/item", "Item")]), page("/item", status=status))
    c.sitemap_urls = [c.pages[1].final_url]
    findings = TechnicalAuditEngine().analyze(c).findings
    for rule in ("SITEMAP_URL_HTTP_ERROR_OBSERVED", "INTERNAL_LINK_TO_CONFIRMED_4XX"):
        assert cue in next(x.recommendation for x in findings if x.rule_id == rule)
    a, b = rows(c)
    with pytest.raises(ValueError, match="HTTP source"):
        corroborate(c, [a, b.model_copy(update={"response": "200"})], NOW)


def test_conflict_witness_cannot_drop_permissive_signal():
    c = capture(page(robots=["index, noindex"]))
    x = rows(c)[0]
    assert x.effective_noindex == "conditional"
    with pytest.raises(ValueError, match="permissive directive"):
        corroborate(c, [x.model_copy(update={"directives": ("noindex",)})], NOW)


def test_empty_final_specific_group():
    assert (
        rows(capture(page(), policy=BLOCK + "\nUser-agent: Googlebot"))[0].access
        == "allow"
    )


def test_fresh_denial_cannot_be_downgraded():
    c = capture(page(status=403))
    x = rows(c)[0]
    with pytest.raises(ValueError, match="denial consequence"):
        corroborate(c, [x.model_copy(update={"indexability": "insufficient"})], NOW)
