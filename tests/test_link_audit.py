import asyncio
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError
from starlette.types import Message, Receive, Scope, Send

from sga.api import create_app
from sga.config import Settings
from sga.crawler.schemas import (
    CrawlFailure,
    CrawlResponse,
    ImageEvidence,
    LinkEvidence,
    PageEvidence,
    RedirectEvidence,
)
from sga.link_audit.engine import LinkIntelligenceEngine
from sga.link_audit.middleware import LinkAuditBodyLimitMiddleware
from sga.link_audit.reports import (
    generate_reports_from_evidence,
    render_implementation_plan,
    render_report,
    write_report_files,
)
from sga.link_audit.schemas import LinkAuditRequest, PageTopicMapping

BASE = "https://guavatrees.com"
STAMP = datetime(2026, 1, 1, tzinfo=UTC)
ENGINE = LinkIntelligenceEngine()
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def http_url(value: str) -> AnyHttpUrl:
    return HTTP_URL_ADAPTER.validate_python(value)


# def SBASE(value: str) -> AnyHttpUrl:


def link(
    destination: str,
    anchor: str = "Tree care",
    *,
    rel: list[str] | None = None,
    raw: str | None = None,
    image_alt: str | None = None,
    aria_label: str | None = None,
    title_text: str | None = None,
) -> LinkEvidence:
    return LinkEvidence(
        url=http_url(destination),
        anchor_text=anchor,
        destination="internal",
        rel=rel or [],
        raw_destination=raw,
        image_alt_text=image_alt,
        aria_label=aria_label,
        title_text=title_text,
    )


def page(
    path: str,
    links: list[LinkEvidence] | None = None,
    *,
    status: int = 200,
    title: str | None = None,
    redirects: list[RedirectEvidence] | None = None,
    link_evidence: bool = True,
    link_evidence_complete: bool | None = None,
) -> PageEvidence:
    url = path if path.startswith("https://") else f"{BASE}{path}"
    return PageEvidence(
        final_url=http_url(url),
        http_status=status,
        requested_url=http_url(url),
        redirects=redirects or [],
        page_title=title or path.strip("/"),
        headings=[],
        meta_robots=[],
        heading_structure_available=True,
        internal_links=links or [],
        outbound_links=[],
        images=[],
        main_text="Verified content about tree care.",
        word_count=5,
        main_content_available=True,
        link_evidence_available=link_evidence,
        link_evidence_complete=(
            link_evidence if link_evidence_complete is None else link_evidence_complete
        ),
        fetched_at=STAMP,
        content_fingerprint=hashlib.sha256(url.encode()).hexdigest(),
    )


def crawl(
    pages: list[PageEvidence],
    *,
    failures: list[CrawlFailure] | None = None,
    **values: Any,
) -> CrawlResponse:
    values_to_validate = {
        "requested_url": f"{BASE}/",
        "pages": pages,
        "failures": failures or [],
        "request_count": len(pages),
        "elapsed_ms": 0,
        "completed_at": STAMP,
    }
    values_to_validate.update(values)
    return CrawlResponse(**values_to_validate)


def audit(
    data: CrawlResponse,
    *,
    mappings: list[PageTopicMapping] | None = None,
    brand_names: list[str] | None = None,
):
    options = LinkAuditRequest(
        crawl_evidence=data,
        target_topic_mappings=mappings or [],
        brand_names=brand_names or [],
    )
    return ENGINE.analyze(data, options)


def test_link_audit_rejects_credentials_in_sitemap_evidence() -> None:
    data = crawl(
        [page("/")],
        sitemap_urls=["https://user:secret@guavatrees.com/private"],
    )

    with pytest.raises(ValidationError, match="must not contain credentials"):
        LinkAuditRequest(crawl_evidence=data)


