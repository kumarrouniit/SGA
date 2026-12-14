from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from test_keyword_research_v2 import _crawl, _m5, _page
from test_performance_evidence import lighthouse_result

from sga.automatic_sources import SourceUnavailable, pagespeed_input
from sga.config import Settings
from sga.crawler.errors import UrlRejected
from sga.crawler.urls import canonicalize_url, crawl_scope, provider_crawl_host
from sga.provider_dataforseo import DataForSEO


@pytest.mark.asyncio
async def test_pagespeed_is_collected_without_forwarding_operator_auth():
    def handler(request):
        assert request.url.host == "www.googleapis.com"
        assert (
            "authorization" not in request.headers and "cookie" not in request.headers
        )
        assert request.url.params["key"] == "private-google-key"
        raw = {
            "lighthouseResult": lighthouse_result(
                requested_url="https://guavatrees.com/",
                final_url="https://guavatrees.com/",
            )
        }
        return httpx.Response(200, json=raw)

    payload = await pagespeed_input(
        "https://guavatrees.com/",
        Settings(_env_file=None, pagespeed_api_key="private-google-key"),
        httpx.MockTransport(handler),
    )
    assert payload.evidence_sources[0].source_type == "pagespeed_insights_json"
    assert (
        payload.evidence_sources[0].raw_evidence["lighthouseResult"]["audits"][
            "largest-contentful-paint"
        ]["numericValue"]
        == 2500
    )
    assert "private-google-key" not in payload.model_dump_json()


@pytest.mark.asyncio
async def test_pagespeed_quota_failure_is_explicit_and_redacted():
    with pytest.raises(SourceUnavailable, match="HTTP 429") as caught:
        await pagespeed_input(
            "https://guavatrees.com/",
            Settings(_env_file=None, pagespeed_api_key="secret"),
            httpx.MockTransport(lambda r: httpx.Response(429)),
        )
    assert "secret" not in str(caught.value)


@pytest.mark.asyncio
async def test_paid_provider_cannot_be_called_without_opt_in():
    def handler(request):
        pytest.fail("Paid request must not happen")

    provider = DataForSEO(
        Settings(
            _env_file=None, dataforseo_login="login", dataforseo_password="secret"
        ),
        httpx.MockTransport(handler),
    )
    with pytest.raises(SourceUnavailable, match="disabled"):
        await provider.backlinks("https://guavatrees.com/")


@pytest.mark.asyncio
async def test_backlink_api_records_keep_provider_provenance():
    def handler(request):
        assert request.url.path == "/v3/backlinks/backlinks/live"
        return httpx.Response(
            200,
            json={
                "status_code": 20000,
                "tasks": [
                    {
                        "status_code": 20000,
                        "result": [
                            {
                                "items": [
                                    {
                                        "url_from": "https://publisher.example/story",
                                        "url_to": "https://guavatrees.com/",
                                        "anchor": "Guava Trees",
                                        "last_seen": "2026-10-01T12:00:00+00:00",
                                    }
                                ]
                            }
                        ],
                    }
                ],
            },
        )

    provider = DataForSEO(
        Settings(
            _env_file=None,
            dataforseo_login="login",
            dataforseo_password="secret",
            dataforseo_paid_requests_enabled=True,
        ),
        httpx.MockTransport(handler),
    )
    value = await provider.backlinks("https://guavatrees.com/")
    assert value.observations[0].verification_status == "provider_reported"
    assert value.observations[0].provider_name == "DataForSEO"


