import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from sga.config import Settings
from sga.crawler.schemas import CrawlRequest
from sga.crawler.service import WebsiteCrawler


@pytest.mark.parametrize(
    "page_limit,expected_pages,reason",
    [(500, 15, "discovery_exhausted"), (11, 11, "page_limit")],
)
def test_full_site_follows_more_than_ten_pages_without_duplicate_fetches(
    page_limit, expected_pages, reason
):
    fetched = []

    async def resolve(host):
        return ["8.8.8.8"]

    def respond(request):
        path = request.url.path
        fetched.append(path)
        if path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /",
                headers={"content-type": "text/plain"},
            )
        if path.endswith(".xml"):
            return httpx.Response(404)
        index = int(path.strip("/") or "0")
        html = (
            f'<html><title>Page {index}</title><main>Useful content <a href="/{index + 1}">Next</a></main></html>'
            if index < 14
            else (
                "<html><title>Last</title><main>"
                "<h2 hidden>Hidden question?</h2><h2>How do I play?</h2>"
                "<p>Pick a ticket.</p><h2>Who can play?</h2>"
                "<h2>More information</h2><p>See the rules.</p></main></html>"
            )
        )
        return httpx.Response(
            200,
            text=html,
            headers={"content-type": "text/html", "x-robots-tag": "googlebot: noindex"},
        )

    crawler = WebsiteCrawler(
        Settings(_env_file=None),
        resolver=resolve,
        transport=httpx.MockTransport(respond),
    )
    result = asyncio.run(
        crawler.crawl(
            CrawlRequest(
                url="https://playtambola.live/",
                full_site=True,
                max_pages=page_limit,
                max_depth=50,
            )
        )
    )
    assert len(result.pages) == expected_pages
    assert result.stop_reason == reason
    assert len(set(fetched)) == len(fetched)
    assert result.pages[0].x_robots_tags == ["googlebot: noindex"]
    if reason == "discovery_exhausted":
        from sga.answer_readiness import assess_answer_readiness
        from sga.markdown_report import render_markdown

        report = assess_answer_readiness(result)
        assert report.pages_with_evidence == 15
        assert report.question_headings == 2
        assert report.headings_with_paragraph == 1
        assert [
            question.paragraph_excerpt for question in report.pages[0].questions
        ] == [
            "Pick a ticket.",
            None,
        ]
        exported = render_markdown(
            {"report": {"answer_readiness": report.model_dump(mode="json")}}
        )
        assert "Paragraphs observed after 1 of 2 question headings." in exported
        assert "How do I play?" in exported


def test_sample_mode_keeps_existing_bounds():
    with pytest.raises(ValidationError):
        CrawlRequest(url="https://playtambola.live/", max_pages=11)


