from sga.markdown_report import render_markdown
from sga.report_summary import csv_actions, summarize


def test_repeated_template_findings_group_and_keep_every_url():
    findings = [
        {
            "rule_id": "LINK_AMBIGUOUS_REPEATED_ANCHOR",
            "title": "Repeated label",
            "priority": "low",
            "status": "advisory",
            "affected_urls": [f"https://example.com/{i}"],
            "recommendation": "Review context",
        }
        for i in range(1000)
    ]
    report = {
        "status": "partial",
        "pages_collected": 203,
        "links": {"findings": findings, "batches": [{"graph": {"pages_analyzed": 10}}]},
        "structured": {"findings": [], "batches": [{"pages_audited": 10}]},
        "failures": [
            {
                "module": "structured",
                "status_code": 422,
                "reason": "Batch scope invalid",
            }
        ],
    }
    digest = summarize(report)
    assert digest["raw_finding_count"] == 1000 and digest["grouped_action_count"] == 1
    assert digest["actions"][0]["affected_url_count"] == 1000
    row = next(row for row in digest["coverage"] if row["module"] == "structured")
    assert row["page_responses_checked"] == 10 and row["status"] == "partial"
    markdown = render_markdown({"run_id": "abc", "report": report})
    assert len(markdown.encode()) < 45000
    assert "https://example\\.com/999" in markdown
    assert "Prioritized action plan" in markdown
    assert "Complete evidence and specialist data" not in markdown
    assert len(csv_actions(digest).splitlines()) == 1001


def test_grouped_markdown_keeps_distinct_url_evidence_and_gates_implementation():
    first_url = "https://example.com/first"
    second_url = "https://example.com/second"
    findings = [
        {
            "rule_id": "INDEX_RESPONSE_PROBLEM",
            "title": "Unexpected response",
            "status": "verified",
            "priority": "high",
            "affected_url": url,
            "evidence": [{"source": "page.http_status", "observed": observed}],
            "rationale": reason,
            "priority_justification": "An intended indexable page cannot be fetched.",
            "recommendation": "Restore the affected page.",
            "suggested_acceptance_test": verify,
        }
        for url, observed, reason, verify in [
            (
                first_url,
                "HTTP 404",
                "The first page is missing.",
                "Fetch the first page and verify HTTP 200.",
            ),
            (
                second_url,
                "HTTP 503",
                "The second page is unavailable.",
                "Fetch the second page and verify HTTP 200 after recovery.",
            ),
        ]
    ]
    report = {"full_site": True, "technical": {"findings": findings}}
    actions = summarize(report)["actions"]
    assert len(actions) == 1
    assert actions[0]["implementation_status"] == "Ready to Implement"
    output = render_markdown({"report": report}).split("## Action register", 1)[1]
    first, second = output.split("https://example\\.com/second")
    assert "https://example\\.com/first" in first
    assert "page\\.http\\_status · HTTP 404" in first and "HTTP 503" not in first
    assert "The first page is missing" in first and "Fetch the first page" in first
    assert "page\\.http\\_status · HTTP 503" in second and "HTTP 404" not in second
    assert "The second page is unavailable" in second and "after recovery" in second
    assert "An intended indexable page cannot be fetched" in output
    assert "Restore the affected page" in output

    findings[1]["evidence"] = []
    findings[1]["recommendation"] = "Restart the second page's service."
    output = render_markdown({"report": report})
    action = summarize(report)["actions"][0]
    assert action["implementation_status"] == "Mixed Readiness"
    assert action["ready_urls"] == [first_url]
    assert action["review_urls"] == [second_url]
    plan = output.split("## Prioritized action plan", 1)[1].split(
        "## Coverage and execution", 1
    )[0]
    ready, review = plan.split("### Priority manual reviews")
    assert "https://example\\.com/first" in ready
    assert "https://example\\.com/second" not in ready
    assert "Restore the affected page" in ready
    assert "https://example\\.com/second" in review
    assert "Capture a source and exact observation for this URL" in review
    assert "Restart the second page" not in output
    appendix = output.split("## Action register", 1)[1]
    assert "**Ready to Implement** · https://example\\.com/first" in appendix
    assert "**Review Only** · https://example\\.com/second" in appendix
    assert "[Full evidence appendix](#action-register)" in plan

    findings[0]["evidence"] = []
    output = render_markdown({"report": report})
    assert "No ready-to-implement fixes were identified in this run." in output
    assert "confirmed issue with incomplete implementation evidence" in output
    assert "Restore the affected page" not in output