@pytest.mark.asyncio
async def test_full_audit_exports_evidence_backed_backlink_outreach(monkeypatch):
    from sga.automatic_audit import enrich_providers
    from sga.backlink_audit.engine import BacklinkIntelligenceEngine
    from sga.crawler.urls import active_hosts
    from sga.markdown_report import render_markdown

    home = "https://guavatrees.com/"
    old = home + "old/"
    target = home + "services/software-development/"
    competitor = "https://competitor.example/services/software-development/"
    existing = "https://directory.example/guava/"
    prospect = "https://publisher.example/software-guide/"
    mention = "https://news.example/guava-article/"
    crawl = _crawl(_page(url=home).model_copy(update={"main_text": "Guava Trees"}))

    async def items(self, path, task):
        if path == "serp/google/organic/live/advanced":
            assert task["keyword"] == '"Guava Trees"'
            return [{"type": "organic", "domain": "news.example", "url": mention}]
        if task["target"] == "guavatrees.com":
            return [{"url_from": existing, "url_to": old, "anchor": "Guava Trees"}]
        assert task["target"] == "competitor.example" and task["limit"] == 40
        return [
            {
                "url_from": prospect,
                "url_to": competitor,
                "anchor": "Software development",
            },
            {
                "url_from": "https://spam.example/posts/",
                "url_to": competitor,
                "anchor": "Software development",
                "attributes": ["sponsored"],
            },
        ]

    class Crawler:
        async def crawl(self, request):
            assert request.url == mention and "news.example" in active_hosts()
            page = _page(url=mention).model_copy(
                update={
                    "main_text": "The article mentions Guava Trees.",
                    "link_evidence_available": True,
                    "link_evidence_complete": True,
                }
            )
            return _crawl(page)

    async def analyze(payload, request):
        return BacklinkIntelligenceEngine(active_hosts()).analyze(payload)

    monkeypatch.setattr(DataForSEO, "_items", items)
    request = SimpleNamespace(
        state=SimpleNamespace(audit_property_name="Guava Trees"),
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=Settings(_env_file=None, dataforseo_location_codes=[2840]),
                website_crawler=Crawler(),
            )
        ),
    )
    report = {
        "full_site": True,
        "broken_link_changes": [
            {"url": old, "candidate": target, "status": 404, "links": []}
        ],
        "competitors": {
            "batches": [
                {
                    "homepage_collection": {
                        "first_party_service_urls": [target],
                        "first_party_services": ["software development"],
                        "qualified_businesses": [
                            {"service_pages": [{"url": competitor}]}
                        ],
                    }
                }
            ]
        },
    }
    states, failures = {}, []
    with crawl_scope(home):
        await enrich_providers(
            report,
            states,
            failures,
            home,
            SimpleNamespace(crawl_evidence=crawl),
            request,
            None,
            analyze,
            modules={"backlinks"},
        )
        assert "news.example" not in active_hosts()
    assert not failures
    leads = report["backlinks"]["outreach"]["leads"]
    assert [(lead["source"], lead["target"], lead["priority"]) for lead in leads] == [
        (existing, target, "High"),
        (mention, home, "High"),
        (prospect, target, "Medium"),
    ]
    markdown = render_markdown({"requested_url": home, "report": report})
    assert "## Backlink opportunities" in markdown
    for label in (
        "Link update",
        "Unlinked brand mention",
        "Competitor citation",
        "Outreach angle",
    ):
        assert label in markdown


def test_provider_host_scope_does_not_expand_first_party_permissions():
    with pytest.raises(UrlRejected):
        canonicalize_url("https://competitor.example/")
    with (
        provider_crawl_host("competitor.example"),
        crawl_scope("https://competitor.example/"),
    ):
        assert canonicalize_url("https://www.competitor.example/")
        with pytest.raises(UrlRejected):
            canonicalize_url("https://guavatrees.com/")
    with pytest.raises(UrlRejected):
        canonicalize_url("https://competitor.example/")