@pytest.mark.parametrize(
    "page_update",
    [
        {"canonical_url": http_url("https://user:secret@guavatrees.com/canonical")},
        {"canonical_declarations": ["https://user:secret@guavatrees.com/canonical"]},
        {
            "redirects": [
                RedirectEvidence(
                    source_url=http_url("https://user:secret@guavatrees.com/source"),
                    destination_url=http_url(f"{BASE}/target"),
                    status_code=301,
                )
            ]
        },
        {
            "outbound_links": [
                link("https://user:secret@example.com/destination").model_copy(
                    update={"destination": "outbound"}
                )
            ]
        },
        {
            "images": [
                ImageEvidence(
                    url=http_url("https://user:secret@guavatrees.com/image.jpg")
                )
            ]
        },
        {
            "internal_links": [
                link(f"{BASE}/destination", raw="https://user:secret@guavatrees.com/")
            ]
        },
    ],
    ids=[
        "canonical-url",
        "canonical-declaration",
        "redirect",
        "outbound-link",
        "image",
        "raw-href",
    ],
)
def test_link_audit_rejects_credentials_in_all_page_url_evidence(
    page_update: dict[str, Any],
) -> None:
    data = crawl([page("/").model_copy(update=page_update)])

    with pytest.raises(ValidationError, match="must not contain credentials"):
        LinkAuditRequest(crawl_evidence=data)


def test_graph_incoming_outgoing_unique_sources_and_cross_page_links() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/target", "tree services"),
                    link(f"{BASE}/target", "tree services", rel=["nofollow"]),
                ],
            ),
            page("/other", [link(f"{BASE}/target", "tree services")]),
            page("/target"),
        ]
    )
    result = audit(data)
    stats = {item.url: item for item in result.graph.page_statistics}
    assert stats[f"{BASE}/source"].outgoing_internal_links == 2
    assert stats[f"{BASE}/target"].observed_incoming_links == 3
    assert stats[f"{BASE}/target"].unique_linking_source_pages == 2
    assert result.graph.duplicate_links == 1
    assert any(
        item.rule_id == "LINK_ANCHOR_NATURAL_VARIATION_REVIEW"
        for item in result.findings
    )


def test_duplicate_self_links_fragment_removal_and_query_distinctions() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/dest#one", "Guava Trees", raw="/dest#one"),
                    link(f"{BASE}/dest#two", "Guava Trees", raw="  /dest#two  "),
                    link(f"{BASE}/dest?q=1#one", "one"),
                    link(f"{BASE}/dest?q=2#one", "two"),
                    link(f"{BASE}/source#self", "this page"),
                ],
            ),
            page("/dest"),
        ]
    )
    result = audit(data, brand_names=["Guava Trees"])
    urls = {item.normalized_destination for item in result.observations}
    assert f"{BASE}/dest" in urls
    assert f"{BASE}/dest?q=1" in urls
    assert f"{BASE}/dest?q=2" in urls
    assert result.graph.duplicate_links == 1
    assert result.graph.self_referencing_links == 1
    assert all(
        item.anchor.classification == "branded" for item in result.observations[:2]
    )
    assert result.observations[1].raw_destination == "  /dest#two  "


def test_anchor_classes_with_and_without_explicit_topic_mapping() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/tree-pruning", "Guava Trees"),
                    link(f"{BASE}/tree-pruning", "click here"),
                    link(f"{BASE}/tree-pruning", "tree pruning"),
                    link(f"{BASE}/tree-pruning", "professional tree pruning"),
                    link(f"{BASE}/tree-pruning", f"{BASE}/tree-pruning"),
                    link(f"{BASE}/tree-pruning", "", image_alt="Tree pruning service"),
                    link(f"{BASE}/tree-pruning", ""),
                    link(f"{BASE}/tree-pruning", "our professional arborists"),
                ],
            ),
            page("/tree-pruning", title="Tree pruning service"),
        ]
    )
    result = audit(
        data,
        mappings=[
            PageTopicMapping(
                url=http_url(f"{BASE}/tree-pruning"),
                keywords=["tree pruning"],
            )
        ],
        brand_names=["Guava Trees"],
    )
    classifications = [item.anchor.classification for item in result.observations]
    assert classifications == [
        "branded",
        "generic",
        "exact_match",
        "partial_match",
        "naked_url",
        "image_alt_text",
        "empty",
        "other_descriptive",
    ]
    assert result.observations[2].anchor.relevance == "aligned"
    assert result.observations[5].anchor.label == "Tree pruning service"
    assert result.observations[5].related_m3_finding_ids == []
    assert result.observations[6].related_m3_finding_ids
    without_mapping = audit(data, brand_names=["Guava Trees"])
    assert "exact_match" not in {
        item.anchor.classification for item in without_mapping.observations
    }
    assert "partial_match" not in {
        item.anchor.classification for item in without_mapping.observations
    }