def test_unknown_schema_and_repeated_passages_are_not_presented_as_verified_errors():
    report = {
        "structured": {
            "findings": [
                {
                    "rule_id": "SUBSET",
                    "title": "Schema.org type is outside the bundled subset",
                    "status": "verified",
                    "priority": "high",
                }
            ]
        },
        "content": {
            "findings": [
                {
                    "rule_id": "SITE_PASSAGES",
                    "title": "Repeated passage",
                    "priority": "high",
                }
            ]
        },
    }
    digest = summarize(report)
    schema = next(a for a in digest["actions"] if a["module"] == "structured")
    assert schema["evidence_label"] == "not_assessed" and schema["priority"] == "info"
    passage = next(a for a in digest["actions"] if a["module"] == "content")
    assert (
        passage["evidence_label"] == "advisory"
        and "author biographies" in passage["recommendation"]
    )


def test_keyword_filter_rejects_years_and_navigation_but_keeps_customer_phrases():
    from sga.keyword_audit.engine import _phrase_is_useful

    assert not _phrase_is_useful(["2025"])
    assert not _phrase_is_useful(["back", "to"])
    assert not _phrase_is_useful(["checklist"])
    assert _phrase_is_useful(["software", "development"])
    assert _phrase_is_useful(["security", "checklist"])


def test_specific_numeric_claims_are_quoted_without_calling_them_false():
    from test_advanced_content import make_crawl, make_page, make_request

    from sga.advanced_content.engine import ContentIntelligenceEngine

    page = make_page(
        text="AI-assisted delivery is 5x faster for typical projects. A particular case study reports 10x faster delivery under its own conditions."
    )
    crawl = make_crawl(page)
    result = ContentIntelligenceEngine().analyze(crawl, make_request(crawl))
    finding = next(f for f in result.findings if f.rule_id == "M6_CLAIM_REVIEW")
    assert (
        "5x" in finding.evidence[0].observed and "10x" in finding.evidence[0].observed
    )
    assert "not automatically contradictory" in finding.recommendation
    assert finding.status == "inferred"


def test_fetched_robots_and_sitemap_evidence_removes_missing_content_warning():
    from datetime import UTC, datetime

    from test_technical_audit import make_crawl, make_page

    from sga.crawler.schemas import RobotsPolicyEvidence, SitemapDocumentEvidence
    from sga.technical_audit.engine import TechnicalAuditEngine

    crawl = make_crawl([make_page()])
    crawl.robots_evidence = [
        RobotsPolicyEvidence(
            url="https://guavatrees.com/robots.txt",
            final_url="https://guavatrees.com/robots.txt",
            http_status=200,
            user_agent="SGA",
            content="User-agent: *\nAllow: /",
            captured_at=datetime.now(UTC),
        )
    ]
    crawl.sitemap_documents = [
        SitemapDocumentEvidence(
            url="https://guavatrees.com/sitemap.xml",
            http_status=200,
            parsed=True,
            page_urls=["https://guavatrees.com/"],
            child_sitemaps=[],
            sha256="a" * 64,
            captured_at=datetime.now(UTC),
        )
    ]
    audit = TechnicalAuditEngine().analyze(crawl)
    checks = {item.check_id for item in audit.unavailable_checks}
    assert "ROBOTS_TXT_POLICY" not in checks and "SITEMAP_COVERAGE" not in checks
    assert "SITEMAP_INDEX_COVERAGE" in checks


def test_markdown_names_each_requested_market_and_distinguishes_missing_evidence():
    report = {
        "source_status": {
            "competitors": {
                "requested_markets": [2840, 2356, 2784, 2682],
                "failed_markets": [
                    {"location_code": 2356, "reason": "Provider returned no candidates"}
                ],
            }
        },
        "competitors": {
            "batches": [
                {
                    "discovery_location_code": code,
                    "qualifications": [
                        {
                            "name": "example.org",
                            "classification": "unqualified",
                            "confidence": "insufficient",
                            "rationale": "Needs business context",
                        }
                    ],
                }
                for code in [2840, 2784, 2682]
            ]
        },
        "backlinks": {"observations": [{}], "summary": {}},
    }
    output = render_markdown({"report": report})
    assert "United States | completed | 1" in output
    assert "India | unavailable | Not assessed" in output
    assert "United Arab Emirates | completed | 1" in output
    assert "Saudi Arabia | completed | 1" in output
    assert "Provider observations analyzed: 1" in output
    assert "unqualified" in output