@pytest.mark.parametrize("recover", [False, True])
def test_all_discovered_pages_are_passed_to_specialists_in_batches(recover):
    from sga.audit_workflow import AuditWorkflowRequest, ModuleFailure
    from sga.crawler.schemas import CrawlResponse
    from sga.site_audit import audit_site

    pages = [
        {
            "final_url": f"https://playtambola.live/{i}",
            "http_status": 200,
            "page_title": "Page",
            "headings": [],
            "meta_robots": [],
            "internal_links": [],
            "outbound_links": [],
            "images": [],
            "main_text": "Useful content",
            "word_count": 2,
            "content_fingerprint": "a" * 64,
            "fetched_at": datetime.now(UTC),
        }
        for i in range(23)
    ]
    evidence = CrawlResponse(
        requested_url="https://playtambola.live/",
        pages=pages,
        failures=[],
        request_count=23,
        elapsed_ms=10,
        stop_reason="discovery_exhausted",
        discovered_count=23,
    )
    sizes = []
    calls = []

    async def crawl(*args):
        return evidence

    async def analyze(payload, request):
        sizes.append(len(payload.crawl_evidence.pages))
        calls.append(payload.modules)
        assert bool(payload.search_query_page_evidence) == (
            str(payload.crawl_evidence.requested_url).endswith("/10")
        )
        assert payload.crawl_evidence.requested_url == str(
            payload.crawl_evidence.pages[0].final_url
        )

        class Result:
            failures = ()
            technical = SimpleNamespace(
                model_dump=lambda **kwargs: {
                    "findings": [{"title": "Check"}],
                    "summary": "Done",
                }
            )

        result = Result()
        if "structured" in payload.modules:
            start = str(payload.crawl_evidence.requested_url).rsplit("/", 1)[-1]
            if start == "0" and "technical" in payload.modules:
                result.failures = (
                    ModuleFailure(
                        module="structured", status_code=503, reason="Worker busy"
                    ),
                )
            elif start == "10":
                result.failures = (
                    ModuleFailure(
                        module="structured", status_code=422, reason="Invalid evidence"
                    ),
                )
            else:
                result.structured = SimpleNamespace(
                    model_dump=lambda **kwargs: {"findings": []}
                )
        return result

    payload = AuditWorkflowRequest(
        crawl_request=CrawlRequest(
            url="https://playtambola.live/", full_site=True, max_pages=500, max_depth=50
        ),
        modules=["technical", "structured"] if recover else ["technical"],
        search_query_page_evidence=[
            {
                "query": "tambola rules",
                "page_url": "https://playtambola.live/12",
                "provider_name": "Search Console",
                "observed_at": datetime.now(UTC),
                "evidence_status": "provider_reported",
                "clicks": 4,
                "impressions": 20,
                "average_position": 3.5,
            }
        ],
    )
    report = asyncio.run(audit_site(payload, None, crawl, analyze))
    assert sizes == ([10, 10, 10, 3] if recover else [10, 10, 3])
    assert report.pages_collected == 23
    assert report.status == ("partial" if recover else "completed")
    assert len(report.technical["findings"]) == 4
    assert report.site_comparisons["pages_compared"] == 23
    assert report.answer_readiness.successful_pages == 23
    assert report.answer_readiness.pages_with_evidence == 0
    if recover:
        assert calls[1] == ["structured"]
        assert [failure["batch_index"] for failure in report.failures] == [2]
        assert report.coverage["modules"]["structured"]["successful_batch_indices"] == [
            1,
            3,
        ]
        from sga.markdown_report import render_markdown

        markdown = render_markdown({"report": report.model_dump(mode="json")})
        assert "structured · Batch 2" in markdown
        assert "13 / 23" in markdown
        assert "tambola rules" in markdown and r"| 4 | 20 | 3\.5 |" in markdown


def test_large_site_report_storage_is_lossless_and_bounded():
    from sga.report_storage import pack_report, unpack_report

    report = {"full_site": True, "technical": {"evidence": "abc" * 8_100_000}}
    packed = pack_report(report)
    assert packed["sga_storage_encoding"] == "zlib-base64-v1"
    assert unpack_report(packed) == report
    with pytest.raises(ValueError):
        pack_report({"technical": report["technical"]})
    with pytest.raises(ValueError):
        unpack_report({"sga_storage_encoding": "zlib-base64-v1", "data": "invalid"})