@pytest.mark.asyncio
async def test_automatic_pipeline_runs_research_without_upload_and_keeps_missing_sources(
    monkeypatch,
):
    from sga.audit_workflow import AuditWorkflowRequest, AuditWorkflowResponse
    from sga.automatic_audit import enrich_automatic

    source = _m5()
    base = AuditWorkflowResponse(
        status="completed", pages_collected=1, crawl_failures=0, keywords=source
    )
    request = SimpleNamespace(
        state=SimpleNamespace(audit_run_id=uuid4()),
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=Settings(_env_file=None), website_crawler=None
            )
        ),
    )

    async def blocked(*args):
        raise SourceUnavailable("No PageSpeed quota")

    async def research(payload, request):
        assert payload.m5.audit_id == source.audit_id
        assert payload.request.trusted_source_references
        from sga.keyword_research_v2.topic_intelligence import (
            analyze_keyword_research_v23,
        )

        return analyze_keyword_research_v23(
            payload.request, m5=payload.m5, m6=payload.m6
        )

    async def unexpected(*args):
        pytest.fail(
            "Missing provider must not run a specialist with fabricated evidence"
        )

    async def persist(request, result, url):
        assert result.foundation.source_response.keyword_topic_candidates
        return str(uuid4())

    monkeypatch.setattr("sga.automatic_audit.save_research_batch", persist)
    monkeypatch.setattr("sga.automatic_audit.pagespeed_input", blocked)
    payload = AuditWorkflowRequest(
        crawl_evidence=_crawl(_page()), automatic_specialists=True
    )
    result = await enrich_automatic(
        base, payload, request, unexpected, research, unexpected, unexpected
    )
    data = result.model_dump()
    assert data["research"]["batches"]
    assert data["source_status"]["research"]["status"] == "completed"
    assert data["status"] == "partial"
    assert {f["module"] for f in data["failures"]} == {
        "competitors",
        "backlinks",
        "performance",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("markets", [[], [2840, 2356, 2784, 2682]])
async def test_all_ten_pipeline_with_recorded_sources_and_real_specialist_engines(
    monkeypatch,
    markets,
):
    from datetime import UTC, datetime

    from test_keyword_research_v2 import _m7_pair

    from sga.audit_workflow import AuditWorkflowRequest
    from sga.automatic_audit import enrich_automatic
    from sga.backlink_audit.engine import BacklinkIntelligenceEngine
    from sga.backlink_audit.schemas import BacklinkAuditRequest
    from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
    from sga.keyword_research_v2.topic_intelligence import analyze_keyword_research_v23
    from sga.performance.engine import PerformanceEvidenceEngine

    m5 = _m5()
    competitor_request, _ = _m7_pair()
    from sga.advanced_content.engine import ContentIntelligenceEngine
    from sga.advanced_content.schemas import AdvancedContentAuditRequest

    content = ContentIntelligenceEngine().analyze(
        _crawl(_page()), AdvancedContentAuditRequest(crawl_evidence=_crawl(_page()))
    )
    base = SimpleNamespace(
        model_dump=lambda **kwargs: {
            "status": "completed",
            "pages_collected": 1,
            "crawl_failures": 0,
            "technical": {"findings": []},
            "onpage": {"findings": []},
            "links": {"findings": []},
            "keywords": m5.model_dump(mode="json"),
            "content": content.model_dump(mode="json"),
            "structured": {"findings": []},
            "failures": [],
            "limitations": [],
        }
    )
    settings = Settings(_env_file=None, dataforseo_location_codes=markets)
    request = SimpleNamespace(
        state=SimpleNamespace(audit_run_id=uuid4()),
        app=SimpleNamespace(
            state=SimpleNamespace(settings=settings, website_crawler=None)
        ),
    )

    async def psi(*args):
        return await pagespeed_input(
            "https://guavatrees.com/",
            settings,
            httpx.MockTransport(
                lambda r: httpx.Response(
                    200,
                    json={
                        "lighthouseResult": lighthouse_result(
                            requested_url="https://guavatrees.com/",
                            final_url="https://guavatrees.com/",
                        )
                    },
                )
            ),
        )

    called_markets = []

    async def competitor_source(*args, **kwargs):
        called_markets.append(kwargs.get("location_code"))
        return competitor_request

    async def backlink_source(*args):
        return BacklinkAuditRequest(audited_at=datetime.now(UTC), observations=[])

    async def persist(*args):
        return str(uuid4())

    async def performance(payload, request):
        return PerformanceEvidenceEngine().analyze(payload)

    async def competitor(payload, request):
        return CompetitorIntelligenceEngine().analyze(payload)

    async def backlink(payload, request):
        return BacklinkIntelligenceEngine().analyze(payload)

    async def research(payload, request):
        return analyze_keyword_research_v23(
            payload.request, m5=payload.m5, m6=payload.m6
        )

    monkeypatch.setattr("sga.automatic_audit.pagespeed_input", psi)
    monkeypatch.setattr(DataForSEO, "competitors", competitor_source)
    monkeypatch.setattr(DataForSEO, "backlinks", backlink_source)
    monkeypatch.setattr("sga.automatic_audit.save_research_batch", persist)
    result = await enrich_automatic(
        base,
        AuditWorkflowRequest(
            crawl_evidence=_crawl(_page()), automatic_specialists=True
        ),
        request,
        performance,
        research,
        competitor,
        backlink,
    )
    assert result.status == "completed"
    assert all(
        result.model_dump().get(name)
        for name in (
            "technical",
            "onpage",
            "links",
            "keywords",
            "content",
            "structured",
            "competitors",
            "backlinks",
            "research",
            "performance",
        )
    )
    assert all(
        state["status"] == "completed" for state in result.source_status.values()
    )
    assert not result.model_dump()["failures"]

    assert called_markets == (markets or [None])
    if markets:
        assert result.source_status["competitors"]["completed_markets"] == markets
        assert [
            b["discovery_location_code"]
            for b in result.model_dump()["competitors"]["batches"]
        ] == markets


@pytest.mark.asyncio
async def test_measurement_proxy_rejects_rebinding_and_ip_literals():
    from sga.measurement_proxy import MeasurementProxy

    async def mixed(host):
        return ["8.8.8.8", "127.0.0.1"]

    proxy = MeasurementProxy(mixed)
    with pytest.raises(ValueError, match="Non-public"):
        await proxy.addresses("public.example")
    with pytest.raises(ValueError, match="IP literal"):
        await proxy.addresses("127.0.0.1")


@pytest.mark.asyncio
async def test_competitor_provider_cannot_turn_an_ip_result_into_a_crawl():
    settings = Settings(
        _env_file=None,
        dataforseo_login="login",
        dataforseo_password="secret",
        dataforseo_paid_requests_enabled=True,
        dataforseo_location_code=2356,
    )
    response = {
        "status_code": 20000,
        "tasks": [
            {"status_code": 20000, "result": [{"items": [{"domain": "127.0.0.1"}]}]}
        ],
    }
    provider = DataForSEO(
        settings, httpx.MockTransport(lambda r: httpx.Response(200, json=response))
    )
    with pytest.raises(SourceUnavailable, match="No discovered competitor homepage"):
        await provider.competitors("https://guavatrees.com/", _crawl(_page()), None)


@pytest.mark.asyncio
async def test_provider_account_verification_error_is_actionable_and_has_no_paid_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            403,
            json={
                "status_code": 40104,
                "status_message": "Please verify your account",
                "tasks": None,
            },
        )

    provider = DataForSEO(
        Settings(
            _env_file=None,
            dataforseo_login="private-login",
            dataforseo_password="private-password",
            dataforseo_paid_requests_enabled=True,
        ),
        httpx.MockTransport(handler),
    )
    with pytest.raises(
        SourceUnavailable, match="account verification is required.*40104"
    ) as caught:
        await provider.backlinks("https://guavatrees.com/")
    assert len(calls) == 1
    assert "private-login" not in str(caught.value) and "private-password" not in str(
        caught.value
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [[], None, "<html>Request blocked</html>"])
async def test_provider_invalid_error_envelope_remains_a_controlled_source_failure(
    body,
):
    provider = DataForSEO(
        Settings(
            _env_file=None,
            dataforseo_login="login",
            dataforseo_password="password",
            dataforseo_paid_requests_enabled=True,
        ),
        httpx.MockTransport(lambda request: httpx.Response(403, json=body)),
    )
    with pytest.raises(SourceUnavailable, match="HTTP 403"):
        await provider.backlinks("https://guavatrees.com/")