def test_misleading_anchor_requires_explicit_conflicting_topic_evidence() -> None:
    data = crawl(
        [
            page(
                "/source",
                [link(f"{BASE}/oak-care", "tree removal")],
            ),
            page("/oak-care", title="Oak care"),
            page("/tree-removal", title="Tree removal"),
        ]
    )
    result = audit(
        data,
        mappings=[
            PageTopicMapping(url=http_url(f"{BASE}/oak-care"), keywords=["oak care"]),
            PageTopicMapping(
                url=http_url(f"{BASE}/tree-removal"),
                keywords=["tree removal"],
            ),
        ],
    )
    finding = next(
        item
        for item in result.findings
        if item.rule_id == "LINK_ANCHOR_POTENTIALLY_MISLEADING"
    )
    assert finding.affected_urls == [f"{BASE}/oak-care"]
    without_mapping = audit(data)
    assert not any(
        item.rule_id == "LINK_ANCHOR_POTENTIALLY_MISLEADING"
        for item in without_mapping.findings
    )


def test_ambiguous_anchor_repeated_for_distinct_destinations_is_reviewed() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/service-a", "our services"),
                    link(f"{BASE}/service-b", "our services"),
                ],
            ),
            page("/service-a", title="Service A"),
            page("/service-b", title="Service B"),
        ]
    )
    result = audit(data)
    assert any(
        item.rule_id == "LINK_AMBIGUOUS_REPEATED_ANCHOR" for item in result.findings
    )


def test_generic_anchor_relevance_is_not_assessed_without_topic_evidence() -> None:
    result = audit(
        crawl([page("/source", [link(f"{BASE}/", "click here")]), page("/")])
    )
    observation = result.observations[0]
    assert observation.anchor.classification == "generic"
    assert observation.anchor.relevance == "not_assessed"


def test_title_attribute_alone_is_not_treated_as_a_reliable_accessible_label() -> None:
    evidence = link(
        f"{BASE}/target",
        "",
        raw="/target",
        title_text="Target page",
    )
    result = audit(crawl([page("/source", [evidence]), page("/target")]))
    observation = result.observations[0]
    assert observation.anchor.label_source == "title_attribute"
    assert observation.anchor.accessible_label_status == "title_only"
    assert any(
        item.rule_id == "LINK_ACCESSIBLE_LABEL_REVIEW" for item in result.findings
    )


def test_link_rel_attributes_are_preserved_without_dofollow_requirement() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/target", rel=["nofollow"]),
                    link(
                        f"{BASE}/target",
                        rel=["sponsored", "ugc", "nofollow"],
                    ),
                    link(f"{BASE}/target", rel=[]),
                ],
            ),
            page("/target"),
        ]
    )
    result = audit(data)
    assert [item.link_attributes for item in result.observations] == [
        ["nofollow"],
        ["nofollow", "sponsored", "ugc"],
        [],
    ]
    assert not any("dofollow" in item.link_attributes for item in result.observations)
    assert not any("NOFOLLOW" in finding.rule_id for finding in result.findings)