@pytest.mark.asyncio
async def test_full_site_exports_confirmed_and_unresolved_internal_links(
    monkeypatch, tmp_path
):
    from sga import history
    from sga.audit_workflow import AuditWorkflowRequest
    from sga.handoff_verification import verification_urls, verify_handoff
    from sga.link_audit.engine import LinkIntelligenceEngine
    from sga.link_audit.schemas import LinkAuditRequest
    from sga.report_summary import summarize
    from sga.site_audit import audit_site

    root = "https://playtambola.live/"
    requested = []
    fixed = False

    async def resolve(host):
        return ["8.8.8.8"]

    def respond(request):
        path = request.url.path
        requested.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if path == "/app-guide":
            return httpx.Response(301, headers={"location": "/retired"})
        if path == "/retired":
            return httpx.Response(404, text="Retired guide")
        if path == "/slow":
            raise httpx.ReadTimeout("Fixture timeout", request=request)
        if path == "/application-guide":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=(
                    '<link rel="canonical" href="/application-guide"><main>Current guide</main>'
                ),
            )
        assert path == "/"
        old_link = "/application-guide" if fixed else "/app-guide"
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=(
                f'<main><a href="{old_link}">Old guide</a>'
                '<a href="/application-guide">Current guide</a>'
                '<a href="/slow">Slow page</a></main>'
            ),
        )

    crawler = WebsiteCrawler(
        Settings(_env_file=None),
        resolver=resolve,
        transport=httpx.MockTransport(respond),
    )

    async def crawl(payload, request):
        return await crawler.crawl(payload)

    async def analyze(payload, request):
        evidence = payload.crawl_evidence
        links = LinkIntelligenceEngine().analyze(
            evidence, LinkAuditRequest(crawl_evidence=evidence)
        )
        return SimpleNamespace(links=links, failures=[])

    result = await audit_site(
        AuditWorkflowRequest(
            crawl_request=CrawlRequest(url=root, full_site=True),
            modules=["links"],
        ),
        None,
        crawl,
        analyze,
    )
    report = result.model_dump(mode="json")
    assert requested.count("/slow") == 2
    assert report["internal_link_check"] == {
        "source_pages": 2,
        "working": 1,
        "confirmed_broken": 1,
        "unresolved": 1,
    }
    [change] = report["broken_link_changes"]
    assert change["url"] == root + "app-guide"
    assert change["final_url"] == root + "retired"
    assert change["status"] == 404
    assert change["candidate"] == root + "application-guide"
    assert change["links"][0]["source"] == root
    assert change["links"][0]["crawl_ref"].startswith("crawl.pages[")
    assert change["target_crawl_ref"].startswith("crawl.failures[")

    actions = {a["rule_id"]: a for a in summarize(report)["actions"]}
    assert actions["LINK_CONFIRMED_BROKEN_TARGET"]["ready_urls"] == [root]
    assert actions["LINK_TARGET_REVIEW"]["review_urls"] == [root]
    assert actions["LINK_TARGET_REVIEW"]["ready_urls"] == []

    async def get_run(run_id, request, response):
        return {"run_id": str(run_id), "requested_url": root, "report": report}

    monkeypatch.setattr(history, "get_run", get_run)
    response = await history.download_markdown("controlled-local-links", None, None)
    markdown = response.body.decode()
    (tmp_path / "controlled-local-links.md").write_text(markdown, encoding="utf-8")
    assert "HTTP 404 · https://playtambola\\.live/app\\-guide" in markdown
    assert "Final URL · https://playtambola\\.live/retired" in markdown
    assert "Replacement crawl evidence" in markdown
    assert "1 working, 1 confirmed broken, 1 unresolved (Review Only)" in markdown
    assert "Review Only** · https://playtambola\\.live/" in markdown
    assert "timeout" in markdown and "HTTP 200" in markdown

    fixed = True
    verified = await verify_handoff(
        SimpleNamespace(
            saved={"run_id": "controlled-local-links", "report": report},
            urls=verification_urls([change]),
            baselines={},
            keyword_pairs=[],
        ),
        None,
        crawl,
    )
    assert verified.status == "completed"
    assert {row["check"] for row in verified.handoff_verification} == {
        "Source link · Old guide",
        "Replacement HTTP 200",
    }


def test_internal_link_evidence_keeps_blocked_and_unchecked_targets_under_review():
    from sga.website_handoff import internal_link_check

    root = "https://playtambola.live/"
    source = SimpleNamespace(
        final_url=root,
        http_status=200,
        canonical_url=root,
        internal_links=[
            SimpleNamespace(
                url=root + path, raw_destination="/" + path, anchor_text=path
            )
            for path in ("blocked", "unchecked", "gone")
        ],
    )
    failure = SimpleNamespace(
        url=root + "blocked", code="robots_disallowed", http_status=None
    )
    gone = SimpleNamespace(
        url=root + "gone", code="unsupported_content_type", http_status=410
    )
    changes, findings, coverage = internal_link_check(
        SimpleNamespace(pages=[source], failures=[failure, gone])
    )
    assert coverage["unresolved"] == 2
    assert changes[0]["candidate"] is None
    confirmed = next(f for f in findings if f["status"] == "verified")
    assert "Remove the broken hyperlink" in confirmed["recommendation"]
    assert {
        f["evidence"][1]["observed"]["outcome"]
        for f in findings
        if f["status"] == "unverified"
    } == {"robots_disallowed", "not_checked"}