@pytest.mark.asyncio
async def test_backlink_provider_excludes_unassigned_destinations_without_expanding_scope(
    monkeypatch,
):
    from sga.crawler.urls import set_property_hosts

    set_property_hosts(frozenset({"guavatrees.com", "www.guavatrees.com"}))
    provider = DataForSEO(Settings(_env_file=None))

    async def items(*args):
        return [
            {
                "url_from": "https://publisher.example/story",
                "url_to": "https://guavatrees.com/",
            },
            {
                "url_from": "https://publisher.example/other",
                "url_to": "https://unassigned.guavatrees.com/",
            },
            {
                "url_from": "https://publisher.example/old",
                "url_to": "http://guavatrees.com/",
            },
        ]

    monkeypatch.setattr(provider, "_items", items)
    result = await provider.backlinks("https://guavatrees.com/")
    assert len(result.observations) == 1
    assert provider.backlink_collection["excluded_out_of_property_records"] == 1
    assert provider.backlink_collection["unsupported_destination_records"] == 1


@pytest.mark.asyncio
async def test_empty_backlink_collection_is_unavailable_instead_of_auth_denial(
    monkeypatch,
):
    provider = DataForSEO(Settings(_env_file=None))

    async def items(*args):
        return []

    monkeypatch.setattr(provider, "_items", items)
    with pytest.raises(SourceUnavailable, match="No in-scope observations"):
        await provider.backlinks("https://guavatrees.com/")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "domain,final_url",
    [
        ("competitor.example", "https://www.competitor.example/"),
        ("www.competitor.example", "https://competitor.example/"),
    ],
)
async def test_competitor_homepage_survives_auxiliary_failures_and_www_redirect(
    monkeypatch, domain, final_url
):
    provider = DataForSEO(Settings(_env_file=None, dataforseo_location_code=2840))

    async def items(*args):
        return [{"domain": domain}]

    class Crawler:
        async def crawl(self, request):
            assert request.max_pages == 1 and request.max_depth == 0
            assert canonicalize_url(final_url) == final_url
            return SimpleNamespace(
                pages=[_page(url=final_url)],
                failures=[{"reason": "auxiliary sitemap unavailable"}],
            )

    monkeypatch.setattr(provider, "_items", items)
    result = await provider.competitors(
        "https://guavatrees.com/", _crawl(_page()), Crawler()
    )
    assert len(result.candidates) == 1
    assert str(result.candidates[0].pages[0].url) == final_url
    assert not result.candidates[0].pages[0].extraction_complete
    from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine

    compared = CompetitorIntelligenceEngine().analyze(result)
    assert result.homepage_comparison_only
    assert len(compared.comparisons) == 3
    assert {x.dimension for x in compared.comparisons if x.status == "observed"} == {
        "heading_organization",
        "content_extent",
    }
    assert compared.qualifications[0].classification == "insufficient_evidence"
    assert not compared.gaps and not compared.opportunities
    assert provider.competitor_collection["homepages"][0]["auxiliary_failures"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "http_status,text,url",
    [
        (404, "missing", "https://competitor.example/"),
        (200, "", "https://competitor.example/"),
        (200, "content", "https://other.example/"),
    ],
)
async def test_competitor_collector_rejects_unusable_or_cross_domain_page(
    monkeypatch, http_status, text, url
):
    provider = DataForSEO(Settings(_env_file=None, dataforseo_location_code=2840))

    async def items(*args):
        return [{"domain": "competitor.example"}]

    class Crawler:
        async def crawl(self, request):
            return SimpleNamespace(
                pages=[
                    _page(url=url, body=text).model_copy(
                        update={"http_status": http_status}
                    )
                ],
                failures=[],
            )

    monkeypatch.setattr(provider, "_items", items)
    with pytest.raises(SourceUnavailable, match="No discovered competitor homepage"):
        await provider.competitors(
            "https://guavatrees.com/", _crawl(_page()), Crawler()
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("market", [2840, 2356, 2784, 2682])
async def test_saved_failed_discovery_uses_one_market_serp_lookup_and_real_homepage(
    monkeypatch, market
):
    from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine

    provider = DataForSEO(Settings(_env_file=None))
    calls = []

    async def items(path, task):
        calls.append((path, task))
        assert path == "serp/google/organic/live/advanced"
        assert task["location_code"] == market
        assert task["keyword"] == "Tree Care Services"
        assert task["language_code"] == "en" and task["depth"] == 10
        return [
            {"type": "people_also_ask", "domain": "ignored.example"},
            {"type": "organic", "domain": "service.example"},
        ]

    class Crawler:
        async def crawl(self, request):
            return SimpleNamespace(
                pages=[_page(url="https://service.example/")],
                failures=[{"reason": "sitemap unavailable"}],
            )

    monkeypatch.setattr(provider, "_items", items)
    result = await provider.competitors(
        "https://guavatrees.com/",
        _crawl(_page()),
        Crawler(),
        location_code=market,
        discovery={"provider_candidates": 0, "homepages": []},
    )
    assert len(calls) == 1
    compared = CompetitorIntelligenceEngine().analyze(result)
    assert len(compared.comparisons) == 3
    assert provider.competitor_collection["discovery_reused"]
    assert provider.competitor_collection["fallback_domains"] == ["service.example"]


@pytest.mark.asyncio
async def test_competitor_fallback_is_bounded_and_never_retries_denied_pages(
    monkeypatch,
):
    provider = DataForSEO(Settings(_env_file=None))
    calls = []

    async def items(path, task):
        calls.append(path)
        return [{"type": "organic", "domain": "blocked.example"}]

    class Crawler:
        async def crawl(self, request):
            return SimpleNamespace(pages=[], failures=[{"reason": "robots disallowed"}])

    monkeypatch.setattr(provider, "_items", items)
    with pytest.raises(SourceUnavailable):
        await provider.competitors(
            "https://guavatrees.com/",
            _crawl(_page()),
            Crawler(),
            location_code=2840,
            discovery={"provider_candidates": 0, "homepages": []},
        )
    assert calls == ["serp/google/organic/live/advanced"]


def test_market_query_uses_service_segment_after_brand_only_title():
    from sga.provider_dataforseo import _homepage_search_query

    page = _page().model_copy(
        update={"page_title": "Guava Trees Softech | Software Experts"}
    )
    assert _homepage_search_query(_crawl(page), "guavatrees.com") == "Software Experts"
    page = _page().model_copy(update={"page_title": "Home"})
    assert (
        _homepage_search_query(_crawl(page), "guavatrees.com") == "Tree Care Services"
    )


def test_organic_search_unwraps_google_destinations_and_never_uses_search_host():
    from sga.provider_dataforseo import _organic_discovery_rows

    rows = _organic_discovery_rows(
        [
            {
                "type": "organic",
                "domain": "google.com",
                "url": "https://www.google.com/url?q=https%3A%2F%2Fcompany.example%2Fservices",
            },
            {
                "type": "organic",
                "domain": "google.com",
                "url": "https://www.google.com/goto?url=CAASopaque",
                "breadcrumb": "https://another.example › Services",
            },
            {
                "type": "organic",
                "domain": "google.com",
                "url": "https://www.google.com/goto?url=CAASopaque",
            },
            {"type": "paid", "domain": "advert.example"},
        ]
    )
    assert [r["domain"] for r in rows] == ["company.example", "another.example"]
    assert [r["url"] for r in rows] == [
        "https://company.example/services",
        "https://another.example",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "host_markets", "expected_calls", "expected_retained", "expected_markets"),
    [
        ("https://guavatrees.com/", {}, [2840], [2356, 2784, 2682], [2840, 2356, 2784, 2682]),
        ("https://www.playtambola.live/", {"playtambola.live": [2356]}, [], [2356], [2356]),
        ("https://guavatrees.com/", {"guavatrees.com": [2840, 2784, 2682]}, [2840], [2784, 2682], [2840, 2784, 2682]),
    ],
)
async def test_partial_market_retry_retains_successes_and_only_calls_failed_market(
    monkeypatch,
    url,
    host_markets,
    expected_calls,
    expected_retained,
    expected_markets,
):
    from sga.automatic_audit import enrich_providers

    calls = []

    async def source(self, url, evidence, crawler, **kwargs):
        calls.append(kwargs["location_code"])
        return object()

    async def handler(*args):
        return SimpleNamespace(
            model_dump=lambda **kwargs: {"qualifications": [], "comparisons": []}
        )

    async def forbidden(*args):
        pytest.fail("Completed backlinks must not be repeated")

    monkeypatch.setattr(DataForSEO, "competitors", source)
    settings = Settings(
        _env_file=None,
        dataforseo_location_codes=[2840, 2356, 2784, 2682],
        dataforseo_markets_by_host=host_markets,
    )
    request = SimpleNamespace(
        state=SimpleNamespace(),
        app=SimpleNamespace(
            state=SimpleNamespace(settings=settings, website_crawler=None)
        ),
    )
    retained = [
        {
            "discovery_location_code": c,
            "qualifications": [],
            "comparisons": [{"retained": True}],
        }
        for c in [2356, 2784, 2682]
    ]
    payload = SimpleNamespace(
        crawl_evidence=object(),
        retained_competitor_batches=retained,
        saved_provider_discovery={2840: {"homepages": []}},
    )
    report, states, failures = {}, {}, []
    await enrich_providers(
        report,
        states,
        failures,
        url,
        payload,
        request,
        handler,
        forbidden,
        modules={"competitors"},
    )
    assert calls == expected_calls
    assert states["competitors"]["requested_markets"] == expected_markets
    assert set(states["competitors"]["completed_markets"]) == set(expected_markets)
    assert report["competitors"]["batches"][:len(expected_retained)] == [
        batch for batch in retained if batch["discovery_location_code"] in expected_retained
    ]
    assert not failures