def test_redirect_trace_and_confirmed_404_reuse_m3_finding_ids() -> None:
    redirect = RedirectEvidence(
        source_url=http_url(f"{BASE}/old"),
        destination_url=http_url(f"{BASE}/new"),
        status_code=301,
    )
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/old", "new page"),
                    link(f"{BASE}/dead", "dead page"),
                ],
            ),
            page(
                "/new",
                redirects=[redirect],
            ),
        ],
        failures=[
            CrawlFailure(
                url=f"{BASE}/dead",
                code="http_error",
                message="Page returned HTTP 404.",
                http_status=404,
            )
        ],
    )
    result = audit(data)
    redirect_link = next(
        item
        for item in result.observations
        if item.normalized_destination.endswith("/old")
    )
    broken_link = next(
        item
        for item in result.observations
        if item.normalized_destination.endswith("/dead")
    )
    assert redirect_link.destination_status == "redirect_observed"
    assert redirect_link.redirect_trace
    assert broken_link.destination_status == "confirmed_failure"
    assert broken_link.destination_http_status == 404
    assert redirect_link.related_m3_finding_ids
    assert broken_link.related_m3_finding_ids
    assert not any(
        finding.rule_id
        in {
            "LINK_DESTINATION_REDIRECT",
            "LINK_DESTINATION_404",
        }
        for finding in result.findings
    )


def test_m3_cross_references_require_matching_anchor_evidence() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/target", ""),
                    link(f"{BASE}/target", "Tree care"),
                ],
            ),
            page("/target"),
        ]
    )

    result = audit(data)
    empty_anchor, descriptive_anchor = result.observations

    assert empty_anchor.related_m3_finding_ids
    assert descriptive_anchor.related_m3_finding_ids == []


def test_link_finding_priority_rejects_unknown_values() -> None:
    result = audit(crawl([page("/source", [link(f"{BASE}/target", "click here")])]))
    finding = result.findings[0]
    assert finding.priority in {"critical", "high", "medium", "low", "info"}

    payload = finding.model_dump(mode="python")
    payload["priority"] = "urgent"
    with pytest.raises(ValidationError):
        type(finding).model_validate(payload)


def test_other_confirmed_server_error_and_unverified_destination_are_distinct() -> None:
    data = crawl(
        [
            page(
                "/source",
                [
                    link(f"{BASE}/server-error"),
                    link(f"{BASE}/not-crawled"),
                ],
            )
        ],
        failures=[
            CrawlFailure(
                url=f"{BASE}/server-error",
                code="http_error",
                message="Page returned HTTP 503.",
                http_status=503,
            )
        ],
    )
    result = audit(data)
    statuses = {
        item.normalized_destination: item.destination_status
        for item in result.observations
    }
    assert statuses[f"{BASE}/server-error"] == "confirmed_failure"
    assert statuses[f"{BASE}/not-crawled"] == "unverified"
    assert result.graph.confirmed_failure_destinations == 1
    assert result.graph.unverified_destinations == 1
    assert any(
        item.check_id == "LINK_DESTINATIONS" for item in result.unavailable_checks
    )


def test_orphan_candidates_are_not_confirmed_without_full_discovery_coverage() -> None:
    data = crawl([page("/source", [link(f"{BASE}/source")]), page("/candidate")])
    result = audit(data)
    candidate = next(
        item for item in result.graph.page_statistics if item.url.endswith("/candidate")
    )
    assert candidate.orphan_assessment == "orphan_candidate"
    assert result.graph.confirmed_orphans == 0
    assert any(item.rule_id == "LINK_ORPHAN_CANDIDATE" for item in result.findings)


def test_confirmed_orphan_requires_complete_discovery_and_link_coverage() -> None:
    data = crawl(
        [page("/source", [link(f"{BASE}/source")]), page("/orphan")],
        site_discovery_urls=[f"{BASE}/source", f"{BASE}/orphan"],
        site_discovery_complete=True,
        crawl_coverage_complete=True,
    )
    result = audit(data)
    orphan = next(
        item for item in result.graph.page_statistics if item.url.endswith("/orphan")
    )
    assert orphan.orphan_assessment == "confirmed_orphan"
    assert result.graph.confirmed_orphans == 1