@pytest.mark.asyncio
async def test_full_site_exports_and_rechecks_canonical_indexability(
    monkeypatch, tmp_path
):
    from sga import history
    from sga.audit_workflow import AuditWorkflowRequest
    from sga.report_summary import summarize
    from sga.site_audit import audit_site
    from sga.technical_audit.engine import TechnicalAuditEngine

    root = "https://playtambola.live/"
    corrected = False
    requests = []

    async def resolve(host):
        return ["8.8.8.8"]

    def respond(request):
        path = request.url.path
        requests.append(str(request.url))
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if path == "/slow":
            raise httpx.ReadTimeout("Fixture timeout", request=request)
        if path == "/gone":
            return httpx.Response(410, text="Gone")
        if path == "/retired":
            return httpx.Response(302, headers={"location": "/gone"})
        headers = {"content-type": "text/html"}
        documents = {
            "/": '<link rel="canonical" href="/">',
            "/broken": '<link rel="canonical" href="/healed">'
            if corrected
            else '<link rel="canonical" href="/retired">',
            "/conflict": '<link rel="canonical" href="/">',
            "/points-noindex": '<link rel="canonical" href="/excluded">',
            "/excluded": '<link rel="canonical" href="/excluded"><meta name="Googlebot" content=" NoIndex, follow ">',
            "/unresolved": '<link rel="canonical" href="/slow">',
            "/healed": '<link rel="canonical" href="/healed">',
            "/syndicated": '<link rel="canonical" href="https://publisher.example/article">',
        }
        if path == "/conflict":
            headers["link"] = '</healed>; title="one, two"; rel="canonical"'
        if path == "/excluded":
            headers["x-robots-tag"] = "googlebot: NoIndex, follow"
        links = "".join(
            f'<a href="{p}">{p}</a>' for p in (*documents, "/retired", "/slow")
        )
        return httpx.Response(
            200,
            headers=headers,
            text=(
                f"<html><head>{documents[path]}</head><body>{links if path == '/' else 'Fixture page'}</body></html>"
            ),
        )

    crawler = WebsiteCrawler(
        Settings(_env_file=None),
        resolver=resolve,
        transport=httpx.MockTransport(respond),
    )
    payload = AuditWorkflowRequest(
        crawl_request=CrawlRequest(url=root, full_site=True, fresh=True),
        modules=["technical"],
        indexability_intent=[
            {
                "page_url": root + "broken",
                "canonical_target": root + "healed",
                "indexable": True,
                "evidence_reference": "Approved migration plan",
            },
            {
                "page_url": root + "excluded",
                "indexable": False,
                "evidence_reference": "Approved exclusion policy",
            },
            {
                "page_url": root + "syndicated",
                "canonical_target": "https://publisher.example/article",
                "evidence_reference": "Approved syndication policy",
            },
        ],
        url_inspection_evidence=[
            {
                "page_url": root,
                "inspected_at": "2026-12-10T10:00:00Z",
                "verdict": "PASS",
                "coverage_state": "Submitted and indexed",
                "evidence_reference": "Fixture URL Inspection record",
            }
        ],
    )

    async def crawl(request, _):
        return await crawler.crawl(request)

    async def analyze(payload, _):
        return SimpleNamespace(
            technical=TechnicalAuditEngine().analyze(payload.crawl_evidence),
            failures=[],
        )

    async def audit():
        return (await audit_site(payload, None, crawl, analyze)).model_dump(mode="json")

    async def export(report, name):
        async def get_run(run_id, request, response):
            return {"run_id": str(run_id), "requested_url": root, "report": report}

        monkeypatch.setattr(history, "get_run", get_run)
        response = await history.download_markdown(name, None, None)
        markdown = response.body.decode()
        (tmp_path / f"{name}.md").write_text(markdown, encoding="utf-8")
        return markdown

    before = await audit()
    actions = {a["rule_id"]: a for a in summarize(before)["actions"]}
    assert actions["CANONICAL_TARGET_MISSING"]["ready_urls"] == [root + "broken"]
    assert actions["CANONICAL_CONFLICT"]["review_urls"] == [root + "conflict"]
    assert actions["CANONICAL_TARGET_EXCLUDED"]["review_urls"] == [
        root + "points-noindex"
    ]
    assert actions["CANONICAL_TARGET_UNRESOLVED"]["review_urls"] == [
        root + "unresolved"
    ]
    observations = {
        r["declaring_url"]: r for r in before["canonical_indexability"]["observations"]
    }
    assert observations[root]["conditions"] == ["healthy_self_canonical"]
    assert observations[root + "excluded"]["conditions"] == ["intentional_noindex"]
    assert observations[root + "syndicated"]["conditions"] == [
        "intentional_cross_domain"
    ]
    assert not any("publisher.example" in requested for requested in requests)
    [missing] = observations[root + "broken"]["targets"]
    assert (missing["target"], missing["final_url"], missing["http_status"]) == (
        root + "retired",
        root + "gone",
        410,
    )
    assert missing["crawl_ref"].startswith("crawl.failures[")
    assert {
        d["source"] for d in observations[root + "conflict"]["canonical_declarations"]
    } == {"HTML link rel=canonical", "HTTP Link header"}
    [excluded] = observations[root + "points-noindex"]["targets"]
    assert excluded["robots"] == [
        {"source": "HTML meta name=Googlebot", "value": " NoIndex, follow "},
        {"source": "HTTP X-Robots-Tag", "value": "googlebot: NoIndex, follow"},
    ]
    markdown = await export(before, "canonical-before")
    assert (
        "crawled"
        not in markdown.split("## Google Search Console URL Inspection", 1)[1].split(
            "##", 1
        )[0]
    )
    assert (
        "Submitted and indexed"
        in markdown.split("## Google Search Console URL Inspection", 1)[1]
    )
    assert (
        "Submitted and indexed"
        not in markdown.split("## Google Search Console URL Inspection", 1)[0]
    )
    assert "Ready to Implement** · https://playtambola\\.live/broken" in markdown
    assert "HTTP Link header" in markdown and "NoIndex, follow" in markdown

    corrected = True
    after = await audit()
    after_actions = {a["rule_id"] for a in summarize(after)["actions"]}
    assert "CANONICAL_TARGET_MISSING" not in after_actions
    fixed = next(
        r
        for r in after["canonical_indexability"]["observations"]
        if r["declaring_url"] == root + "broken"
    )
    [target] = fixed["targets"]
    assert target["target"] == target["final_url"] == root + "healed"
    assert target["http_status"] == 200 and not target["robots_rules"]
    after_markdown = await export(after, "canonical-after")
    assert "Canonical target returns HTTP 404 or 410" not in after_markdown
    assert (
        "Approved canonical verified · https://playtambola\\.live/broken"
        in after_markdown
    )
    no_inspection = await export(
        dict(after, url_inspection_evidence=[]), "without-inspection"
    )
    assert (
        "Not Assessed. This run received no URL Inspection evidence." in no_inspection
    )
    assert "Submitted and indexed" not in no_inspection


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "success",
        "header_timeout",
        "body_timeout",
        "disallow",
        "page_headers",
        "page_body",
    ],
)
async def test_fetch_diagnostics_in_technical_markdown(case, monkeypatch):
    from sga import history
    from sga.audit_workflow import AuditWorkflowRequest
    from sga.site_audit import audit_site
    from sga.technical_audit.engine import TechnicalAuditEngine

    root = "https://playtambola.live/"
    requested = []

    class TimedOutBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"User-agent: *\n"
            raise httpx.ReadTimeout("private-body-error")

    async def resolve(host):
        return ["8.8.8.8"]

    async def respond(request):
        path = request.url.path
        requested.append(path)
        if path == "/robots.txt":
            trace = request.extensions["trace"]
            if case in {"header_timeout", "body_timeout"}:
                await trace(
                    "http11.send_request_body.complete",
                    {"unused": "private-trace-data"},
                )
                if case == "header_timeout":
                    await trace("http11.receive_response_headers.failed", {})
                    raise httpx.ReadTimeout("private-header-error", request=request)
                await trace("http11.receive_response_headers.complete", {})
                return httpx.Response(200, stream=TimedOutBody())
            directives = "Disallow: /" if case == "disallow" else "Allow: /"
            if case == "success":
                await trace("http11.receive_response_body.complete", {})
            return httpx.Response(
                200,
                headers={"set-cookie": "private-cookie=value"},
                text=f"User-agent: *\n{directives}\nSitemap: {root}sitemap.xml\n# private-robots-body",
            )
        if path == "/sitemap.xml":
            return httpx.Response(
                200, text=f"<urlset><url><loc>{root}</loc></url></urlset>"
            )
        if case == "page_body" and path == "/":
            return httpx.Response(
                302, headers={"location": "/home?secret=private-token"}
            )
        if case in {"page_headers", "page_body"}:
            trace = request.extensions["trace"]
            await trace("http11.send_request_body.complete", {})
            if case == "page_headers":
                await trace("http11.receive_response_headers.failed", {})
                raise httpx.ReadTimeout("private-header-error", request=request)
            assert path == "/home"
            await trace("http11.receive_response_headers.complete", {})
            return httpx.Response(200, stream=TimedOutBody())
        assert path == "/"
        return httpx.Response(
            200, text="<html>Home</html>", headers={"content-type": "text/html"}
        )

    crawler = WebsiteCrawler(
        Settings(_env_file=None),
        resolver=resolve,
        transport=httpx.MockTransport(respond),
    )

    async def crawl(payload, request):
        return await crawler.crawl(payload)

    async def analyze(payload, request):
        return SimpleNamespace(
            technical=TechnicalAuditEngine().analyze(payload.crawl_evidence),
            failures=[],
        )

    result = await audit_site(
        AuditWorkflowRequest(
            crawl_request=CrawlRequest(url=root, full_site=True), modules=["technical"]
        ),
        None,
        crawl,
        analyze,
    )
    report = result.model_dump(mode="json")
    diagnostics = report["coverage"]["robots_attempts"]

    async def get_run(run_id, request, response):
        return {"requested_url": root, "run_id": str(run_id), "report": report}

    monkeypatch.setattr(history, "get_run", get_run)
    markdown = (
        await history.download_markdown("robots-fixture", None, None)
    ).body.decode()
    assert "Robots.txt fetch diagnostics" in markdown
    assert all(row["elapsed_ms"] >= 0 for row in diagnostics)
    assert not any("private-" in str(row) for row in diagnostics)
    assert "private-" not in markdown

    if case.endswith("timeout"):
        assert requested == ["/robots.txt", "/robots.txt"]
        assert result.pages_collected == 0
        assert [row["retry_count"] for row in diagnostics] == [0, 1]
        assert {row["exception_type"] for row in diagnostics} == {"ReadTimeout"}
        assert {row["http_status"] for row in diagnostics} == (
            {None} if case == "header_timeout" else {200}
        )
        stage = (
            "send_request_body"
            if case == "header_timeout"
            else "receive_response_headers"
        )
        assert {row["last_completed_stage"] for row in diagnostics} == {
            "http11." + stage
        }
        assert "Crawl stopped because robots.txt could not be verified." in markdown
        assert "Verified robots.txt policy disallowed" not in markdown
    elif case in {"page_headers", "page_body"}:
        assert result.pages_collected == 0
        assert diagnostics[0]["http_status"] == 200
        attempts = report["coverage"]["page_attempts"]
        assert [row["retry_count"] for row in attempts] == [0, 1]
        assert all(row["elapsed_ms"] >= 0 for row in attempts)
        assert {row["exception_type"] for row in attempts} == {"ReadTimeout"}
        assert {row["http_status"] for row in attempts} == (
            {None} if case == "page_headers" else {200}
        )
        assert {row["final_url"] for row in attempts} == (
            {None} if case == "page_headers" else {root + "home"}
        )
        stage = (
            "send_request_body"
            if case == "page_headers"
            else "receive_response_headers"
        )
        assert {row["last_completed_stage"] for row in attempts} == {"http11." + stage}
        assert "Page fetch diagnostics" in markdown
        assert "ReadTimeout" in markdown
        assert "http11." + stage in markdown.replace(chr(92), "")
        assert "Crawl stopped because robots.txt could not be verified." not in markdown
    elif case == "disallow":
        assert requested == ["/robots.txt"]
        assert result.pages_collected == 0
        assert diagnostics[0]["http_status"] == 200
        assert diagnostics[0]["exception_type"] is None
        assert diagnostics[0]["last_completed_stage"] is None
        assert "Verified robots.txt policy disallowed crawling" in markdown
        assert "Crawl stopped because robots.txt could not be verified." not in markdown
    else:
        assert requested == ["/robots.txt", "/sitemap.xml", "/"]
        assert result.pages_collected == 1
        assert diagnostics[0]["http_status"] == 200
        assert diagnostics[0]["last_completed_stage"] == "http11.receive_response_body"