@pytest.mark.asyncio
async def test_search_console_fetch_requests_final_daily_web_rows():
    from sga.search_console_history import SearchConsoleRefresh, fetch_daily_rows

    payload = SearchConsoleRefresh(
        site_url="sc-domain:guavatrees.com",
        start_date="2026-12-01",
        end_date="2026-12-02",
    )

    def handler(request):
        import json

        assert request.url.host == "www.googleapis.com"
        assert request.headers["authorization"] == "Bearer test-token"
        data = json.loads(request.content)
        assert data["dimensions"] == ["date", "page", "query"]
        assert data["type"] == "web" and data["dataState"] == "final"
        return httpx.Response(200, json={"rows": [{
            "keys": ["2026-12-01", "https://guavatrees.com/", "guava trees"],
            "clicks": 2, "impressions": 5, "position": 3.5,
        }]})

    rows = await fetch_daily_rows(payload, "test-token", httpx.MockTransport(handler))
    assert rows[0].clicks == 2
    assert rows[0].average_position == 3.5


@pytest.mark.asyncio
@pytest.mark.parametrize("pages, robots", [(0, True), (1, False)])
async def test_automatic_full_crawl_stops_before_providers_when_evidence_missing(
    monkeypatch, pages, robots
):
    from sga.audit_workflow import AuditWorkflowRequest
    from sga.automatic_audit import enrich_automatic
    from sga.site_audit import SiteAuditReport

    async def unexpected(*args):
        pytest.fail("Specialist invoked before crawl prerequisites were met")

    monkeypatch.setattr("sga.automatic_audit.enrich_providers", unexpected)
    monkeypatch.setattr("sga.automatic_audit.lighthouse_input", unexpected)
    report = await enrich_automatic(
        SiteAuditReport(
            status="partial",
            pages_collected=pages,
            crawl_failures=1,
            coverage={
                "robots_policies": [{"url": "https://example.com/robots.txt"}]
                if robots
                else []
            },
            site_comparisons={},
            failures=[],
            limitations=[],
        ),
        AuditWorkflowRequest(
            crawl_request={"url": "https://example.com/", "full_site": True},
            automatic_specialists=True,
        ),
        None,
        unexpected,
        unexpected,
        unexpected,
        unexpected,
    )
    assert report.status == "failed"
    assert all(state["status"] == "unavailable" for state in report.source_status.values())