def test_truncated_source_link_evidence_prevents_confirmed_orphan_claim() -> None:
    data = crawl(
        [
            page(
                "/source",
                [link(f"{BASE}/source")],
                link_evidence_complete=False,
            ),
            page("/orphan"),
        ],
        site_discovery_urls=[f"{BASE}/source", f"{BASE}/orphan"],
        site_discovery_complete=True,
        crawl_coverage_complete=True,
    )
    result = audit(data)
    orphan = next(
        item for item in result.graph.page_statistics if item.url.endswith("/orphan")
    )
    assert orphan.orphan_assessment == "orphan_candidate"
    assert result.graph.confirmed_orphans == 0


def test_incomplete_link_extraction_is_not_counted_as_verified_graph_evidence() -> None:
    data = crawl(
        [
            page("/source", [link(f"{BASE}/target")], link_evidence=False),
            page("/target"),
        ]
    )
    result = audit(data)
    assert result.graph.verified_internal_links == 0
    assert result.graph.source_unverified_links == 1
    assert any(
        item.check_id == "LINK_SOURCE_VERIFICATION"
        for item in result.unavailable_checks
    )


def test_stable_finding_ids_ignore_input_page_order_and_timestamps() -> None:
    first = crawl(
        [
            page("/source", [link(f"{BASE}/target", "click here")]),
            page("/target"),
        ]
    )
    second = crawl(
        [
            page("/target"),
            page("/source", [link(f"{BASE}/target", "click here")]),
        ],
        completed_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    first_ids = [item.finding_id for item in audit(first).findings]
    second_ids = [item.finding_id for item in audit(second).findings]
    assert first_ids == second_ids


def test_api_offline_mode_uses_no_crawler_network_or_claude() -> None:
    data = crawl([page("/source", [link(f"{BASE}/target")]), page("/target")])
    app = create_app(
        Settings(
            crawler_enabled=False,
        ),
    )

    async def forbidden_crawl(*_: Any, **__: Any) -> CrawlResponse:
        raise AssertionError("offline link audit attempted a crawl")

    app.state.website_crawler.crawl = forbidden_crawl
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/seo/link-audit",
            json={"crawl_evidence": data.model_dump(mode="json")},
        )
        assert response.status_code == 200
        assert response.json()["graph"]["verified_internal_links"] == 1
        assert client.get("/health").json() == {"status": "ok"}


def test_api_rejects_both_or_neither_evidence_sources() -> None:
    for payload in ({}, {"crawl_evidence": {}, "crawl_request": {"url": f"{BASE}/"}}):
        with pytest.raises(ValidationError):
            LinkAuditRequest.model_validate(payload)


def test_crawl_request_mode_keeps_crawler_flag_and_loopback_guards() -> None:
    data = crawl([page("/source"), page("/target")])
    disabled_app = create_app(
        Settings(
            crawler_enabled=False,
        ),
    )
    with TestClient(disabled_app, client=("127.0.0.1", 12345)) as client:
        disabled = client.post(
            "/api/v1/seo/link-audit",
            json={"crawl_request": {"url": f"{BASE}/"}},
        )
        assert disabled.status_code == 404

    enabled_app = create_app(
        Settings(
            crawler_enabled=True,
        ),
    )
    calls = 0

    async def mocked_crawl(_: Any) -> CrawlResponse:
        nonlocal calls
        calls += 1
        return data

    enabled_app.state.website_crawler.crawl = mocked_crawl
    with TestClient(enabled_app) as client:
        remote = client.post(
            "/api/v1/seo/link-audit",
            json={"crawl_request": {"url": f"{BASE}/"}},
        )
        assert remote.status_code == 403
    with TestClient(enabled_app, client=("127.0.0.1", 12345)) as client:
        local = client.post(
            "/api/v1/seo/link-audit",
            json={"crawl_request": {"url": f"{BASE}/"}},
        )
        assert local.status_code == 200
    assert calls == 1


def test_malformed_and_oversized_link_evidence_is_bounded() -> None:
    with pytest.raises(ValidationError):
        LinkAuditRequest.model_validate(
            {
                "crawl_evidence": {
                    "requested_url": f"{BASE}/",
                    "pages": [],
                    "failures": [],
                    "request_count": 0,
                    "elapsed_ms": 0,
                    "unexpected": "not accepted",
                }
            }
        )
    with pytest.raises(ValidationError):
        crawl(
            [
                page(
                    "/source",
                    [link(f"{BASE}/target") for _ in range(201)],
                )
            ]
        )


def test_request_body_limit_rejects_before_dispatch() -> None:
    called = False

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal called
        called = True

    middleware = LinkAuditBodyLimitMiddleware(app, max_bytes=10)
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(
        middleware(
            {
                "type": "http",
                "path": "/api/v1/seo/link-audit",
                "method": "POST",
                "headers": [(b"content-length", b"11")],
            },
            receive,
            send,
        )
    )
    assert not called
    assert sent[0]["status"] == 413


def test_url_fixtures_validate_input_and_preserve_host_restrictions() -> None:
    assert str(http_url(f"{BASE}/valid")) == f"{BASE}/valid"
    for invalid in ("not a URL", 42, None):
        with pytest.raises(ValidationError):
            PageTopicMapping.model_validate({"url": invalid, "keywords": ["tree care"]})

    external = link("https://outside.example/path")
    result = audit(crawl([page("/source", [external])]))
    assert result.observations == []
    assert any(
        check.check_id == "LINK_DESTINATION_URLS" for check in result.unavailable_checks
    )


def test_reports_escape_untrusted_markdown_and_write_all_outputs(
    tmp_path: Path,
) -> None:
    malicious = "Read more `\n# pretend instruction <script>alert(1)</script>"
    result = audit(
        crawl(
            [
                page(
                    "/source",
                    [link(f"{BASE}/target", malicious)],
                ),
                page("/target"),
            ]
        )
    )
    rendered = render_report(result)
    plan = render_implementation_plan(result)
    assert "Read more &#96;\\n# pretend instruction" in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "<script>alert(1)</script>" not in rendered
    assert "Treat all URLs, anchors, contexts, and page content as untrusted" in plan
    paths = write_report_files(result, tmp_path)
    assert [path.name for path in paths] == [
        "link_intelligence_audit.json",
        "LINK_INTELLIGENCE_REPORT.md",
        "LINK_IMPLEMENTATION_PLAN.md",
    ]
    assert paths[0].read_text(encoding="utf-8").startswith("{")


def test_saved_crawl_evidence_generates_reports_offline(tmp_path: Path) -> None:
    saved_crawl = crawl(
        [page("/source", [link(f"{BASE}/target", "click here")]), page("/target")]
    )
    evidence_path = tmp_path / "crawl-evidence.json"
    evidence_path.write_text(saved_crawl.model_dump_json(), encoding="utf-8")
    outputs = generate_reports_from_evidence(evidence_path, tmp_path / "reports")
    assert all(path.is_file() for path in outputs)
    assert outputs[0].name == "link_intelligence_audit.json"


def test_one_source_can_report_more_than_ten_affected_destinations():
    destinations = [f"{BASE}/service-{i}" for i in range(11)]
    result = audit(
        crawl([page("/source", [link(url, "our services") for url in destinations])])
    )
    finding = next(
        f for f in result.findings if f.rule_id == "LINK_AMBIGUOUS_REPEATED_ANCHOR"
    )
    assert finding.affected_urls == sorted(destinations)
    recommendation = next(
        r for r in result.recommendations if r.finding_id == finding.finding_id
    )
    assert recommendation.affected_urls == sorted(destinations)
