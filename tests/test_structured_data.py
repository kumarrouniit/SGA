import hashlib
import json
import socket
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.advanced_content.engine import ContentIntelligenceEngine
from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    TrustAssessment,
)
from sga.api import create_app
from sga.config import Settings
from sga.crawler.schemas import (
    CrawlRequest,
    CrawlResponse,
    ImageEvidence,
    LinkEvidence,
    PageEvidence,
    StructuredMarkupEvidence,
    StructuredMarkupFormat,
)
from sga.crawler.service import FetchedPage, WebsiteCrawler
from sga.onpage_audit.engine import OnPageContentEngine
from sga.onpage_audit.schemas import (
    OnPageAuditRequest,
    OnPageEvidence,
    OnPageFinding,
)
from sga.structured_data.engine import StructuredDataEngine
from sga.structured_data.google_policy import (
    GOOGLE_POLICY_REVIEWED_AT,
    POLICY_REGISTRY,
    policy_is_stale,
)
from sga.structured_data.reports import (
    AUDIT_JSON,
    IMPLEMENTATION_PLAN,
    STRUCTURED_DATA_REPORT,
    render_structured_data_report,
    write_reports,
)
from sga.structured_data.schemas import (
    StructuredDataAuditRequest,
    StructuredDataAuditResponse,
    StructuredDataClaimAssessment,
    StructuredDataFinding,
)
from sga.structured_data.vocabulary import (
    PROPERTY_REGISTRY,
    TYPE_REGISTRY,
    VOCABULARY_REVIEWED_AT,
    is_subtype,
)

URL_ADAPTER = TypeAdapter(AnyHttpUrl)
OBSERVED_AT = datetime(2026, 10, 19, 8, 0, tzinfo=UTC)
PAGE_URL = "https://guavatrees.com/services/tree-care"


def _block(
    format_name: StructuredMarkupFormat,
    markup: str,
    *,
    block_index: int = 0,
    source_page_url: str = PAGE_URL,
) -> StructuredMarkupEvidence:
    digest = hashlib.sha256(
        f"{format_name}\0{block_index}\0{source_page_url}\0{markup}".encode()
    ).hexdigest()[:16]
    return StructuredMarkupEvidence(
        format=format_name,
        block_index=block_index,
        source_page_url=URL_ADAPTER.validate_python(source_page_url),
        source_ref=f"markup-{digest}",
        markup=markup,
    )


def _page(
    *blocks: StructuredMarkupEvidence,
    extraction_available: bool = True,
    truncated: bool = False,
    url: str = PAGE_URL,
    text: str = "Tree services in San Diego.",
    page_title: str | None = "Tree Care Services",
    headings: list[str] | None = None,
    main_content_available: bool = True,
    metadata_declarations_available: bool = False,
    title_declarations: list[str] | None = None,
    canonical_url: str | None = None,
    canonical_declarations: list[str] | None = None,
    internal_links: list[LinkEvidence] | None = None,
    outbound_links: list[LinkEvidence] | None = None,
    images: list[ImageEvidence] | None = None,
) -> PageEvidence:
    return PageEvidence(
        final_url=URL_ADAPTER.validate_python(url),
        requested_url=URL_ADAPTER.validate_python(url),
        http_status=200,
        page_title=page_title,
        title_declarations=title_declarations or [],
        metadata_declarations_available=metadata_declarations_available,
        headings=headings if headings is not None else ["Tree Care Services"],
        meta_robots=[],
        internal_links=internal_links or [],
        outbound_links=outbound_links or [],
        images=images or [],
        main_text=text,
        word_count=len(text.split()),
        main_content_available=main_content_available,
        fetched_at=OBSERVED_AT,
        content_fingerprint=hashlib.sha256(text.encode()).hexdigest(),
        canonical_url=URL_ADAPTER.validate_python(canonical_url)
        if canonical_url
        else None,
        canonical_declarations=canonical_declarations or [],
        structured_data_markup=list(blocks),
        structured_data_extraction_available=extraction_available,
        structured_data_markup_truncated=truncated,
        link_evidence_available=bool(internal_links or outbound_links),
        link_evidence_complete=bool(internal_links or outbound_links),
    )


def _crawl(page: PageEvidence) -> CrawlResponse:
    return CrawlResponse(
        requested_url=str(page.final_url),
        pages=[page],
        failures=[],
        request_count=1,
        elapsed_ms=1,
        completed_at=OBSERVED_AT,
    )


def _findings(
    audit: StructuredDataAuditResponse,
    rule_id: str,
) -> list[StructuredDataFinding]:
    return [finding for finding in audit.findings if finding.rule_id == rule_id]


def test_crawler_preserves_bounded_markup_fragments_without_html_document(
    tmp_path: Path,
) -> None:
    html = """
    <html><head>
      <script type="application/ld+json">{"@context":"https://schema.org","@type":"Person","name":"Ada"}</script>
      <script type="application/ld+json"></script>
    </head><body>
      <div itemscope itemtype="https://schema.org/Organization"><span itemprop="name">GT</span></div>
      <div vocab="https://schema.org/" typeof="Person"><span property="name">Ada</span></div>
      <p>ordinary page text</p>
    </body></html>
    """
    crawler = WebsiteCrawler(Settings(coordination_lock_file=tmp_path / "lock"))
    fetched = FetchedPage(
        requested_url=PAGE_URL,
        url=PAGE_URL,
        status=200,
        headers=httpx.Headers({"content-type": "text/html"}),
        body=html.encode(),
        redirects=[],
    )

    page, _ = crawler._extract(fetched)

    assert page.structured_data_extraction_available
    assert [block.format for block in page.structured_data_markup] == [
        "json_ld",
        "json_ld",
        "microdata",
        "rdfa",
    ]
    assert page.structured_data_markup[1].markup == ""
    assert all(len(block.markup) <= 20_000 for block in page.structured_data_markup)
    assert all("<html" not in block.markup for block in page.structured_data_markup)


def test_crawler_marks_block_count_and_fragment_size_truncation(
    tmp_path: Path,
) -> None:
    scripts = "".join(
        f'<script type="application/ld+json">{{"@type":"Person","name":"{index}"}}</script>'
        for index in range(41)
    )
    oversized_script = (
        '<script type="application/ld+json">' + "x" * 20_001 + "</script>"
    )
    crawler = WebsiteCrawler(Settings(coordination_lock_file=tmp_path / "lock"))

    blocks_page, _ = crawler._extract(
        FetchedPage(
            requested_url=PAGE_URL,
            url=PAGE_URL,
            status=200,
            headers=httpx.Headers({"content-type": "text/html"}),
            body=scripts.encode(),
            redirects=[],
        )
    )
    size_page, _ = crawler._extract(
        FetchedPage(
            requested_url=PAGE_URL,
            url=PAGE_URL,
            status=200,
            headers=httpx.Headers({"content-type": "text/html"}),
            body=oversized_script.encode(),
            redirects=[],
        )
    )

    assert len(blocks_page.structured_data_markup) == 40
    assert blocks_page.structured_data_markup_truncated
    assert size_page.structured_data_markup == []
    assert size_page.structured_data_markup_truncated


def test_jsonld_graph_multiple_types_nested_entities_and_cyclic_references() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@id": "#person-a",
                        "@type": ["Person", "Thing"],
                        "name": "A",
                        "knows": {"@id": "#person-b"},
                        "worksFor": {
                            "@type": "Organization",
                            "name": "Trees",
                        },
                    },
                    {
                        "@id": "#person-b",
                        "@type": "Person",
                        "name": "B",
                        "knows": {"@id": "#person-a"},
                    },
                ],
            }
        ),
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert len(audit.entities) == 3
    assert audit.entities[0].types == ["Person", "Thing"]
    assert audit.entities[0].source_refs == [block.source_ref]
    assert not _findings(audit, "ENTITY_REFERENCE_UNRESOLVED")
    assert not _findings(audit, "ENTITY_IDENTIFIER_CONFLICT")


def test_jsonld_malformed_block_does_not_discard_valid_block() -> None:
    invalid = _block("json_ld", '{"@context":"https://schema.org",')
    valid = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Person","name":"Ada"}',
        block_index=1,
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(invalid, valid)))

    assert len(audit.entities) == 1
    parse_findings = _findings(audit, "JSONLD_PARSE_ERROR")
    assert len(parse_findings) == 1
    assert parse_findings[0].evidence_refs == [invalid.source_ref]


@pytest.mark.parametrize(
    ("markup", "rule_id"),
    [
        ("", "JSONLD_EMPTY_BLOCK"),
        ('"not an entity"', "JSONLD_TOP_LEVEL_SHAPE"),
        (
            '{"@context":"https://remote.invalid/context","@type":"Person"}',
            "JSONLD_CONTEXT_UNAVAILABLE",
        ),
    ],
)
def test_jsonld_empty_shape_and_unresolved_context_are_explicit(
    markup: str,
    rule_id: str,
) -> None:
    audit = StructuredDataEngine().analyze(_crawl(_page(_block("json_ld", markup))))

    assert _findings(audit, rule_id)


def test_jsonld_malformed_type_shape_is_reported() -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":3,"name":"Ada"}',
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert _findings(audit, "JSONLD_INVALID_TYPE_SHAPE")
    assert audit.entities == []


def test_jsonld_duplicate_keys_and_remote_context_never_trigger_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_connection(*args: object, **kwargs: object) -> None:
        raise AssertionError(
            "offline structured-data analysis attempted a network call"
        )

    monkeypatch.setattr(socket, "create_connection", reject_connection)
    duplicate = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Person","name":"A","name":"B"}',
    )
    remote_context = _block(
        "json_ld",
        '{"@context":"https://remote.invalid/context","@type":"Person","name":42}',
        block_index=1,
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(duplicate, remote_context)))

    assert _findings(audit, "JSONLD_PARSE_ERROR")
    assert _findings(audit, "JSONLD_CONTEXT_UNAVAILABLE")
    assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")


def test_jsonld_entity_and_property_depth_limits_abstain() -> None:
    deep_value: object = "leaf"
    for _ in range(15):
        deep_value = {"nested": deep_value}
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Person",
                "deepProperty": deep_value,
            }
        ),
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert _findings(audit, "STRUCTURED_DATA_DEPTH_LIMIT")
    assert "deepProperty" not in audit.entities[0].properties


def test_jsonld_property_and_audit_entity_limits_are_reported() -> None:
    many_properties = {
        "@context": "https://schema.org",
        "@type": "Person",
        **{f"property{index}": index for index in range(101)},
    }
    property_block = _block("json_ld", json.dumps(many_properties))
    property_audit = StructuredDataEngine().analyze(_crawl(_page(property_block)))
    assert _findings(property_audit, "STRUCTURED_DATA_PROPERTY_LIMIT")

    blocks = []
    for block_index in range(40):
        values = [
            {"@context": "https://schema.org", "@type": "Person", "name": str(index)}
            for index in range(30)
        ]
        blocks.append(_block("json_ld", json.dumps(values), block_index=block_index))
    limited = StructuredDataEngine().analyze(_crawl(_page(*blocks)))
    assert len(limited.entities) == 1000
    assert _findings(limited, "STRUCTURED_MARKUP_UNAVAILABLE")


def test_microdata_nested_scopes_properties_and_attribute_values() -> None:
    markup = (
        '<div itemscope itemtype="https://schema.org/Person" itemid="#ada">'
        '<meta itemprop="name" content="Ada">'
        '<time itemprop="birthDate" datetime="1815-12-10">Dec 10</time>'
        '<div itemprop="worksFor" itemscope itemtype="https://schema.org/Organization">'
        '<span itemprop="name">Analytical Engine</span>'
        "</div></div>"
    )
    block = _block("microdata", markup)

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert len(audit.entities) == 2
    person = next(
        item for item in audit.entities if item.types == ["https://schema.org/Person"]
    )
    assert person.identifier == "https://guavatrees.com/services/tree-care#ada"
    assert person.properties["name"] == "Ada"
    assert person.properties["birthDate"] == "1815-12-10"
    assert person.source_refs == [block.source_ref]
    works_for = person.properties["worksFor"]
    assert isinstance(works_for, dict)
    assert works_for["@type"] == ["https://schema.org/Organization"]


def test_microdata_duplicate_properties_are_preserved_and_missing_type_is_flagged() -> (
    None
):
    block = _block(
        "microdata",
        '<div itemscope><span itemprop="name">A</span>'
        '<span itemprop="name">B</span></div>',
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert _findings(audit, "MICRODATA_TYPE_MISSING")
    assert audit.entities == []


def test_microdata_malicious_attribute_is_data_not_executable() -> None:
    block = _block(
        "microdata",
        '<div itemscope itemtype="https://schema.org/Person">'
        '<img itemprop="image" src="javascript:alert(1)" onerror="alert(2)">'
        "</div>",
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert audit.entities[0].properties["image"] == "javascript:alert(1)"
    assert not any("alert" in finding.observed for finding in audit.findings)


def test_rdfa_supported_prefix_vocabulary_nested_resource_and_unsupported_construct() -> (
    None
):
    block = _block(
        "rdfa",
        '<div prefix="schema: https://schema.org/" typeof="schema:Person" about="#ada">'
        '<span property="schema:name">Ada</span>'
        '<a property="schema:worksFor" typeof="schema:Organization" resource="#org">'
        '<span property="schema:name">Trees</span></a>'
        '<span rel="schema:knows" resource="#external"></span>'
        "</div>",
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert len(audit.entities) == 2
    person = next(item for item in audit.entities if "Person" in item.types[0])
    assert person.properties["https://schema.org/name"] == "Ada"
    assert _findings(audit, "RDFA_UNSUPPORTED_CONSTRUCT")
    assert (
        audit.entities[1].identifier == "https://guavatrees.com/services/tree-care#org"
    )


def test_rdfa_unknown_prefix_is_unavailable_not_silently_expanded() -> None:
    block = _block(
        "rdfa",
        '<div typeof="unknown:Person"><span property="unknown:name">A</span></div>',
    )
    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert _findings(audit, "RDFA_TYPE_UNAVAILABLE")
    assert audit.entities == []


def test_schema_vocabulary_subset_warns_on_shape_but_not_optional_absence() -> None:
    wrong = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Person","name":42}',
    )
    audit = StructuredDataEngine().analyze(_crawl(_page(wrong)))
    assert _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")

    optional = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Person","name":"Ada"}',
    )
    valid_audit = StructuredDataEngine().analyze(_crawl(_page(optional)))
    assert not _findings(valid_audit, "PROPERTY_VALUE_SHAPE_MISMATCH")


def test_unknown_schema_type_is_not_misreported_as_invalid() -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"FutureType","name":"A"}',
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    type_findings = _findings(audit, "SCHEMA_TYPE_MAPPING_UNAVAILABLE")
    assert type_findings
    assert type_findings[0].status == "advisory"
    assert type_findings[0].category == "vocabulary_warning"


def test_invalid_required_url_shape_and_webpage_identity_mismatch() -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"WebPage","url":"javascript:bad"}',
    )
    audit = StructuredDataEngine().analyze(_crawl(_page(block)))
    assert _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")

    mismatch = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"WebPage","url":"https://guavatrees.com/other"}',
    )
    audit = StructuredDataEngine().analyze(_crawl(_page(mismatch)))
    assert _findings(audit, "WEBPAGE_URL_SCOPE_MISMATCH")


def test_conflicting_ids_and_missing_references_are_reported_but_cycles_are_valid() -> (
    None
):
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {"@id": "#same", "@type": "Person", "name": "A"},
                    {"@id": "#same", "@type": "Person", "name": "B"},
                    {"@type": "Person", "knows": {"@id": "#missing"}},
                ],
            }
        ),
    )

    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert _findings(audit, "ENTITY_IDENTIFIER_CONFLICT")
    assert _findings(audit, "ENTITY_REFERENCE_UNRESOLVED")
    identity_claims = [
        claim for claim in audit.claim_assessments if claim.claim_value == "#same"
    ]
    assert len(identity_claims) == 2
    assert all(claim.status == "conflicting_evidence" for claim in identity_claims)
    assert _findings(audit, "STRUCTURED_DATA_VISIBLE_CLAIM_CONFLICT")


def test_missing_and_truncated_source_evidence_are_not_assumed_absent() -> None:
    old_evidence = _page(extraction_available=False)
    audit = StructuredDataEngine().analyze(_crawl(old_evidence))
    assert _findings(audit, "STRUCTURED_MARKUP_UNAVAILABLE")
    assert audit.unavailable_checks

    truncated = _page(
        _block("json_ld", '{"@context":"https://schema.org","@type":"Person"}'),
        truncated=True,
    )
    truncated_audit = StructuredDataEngine().analyze(_crawl(truncated))
    assert _findings(truncated_audit, "STRUCTURED_MARKUP_UNAVAILABLE")


def test_markup_evidence_limits_and_provenance_are_validated() -> None:
    with pytest.raises(ValidationError):
        _block("json_ld", "x" * 20_001)
    with pytest.raises(ValidationError):
        StructuredMarkupEvidence(
            format="json_ld",
            block_index=0,
            source_page_url=URL_ADAPTER.validate_python(PAGE_URL),
            source_ref="markup-0000000000000000",
            markup='{"@type":"Person"}',
        )


def test_page_evidence_enforces_aggregate_markup_byte_limit() -> None:
    blocks = tuple(
        _block("json_ld", "x" * 20_000, block_index=index) for index in range(6)
    )
    with pytest.raises(ValidationError, match="100 KB"):
        _page(*blocks)


def test_api_saved_evidence_is_offline_and_rejects_wrong_scope_or_sources(
    tmp_path: Path,
) -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Service","name":"Tree care"}',
    )
    app = create_app(Settings(coordination_lock_file=tmp_path / "worker.lock"))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/seo/structured-data-audit",
            json={"crawl_evidence": _crawl(_page(block)).model_dump(mode="json")},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["entities"][0]["source_refs"] == [block.source_ref]
        assert body["claim_assessments"]
        assert all(
            claim["entity_id"] in {entity["entity_id"] for entity in body["entities"]}
            and claim["source_page_url"] == PAGE_URL
            and claim["evidence_refs"]
            for claim in body["claim_assessments"]
        )
        assert all(
            finding["rule_version"]
            and finding["rationale"]
            and finding["acceptance_test"]
            and 0 <= finding["confidence"] <= 1
            for finding in body["findings"]
        )
        if policy_is_stale(GOOGLE_POLICY_REVIEWED_AT, today=datetime.now(UTC).date()):
            assert any(
                finding["rule_id"] == "GOOGLE_POLICY_REVIEW_REQUIRED"
                for finding in body["findings"]
            )
        else:
            assert any(
                finding["category"] == "google_feature_not_supported"
                and finding["status"] == "advisory"
                and finding["rule_reference_url"]
                for finding in body["findings"]
            )

        malformed = client.post(
            "/api/v1/seo/structured-data-audit",
            content=b"{invalid",
            headers={"content-type": "application/json"},
        )
        assert malformed.status_code == 422

        both_sources = client.post(
            "/api/v1/seo/structured-data-audit",
            json={
                "crawl_evidence": _crawl(_page(block)).model_dump(mode="json"),
                "crawl_request": {"url": PAGE_URL},
            },
        )
        assert both_sources.status_code == 422

        foreign_block = _block(
            "json_ld",
            block.markup,
            source_page_url="https://example.org/",
        )
        wrong_scope_page = _page(foreign_block, url="https://example.org/")
        wrong_scope = client.post(
            "/api/v1/seo/structured-data-audit",
            json={"crawl_evidence": _crawl(wrong_scope_page).model_dump(mode="json")},
        )
        assert wrong_scope.status_code == 422


def test_api_disabled_crawl_path_and_concurrency_are_enforced(
    tmp_path: Path,
) -> None:
    app = create_app(Settings(coordination_lock_file=tmp_path / "worker.lock"))
    with TestClient(app) as client:
        disabled = client.post(
            "/api/v1/seo/structured-data-audit",
            json={"crawl_request": {"url": PAGE_URL}},
        )
        assert disabled.status_code == 404

        assert app.state.structured_data_audit_slot.acquire(blocking=False)
        try:
            busy = client.post(
                "/api/v1/seo/structured-data-audit",
                json={"crawl_evidence": _crawl(_page()).model_dump(mode="json")},
            )
        finally:
            app.state.structured_data_audit_slot.release()
        assert busy.status_code == 503


def test_api_crawl_request_keeps_loopback_and_url_allowlist_guards(
    tmp_path: Path,
) -> None:
    app = create_app(
        Settings(
            crawler_enabled=True,
            coordination_lock_file=tmp_path / "worker.lock",
        )
    )
    with TestClient(app, client=("203.0.113.9", 1234)) as remote_client:
        unauthorized = remote_client.post(
            "/api/v1/seo/structured-data-audit",
            json={"crawl_request": {"url": PAGE_URL}},
        )
    assert unauthorized.status_code == 403

    with TestClient(app, client=("127.0.0.1", 1234)) as local_client:
        invalid_url = local_client.post(
            "/api/v1/seo/structured-data-audit",
            json={"crawl_request": {"url": "https://unapproved.example/"}},
        )
    assert invalid_url.status_code == 422


def test_api_oversized_request_is_rejected_before_analysis(tmp_path: Path) -> None:
    app = create_app(Settings(coordination_lock_file=tmp_path / "worker.lock"))
    body = b'{"oversized":"' + b"x" * 10_000_001 + b'"}'
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/seo/structured-data-audit",
            content=body,
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413


def test_approved_reports_are_stable_consistent_and_escape_untrusted_markdown(
    tmp_path: Path,
) -> None:
    injected_name = "<script>alert(1)</script> | [bad]"
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Organization",
                "name": injected_name,
            }
        ),
    )
    crawl = _crawl(_page(block))
    original = crawl.model_dump(mode="json")
    audit = StructuredDataEngine().analyze(crawl)
    first = write_reports(audit, Path("m8/first"), approved_root=tmp_path)
    second = write_reports(audit, Path("m8/second"), approved_root=tmp_path)

    assert set(first) == {AUDIT_JSON, STRUCTURED_DATA_REPORT, IMPLEMENTATION_PLAN}
    assert all(path.is_file() for path in first.values())
    assert first[STRUCTURED_DATA_REPORT].read_text() == render_structured_data_report(
        audit
    )
    assert crawl.model_dump(mode="json") == original
    assert first[AUDIT_JSON].read_text() == second[AUDIT_JSON].read_text()
    assert audit.entities[0].source_refs[0] in first[STRUCTURED_DATA_REPORT].read_text()
    report_text = first[STRUCTURED_DATA_REPORT].read_text()
    assert "Visible-content claim assessments" in report_text
    assert audit.claim_assessments
    assert all(claim.claim_id in report_text for claim in audit.claim_assessments)
    assert "<script>" not in report_text
    assert "&lt;script&gt;" in report_text
    assert "&#124;" in report_text


def test_approved_reports_reject_traversal_symlinks_and_cleanup_on_failure(
    tmp_path: Path,
) -> None:
    audit = StructuredDataEngine().analyze(_crawl(_page()))
    with pytest.raises(ValueError, match="parent traversal"):
        write_reports(audit, Path("../escape"), approved_root=tmp_path)

    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (tmp_path / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        write_reports(audit, Path("link/reports"), approved_root=tmp_path)
    assert list(outside.iterdir()) == []

    destination = tmp_path / "failure"
    destination.mkdir()
    (destination / AUDIT_JSON).mkdir()
    with pytest.raises(OSError):
        write_reports(audit, Path("failure"), approved_root=tmp_path)
    assert list(destination.iterdir()) == [destination / AUDIT_JSON]


def _audit_jsonld(
    entity: dict[str, object],
    *,
    current_date: date | None = None,
) -> StructuredDataAuditResponse:
    block = _block(
        "json_ld",
        json.dumps({"@context": "https://schema.org", **entity}),
    )
    return StructuredDataEngine(
        current_date=current_date or GOOGLE_POLICY_REVIEWED_AT
    ).analyze(_crawl(_page(block)))


def test_m81_registries_are_versioned_and_model_inheritance() -> None:
    assert VOCABULARY_REVIEWED_AT == date(2026, 10, 19)
    assert GOOGLE_POLICY_REVIEWED_AT == date(2026, 10, 19)
    assert {policy.policy_id for policy in POLICY_REGISTRY} >= {
        "GOOGLE_ORGANIZATION",
        "GOOGLE_LOCAL_BUSINESS",
        "GOOGLE_ARTICLE",
        "GOOGLE_BREADCRUMB",
        "GOOGLE_FAQ",
        "GOOGLE_HOWTO",
    }
    assert {
        "Article",
        "BlogPosting",
        "BreadcrumbList",
        "FAQPage",
        "HowTo",
        "AggregateRating",
    } <= set(TYPE_REGISTRY)
    assert {"name", "datePublished", "address", "itemListElement"} <= set(
        PROPERTY_REGISTRY
    )
    assert {"reviewCount", "ratingCount", "reviewBody", "contentUrl"} <= set(
        PROPERTY_REGISTRY
    )
    assert is_subtype("BlogPosting", "Article")
    assert is_subtype("LocalBusiness", "Organization")
    assert is_subtype("BreadcrumbList", "ItemList")
    assert is_subtype("FAQPage", "WebPage")


def test_extension_type_and_property_are_not_rejected_as_invalid() -> None:
    audit = _audit_jsonld(
        {
            "@type": "https://example.org/vocab/TreeCareService",
            "https://example.org/vocab/certification": {
                "@type": "https://example.org/vocab/Certification",
                "name": "Example certification",
            },
        }
    )

    assert audit.entities
    assert not _findings(audit, "SCHEMA_TYPE_MAPPING_UNAVAILABLE")
    assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")
    extension = _findings(audit, "SCHEMA_EXTENSION_VOCABULARY_NOT_ASSESSED")
    assert extension and extension[0].status == "unavailable"
    extension_property = _audit_jsonld(
        {
            "@type": "Organization",
            "name": "Example",
            "https://example.org/vocab/certification": "synthetic-certification",
        }
    )
    assert _findings(
        extension_property,
        "SCHEMA_EXTENSION_PROPERTY_NOT_ASSESSED",
    )


def test_deprecated_schema_term_is_advisory_with_verified_replacement() -> None:
    audit = _audit_jsonld(
        {
            "@type": "Organization",
            "name": "Example",
            "employees": [{"@type": "Person", "name": "Example Person"}],
        }
    )
    deprecated = _findings(audit, "SCHEMA_TERM_DEPRECATED")

    assert len(deprecated) == 1
    assert deprecated[0].status == "advisory"
    assert deprecated[0].rule_reference_url == "https://schema.org/employees"
    assert "employee" in deprecated[0].observed
    assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")


def test_conflicting_organization_identity_is_evidence_linked() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {"@id": "#organization", "@type": "Organization", "name": "Name A"},
                    {"@id": "#organization", "@type": "Organization", "name": "Name B"},
                ],
            }
        ),
    )
    audit = StructuredDataEngine(current_date=GOOGLE_POLICY_REVIEWED_AT).analyze(
        _crawl(_page(block))
    )
    conflicts = _findings(audit, "ENTITY_IDENTIFIER_CONFLICT")

    assert conflicts
    assert conflicts[0].evidence_refs == [block.source_ref]
    assert conflicts[0].entity_id is None


def test_property_domain_inheritance_is_advisory_not_a_hard_error() -> None:
    audit = _audit_jsonld(
        {
            "@type": "Service",
            "name": "Tree service",
            "telephone": "+1-555-0100",
        }
    )
    findings = _findings(audit, "SCHEMA_PROPERTY_DOMAIN_REVIEW")

    assert findings
    assert findings[0].category == "vocabulary_warning"
    assert findings[0].status == "advisory"
    assert findings[0].rule_reference_url == "https://schema.org/telephone"


def test_organization_google_policy_has_no_required_fields_and_advises_only() -> None:
    audit = _audit_jsonld(
        {
            "@type": "Organization",
            "name": "Example Arborists",
            "url": "https://example.org/",
            "logo": "https://example.org/logo.png",
            "description": "Example service organization",
            "sameAs": ["https://example.org/profile"],
            "contactPoint": {
                "@type": "ContactPoint",
                "contactType": "support",
                "email": "help@example.org",
                "telephone": "+1-555-0100",
            },
            "address": {
                "@type": "PostalAddress",
                "streetAddress": "10 Example Road",
                "addressLocality": "Example City",
                "addressRegion": "CA",
                "postalCode": "90000",
                "addressCountry": "US",
            },
            "telephone": "+1-555-0100",
            "email": "help@example.org",
            "iso6523Code": "0199:example",
            "taxID": "example-tax-id",
            "vatID": "example-vat-id",
        }
    )

    assert not _findings(audit, "GOOGLE_ORGANIZATION_NAME_REQUIRED")
    assert not any(
        finding.category == "google_required_property_missing"
        for finding in audit.findings
    )
    assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")
    assert _findings(audit, "STRUCTURED_CONTENT_CLAIMS_REQUIRE_VISIBLE_CONTENT_REVIEW")


def test_localbusiness_required_address_and_name_are_feature_specific() -> None:
    incomplete = _audit_jsonld({"@type": "LocalBusiness"})
    missing = _findings(incomplete, "GOOGLE_LOCAL_BUSINESS_NAME_REQUIRED")
    missing += _findings(incomplete, "GOOGLE_LOCAL_BUSINESS_ADDRESS_REQUIRED")
    assert len(missing) == 2
    assert all(item.category == "google_required_property_missing" for item in missing)
    empty_required = _audit_jsonld(
        {
            "@type": "LocalBusiness",
            "name": "",
            "address": {"@type": "PostalAddress"},
        }
    )
    assert _findings(empty_required, "GOOGLE_LOCAL_BUSINESS_NAME_REQUIRED")
    assert _findings(empty_required, "GOOGLE_LOCAL_BUSINESS_ADDRESS_REQUIRED")

    wrong_address_shape = _audit_jsonld(
        {
            "@type": "LocalBusiness",
            "name": "Example Tree Service",
            "address": "10 Example Road, Example City",
        }
    )
    assert _findings(
        wrong_address_shape,
        "GOOGLE_LOCAL_BUSINESS_ADDRESS_REQUIRED",
    )

    complete = _audit_jsonld(
        {
            "@type": "HomeAndConstructionBusiness",
            "name": "Example Tree Service",
            "url": "https://example.org/",
            "telephone": "+1-555-0100",
            "image": "https://example.org/tree-service.jpg",
            "address": {
                "@type": "PostalAddress",
                "streetAddress": "10 Example Road",
                "addressLocality": "Example City",
                "addressRegion": "CA",
                "postalCode": "90000",
                "addressCountry": "US",
            },
        }
    )
    assert not _findings(complete, "GOOGLE_LOCAL_BUSINESS_NAME_REQUIRED")
    assert not _findings(complete, "GOOGLE_LOCAL_BUSINESS_ADDRESS_REQUIRED")
    assert not _findings(complete, "GOOGLE_LOCAL_BUSINESS_NOT_IN_SEARCH_GALLERY")
    assert all(
        item.rule_reference_url
        for item in complete.findings
        if item.rule_version.startswith("google-")
    )


def test_google_rules_resolve_rdfa_full_uri_property_names() -> None:
    block = _block(
        "rdfa",
        '<div vocab="https://schema.org/" typeof="LocalBusiness">'
        '<span property="name">Example Tree Service</span>'
        '<div property="address" typeof="PostalAddress">'
        '<span property="streetAddress">1 Example Road</span>'
        "</div>"
        "</div>",
    )
    audit = StructuredDataEngine(current_date=GOOGLE_POLICY_REVIEWED_AT).analyze(
        _crawl(_page(block))
    )

    assert not _findings(audit, "GOOGLE_LOCAL_BUSINESS_NAME_REQUIRED")
    assert not _findings(audit, "GOOGLE_LOCAL_BUSINESS_ADDRESS_REQUIRED")
    assert _findings(audit, "STRUCTURED_CONTENT_CLAIMS_REQUIRE_VISIBLE_CONTENT_REVIEW")


def test_article_dates_author_ranges_and_recommended_property_classifications() -> None:
    invalid = _audit_jsonld(
        {
            "@type": "BlogPosting",
            "headline": "Tree care",
            "datePublished": "2026-99-99",
            "author": {"@type": "Product", "name": "Not an author"},
        }
    )
    assert _findings(invalid, "PROPERTY_VALUE_SHAPE_MISMATCH")
    assert _findings(invalid, "GOOGLE_ARTICLE_IMAGE_RECOMMENDED")
    assert not any(
        item.category == "google_required_property_missing"
        for item in invalid.findings
        if item.rule_version.startswith("google-")
    )

    complete = _audit_jsonld(
        {
            "@type": "Article",
            "headline": "Tree Care Services",
            "image": "https://guavatrees.com/article.jpg",
            "datePublished": "2026-01-01",
            "dateModified": "2026-01-02",
            "author": {"@type": "Person", "name": "A. Author"},
            "publisher": {"@type": "Organization", "name": "Example Publisher"},
        }
    )
    assert not any(
        item.category == "google_recommended_property_missing"
        and item.rule_id.startswith("GOOGLE_ARTICLE_")
        for item in complete.findings
    )

    article = _audit_jsonld(
        {
            "@type": "Article",
            "headline": "Tree Care Services",
            "datePublished": "2026-01-02",
            "dateModified": "2026-01-01",
            "author": {"@type": "Person", "name": "A. Author"},
        }
    )
    assert _findings(article, "ARTICLE_DATE_ORDER_REVIEW")
    assert _findings(article, "GOOGLE_ARTICLE_IMAGE_RECOMMENDED")
    assert not _findings(article, "GOOGLE_ARTICLE_HEADLINE_RECOMMENDED")
    assert _claim_for(article, "datePublished")[0].status == "conflicting_evidence"
    assert _claim_for(article, "dateModified")[0].status == "conflicting_evidence"


def test_breadcrumb_rules_validate_items_positions_and_last_item_exception() -> None:
    valid = _audit_jsonld(
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "Home",
                    "item": "https://example.org/",
                },
                {"@type": "ListItem", "position": 2, "name": "Tree Care"},
            ],
        }
    )
    assert not _findings(valid, "GOOGLE_BREADCRUMB_MINIMUM_ITEMS")
    assert not _findings(valid, "GOOGLE_BREADCRUMB_LIST_ITEM_INVALID")
    assert not _findings(valid, "GOOGLE_BREADCRUMB_ITEMLISTELEMENT_REQUIRED")
    assert all(
        claim.status == "not_assessed"
        for claim in _claim_for(valid, "name", entity_type="ListItem")
    )

    invalid = _audit_jsonld(
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 2},
                {
                    "@type": "Product",
                    "position": 2,
                    "name": "Not a ListItem",
                    "item": {"@id": "#unresolved-breadcrumb-target"},
                },
            ],
        }
    )
    assert _findings(invalid, "GOOGLE_BREADCRUMB_LIST_ITEM_INVALID")
    assert _findings(invalid, "ENTITY_REFERENCE_UNRESOLVED")


def test_breadcrumb_navigation_evidence_is_not_mistaken_for_rendered_breadcrumb() -> (
    None
):
    markup = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": 1,
                "name": "Home",
                "item": "https://guavatrees.com/",
            },
            {"@type": "ListItem", "position": 2, "name": "Tree Care"},
        ],
    }
    block = _block("json_ld", json.dumps(markup))
    links = [
        LinkEvidence(
            url=URL_ADAPTER.validate_python("https://guavatrees.com/"),
            anchor_text="Home",
            destination="internal",
            rel=[],
        ),
        LinkEvidence(
            url=URL_ADAPTER.validate_python(
                "https://guavatrees.com/services/tree-care"
            ),
            anchor_text="Tree Care",
            destination="internal",
            rel=[],
        ),
    ]
    page = _page(
        block,
        text="Home Tree Care",
        internal_links=links,
    )
    audit = StructuredDataEngine().analyze(_crawl(page))
    labels = _claim_for(audit, "name", entity_type="ListItem")
    destination = _claim_for(audit, "item", entity_type="ListItem")

    assert len(labels) == 2
    assert all(claim.status == "review_required" for claim in labels)
    assert all(claim.supporting_observations for claim in labels)
    assert destination[0].status == "review_required"


def _claim_for(
    audit: StructuredDataAuditResponse,
    property_name: str,
    *,
    entity_type: str | None = None,
) -> list[StructuredDataClaimAssessment]:
    entity_ids = {
        entity.entity_id
        for entity in audit.entities
        if (
            entity_type is None
            and property_name in entity.properties
            or entity_type is not None
            and entity_type in entity.types
        )
    }
    return [
        claim
        for claim in audit.claim_assessments
        if claim.entity_id in entity_ids
        and claim.property_path.rstrip("/").rsplit("/", 1)[-1].split("[")[0]
        == property_name
    ]


def test_visible_claim_assessments_record_positive_and_unverified_observations() -> (
    None
):
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Organization",
                "name": "Guava Trees",
                "url": PAGE_URL,
                "telephone": "+1-555-0100",
                "description": "Expert arborists serving the greater San Diego region.",
            }
        ),
    )
    page = _page(
        block,
        text="Guava Trees provides tree pruning in San Diego. Call +1 (555) 0100.",
        canonical_url=PAGE_URL,
    )
    audit = StructuredDataEngine(current_date=GOOGLE_POLICY_REVIEWED_AT).analyze(
        _crawl(page)
    )

    name = _claim_for(audit, "name")[0]
    url = _claim_for(audit, "url")[0]
    telephone = _claim_for(audit, "telephone")[0]
    description = _claim_for(audit, "description")[0]
    assert (name.status, name.evidence_sufficiency) == ("supported", "sufficient")
    assert (url.status, url.evidence_sufficiency) == ("supported", "sufficient")
    assert (telephone.status, telephone.evidence_sufficiency) == (
        "supported",
        "sufficient",
    )
    assert description.status == "review_required"
    assert "not proof of contradiction" in description.limitations[1]
    assert "page.main_text" in telephone.evidence_refs
    assert telephone.supporting_observations[0].observed_at == OBSERVED_AT
    assert telephone.human_review_required


def test_missing_content_is_not_assessed_and_truncated_excerpt_is_partial() -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Organization","name":"Hidden Claim"}',
    )
    missing = _page(
        block,
        text="",
        page_title=None,
        headings=[],
        main_content_available=False,
    )
    missing_claim = _claim_for(StructuredDataEngine().analyze(_crawl(missing)), "name")[
        0
    ]
    assert missing_claim.status == "not_assessed"
    assert missing_claim.evidence_sufficiency == "unavailable"

    boundary_text = "x" * 20_000
    partial = _page(block, text=boundary_text)
    partial_claim = _claim_for(StructuredDataEngine().analyze(_crawl(partial)), "name")[
        0
    ]
    assert partial_claim.status == "review_required"
    assert partial_claim.evidence_sufficiency == "partial"


def test_conflicting_declared_titles_are_not_conflated_with_missing_evidence() -> None:
    block = _block(
        "json_ld",
        '{"@context":"https://schema.org","@type":"Article","headline":"Markup headline"}',
    )
    page = _page(
        block,
        text="Article text without a headline.",
        metadata_declarations_available=True,
        title_declarations=["First title", "Second title"],
    )
    audit = StructuredDataEngine().analyze(_crawl(page))
    claim = _claim_for(audit, "headline")[0]

    assert claim.status == "conflicting_evidence"
    assert claim.contradictory_observations
    assert _findings(audit, "STRUCTURED_DATA_VISIBLE_CLAIM_CONFLICT")
    assert {item.source_ref for item in claim.contradictory_observations} == {
        "page.title_declarations[0]",
        "page.title_declarations[1]",
    }
    assert _findings(audit, "STRUCTURED_CONTENT_CLAIMS_REQUIRE_VISIBLE_CONTENT_REVIEW")


def test_article_dates_use_page_content_not_crawl_timestamp() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Article",
                "headline": "Tree Care Services",
                "datePublished": "2026-01-01",
                "dateModified": "2026-02-01",
                "mainEntityOfPage": PAGE_URL,
            }
        ),
    )
    page = _page(
        block,
        text="Tree Care Services was published 2026-01-01.",
    )
    audit = StructuredDataEngine().analyze(_crawl(page))
    published = _claim_for(audit, "datePublished")[0]
    modified = _claim_for(audit, "dateModified")[0]
    headline = _claim_for(audit, "headline")[0]
    page_identity = _claim_for(audit, "mainEntityOfPage")[0]

    assert published.status == "supported"
    assert modified.status == "review_required"
    assert headline.status == "supported"
    assert page_identity.status == "supported"
    assert all(
        observation.source_ref != "page.fetched_at"
        for claim in (published, modified)
        for observation in claim.supporting_observations
    )


def test_cross_page_entity_references_are_not_assumed_unresolved() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Article",
                "author": {"@id": "https://authors.example/ada"},
                "mainEntityOfPage": "https://guavatrees.com/services/tree-care?view=full",
            }
        ),
    )
    audit = StructuredDataEngine().analyze(_crawl(_page(block)))

    assert not _findings(audit, "ENTITY_REFERENCE_UNRESOLVED")
    author_ref = _claim_for(audit, "author")
    assert author_ref[0].status == "not_assessed"
    assert author_ref[0].claim_value == {"@id": "https://authors.example/ada"}
    page_ref = _claim_for(audit, "mainEntityOfPage")
    assert page_ref[0].status == "review_required"


def test_m4a_and_m6_are_scope_checked_review_references_not_independent_proof(
    tmp_path: Path,
) -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {"@type": "Article", "headline": "Distinct structured headline"},
                    {
                        "@type": "AggregateRating",
                        "ratingValue": 5,
                        "reviewCount": 12,
                    },
                ],
            }
        ),
    )
    crawl = _crawl(_page(block, text="Page text does not include the claims."))
    onpage_options = OnPageAuditRequest(crawl_evidence=crawl)
    onpage = OnPageContentEngine().analyze(crawl, onpage_options)
    related_finding = OnPageFinding(
        finding_id="ONPAGE-0000000000000000",
        rule_id="ONPAGE_M8_TEST",
        affected_url=PAGE_URL,
        status="advisory",
        priority="info",
        priority_justification="Synthetic related M4A observation for contract testing.",
        title="Synthetic related M4A evidence",
        evidence=[
            OnPageEvidence(
                source="page.main_text",
                observed="M4A observed Distinct structured headline.",
            )
        ],
        recommendation="Review only.",
        confidence=0.5,
        rationale="Synthetic contract fixture.",
        limitations=[],
        suggested_acceptance_test="Confirm against M2.",
        timestamp=OBSERVED_AT,
    )
    onpage = onpage.model_copy(update={"findings": [*onpage.findings, related_finding]})
    content_options = AdvancedContentAuditRequest(
        crawl_evidence=crawl,
        onpage_evidence=onpage,
    )
    advanced = ContentIntelligenceEngine().analyze(crawl, content_options)
    advanced = advanced.model_copy(
        update={
            "trust_assessments": [
                TrustAssessment(
                    url=PAGE_URL,
                    observed_categories=["company_transparency"],
                    categories_not_assessed=[],
                    evidence_ids=["human-review-source"],
                )
            ]
        }
    )
    validated_request = StructuredDataAuditRequest(
        crawl_evidence=crawl,
        onpage_evidence=onpage,
        advanced_content_evidence=advanced,
    )
    audit = StructuredDataEngine().analyze(
        crawl,
        onpage_evidence=validated_request.onpage_evidence,
        advanced_content_evidence=validated_request.advanced_content_evidence,
    )
    headline = _claim_for(audit, "headline")[0]
    rating = _claim_for(audit, "ratingValue")[0]

    assert headline.status == "review_required"
    assert any(
        item.startswith("M4A:ONPAGE-0000000000000000:")
        for item in headline.related_module_refs
    )
    assert rating.status == "review_required"
    assert "M6:trust:human-review-source" in rating.related_module_refs
    assert any("do not independently verify" in item for item in rating.limitations)

    wrong_scope = onpage.model_copy(
        update={"requested_url": "https://guavatrees.com/other"}
    )
    with pytest.raises(ValidationError, match="related audit requested_url"):
        StructuredDataAuditRequest(
            crawl_evidence=crawl,
            onpage_evidence=wrong_scope,
        )
    old_timestamp = advanced.model_copy(
        update={"audited_at": OBSERVED_AT.replace(year=2025)}
    )
    with pytest.raises(ValidationError, match="M6 audit timestamp"):
        StructuredDataAuditRequest(
            crawl_evidence=crawl,
            advanced_content_evidence=old_timestamp,
        )
    with pytest.raises(ValidationError, match="exact saved crawl_evidence"):
        StructuredDataAuditRequest(
            crawl_request=CrawlRequest(url=PAGE_URL),
            onpage_evidence=onpage,
        )

    app = create_app(Settings(coordination_lock_file=tmp_path / "worker.lock"))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/seo/structured-data-audit",
            json={
                "crawl_evidence": crawl.model_dump(mode="json"),
                "onpage_evidence": onpage.model_dump(mode="json"),
                "advanced_content_evidence": advanced.model_dump(mode="json"),
            },
        )
    assert response.status_code == 200
    assert any(
        reference.startswith("M4A:ONPAGE-0000000000000000:")
        for claim in response.json()["claim_assessments"]
        for reference in claim["related_module_refs"]
    )


def test_address_contact_logo_and_social_claims_use_matching_m2_sources() -> None:
    logo_url = "https://guavatrees.com/assets/logo.png"
    profile_url = "https://social.example/guavatrees"
    markup = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": "Guava Trees",
        "address": {
            "@type": "PostalAddress",
            "streetAddress": "1 Grove Street",
            "addressLocality": "San Diego",
        },
        "telephone": "+1-555-0100",
        "logo": {"@type": "ImageObject", "url": logo_url},
        "sameAs": profile_url,
    }
    outbound = LinkEvidence(
        url=URL_ADAPTER.validate_python(profile_url),
        anchor_text="Guava Trees social profile",
        destination="outbound",
        rel=[],
    )
    image = ImageEvidence(url=URL_ADAPTER.validate_python(logo_url), alt="Guava Trees")
    page = _page(
        _block("json_ld", json.dumps(markup)),
        text="Guava Trees, 1 Grove Street, San Diego. Call +1-555-0100.",
        outbound_links=[outbound],
        images=[image],
    )
    audit = StructuredDataEngine().analyze(_crawl(page))

    for name in ("streetAddress", "addressLocality", "telephone", "url", "sameAs"):
        assessments = _claim_for(
            audit,
            name,
            entity_type="ImageObject" if name == "url" else None,
        )
        assert assessments[0].status == "supported"
    business_type = next(
        claim for claim in audit.claim_assessments if "/@type/" in claim.property_path
    )
    assert business_type.claim_value == "LocalBusiness"
    assert business_type.status == "review_required"
    logo = [claim for claim in audit.claim_assessments if claim.claim_value == logo_url]
    assert logo and logo[0].status == "supported"


def test_unmatched_logo_does_not_match_an_unrelated_page_link() -> None:
    logo_url = "https://guavatrees.com/assets/claimed-logo.png"
    unrelated_link = LinkEvidence(
        url=URL_ADAPTER.validate_python("https://guavatrees.com/contact"),
        anchor_text="Contact",
        destination="internal",
        rel=[],
    )
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Organization",
                "logo": {"@type": "ImageObject", "url": logo_url},
            }
        ),
    )
    audit = StructuredDataEngine().analyze(
        _crawl(_page(block, internal_links=[unrelated_link]))
    )
    logo = [claim for claim in audit.claim_assessments if claim.claim_value == logo_url]

    assert logo[0].status == "review_required"


def test_service_claims_require_exact_evidence_and_do_not_infer_provider_identity() -> (
    None
):
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Service",
                "name": "Tree pruning",
                "description": "Complete arborist care for homes and businesses.",
                "provider": {
                    "@type": "Organization",
                    "name": "Different Arborist",
                },
            }
        ),
    )
    page = _page(
        block,
        text="Guava Trees provides Tree pruning services throughout San Diego.",
    )
    audit = StructuredDataEngine().analyze(_crawl(page))

    assert _claim_for(audit, "name", entity_type="Service")[0].status == "supported"
    assert (
        _claim_for(audit, "description", entity_type="Service")[0].status
        == "review_required"
    )
    provider_name = [
        claim
        for claim in audit.claim_assessments
        if claim.claim_value == "Different Arborist"
    ]
    provider_relation = _claim_for(audit, "provider")
    assert provider_name[0].status == "review_required"
    assert provider_relation[0].status == "not_assessed"

    incomplete = _page(
        block,
        text="",
        page_title=None,
        headings=[],
        main_content_available=False,
    )
    incomplete_audit = StructuredDataEngine().analyze(_crawl(incomplete))
    assert (
        _claim_for(incomplete_audit, "name", entity_type="Service")[0].status
        == "not_assessed"
    )


def test_faq_howto_ratings_and_reviews_keep_evidence_limits_explicit() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@type": "FAQPage",
                        "mainEntity": [
                            {
                                "@type": "Question",
                                "name": "When should trees be pruned?",
                                "acceptedAnswer": {
                                    "@type": "Answer",
                                    "text": "Prune trees during their dormant season.",
                                },
                            }
                        ],
                    },
                    {
                        "@type": "HowTo",
                        "step": [
                            {
                                "@type": "HowToStep",
                                "name": "Inspect",
                                "text": "Inspect the tree for dead branches.",
                            }
                        ],
                    },
                    {
                        "@type": "AggregateRating",
                        "ratingValue": 5,
                        "reviewCount": 12,
                    },
                ],
            }
        ),
    )
    page = _page(
        block,
        text=(
            "When should trees be pruned? Prune trees during their dormant season. "
            "Inspect the tree for dead branches."
        ),
    )
    audit = StructuredDataEngine().analyze(_crawl(page))

    question = _claim_for(audit, "name", entity_type="Question")[0]
    answer = _claim_for(audit, "text", entity_type="Answer")[0]
    howto_step = _claim_for(audit, "text", entity_type="HowToStep")[0]
    rating = _claim_for(audit, "ratingValue", entity_type="AggregateRating")[0]
    assert question.status == "supported"
    assert answer.status == "supported"
    assert howto_step.status == "supported"
    assert rating.status == "review_required"
    assert "reliable supporting evidence" in rating.limitations[1]


def test_faq_answer_absence_and_visible_rating_strings_do_not_create_proof() -> None:
    block = _block(
        "json_ld",
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@type": "Question",
                        "name": "Do you prune trees?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "We prune trees every Saturday.",
                        },
                    },
                    {
                        "@type": "AggregateRating",
                        "ratingValue": 5,
                        "reviewCount": 12,
                    },
                ],
            }
        ),
    )
    page = _page(
        block,
        text=(
            "Do you prune trees? A customer quote says five stars; "
            "ratingValue 5 and 12 reviews."
        ),
    )
    audit = StructuredDataEngine().analyze(_crawl(page))
    answer = _claim_for(audit, "text", entity_type="Answer")[0]
    rating = _claim_for(audit, "ratingValue", entity_type="AggregateRating")[0]
    count = _claim_for(audit, "reviewCount", entity_type="AggregateRating")[0]

    assert answer.status == "review_required"
    assert rating.status == "review_required"
    assert count.status == "review_required"
    assert rating.supporting_observations == []
    assert count.supporting_observations == []


def test_service_webpage_and_website_are_not_presented_as_google_rich_results() -> None:
    service = _audit_jsonld(
        {
            "@type": "Service",
            "name": "Tree care",
            "provider": {"@type": "Product", "name": "Bad provider"},
        }
    )
    not_supported = _findings(service, "GOOGLE_SERVICE_FEATURE_NOT_IN_SEARCH_GALLERY")
    assert not_supported
    assert not_supported[0].category == "google_feature_not_supported"
    assert _findings(service, "PROPERTY_VALUE_SHAPE_MISMATCH")

    site = _audit_jsonld({"@type": "WebSite", "name": "Example"})
    assert _findings(site, "GOOGLE_WEBPAGE_FEATURE_NOT_IN_SEARCH_GALLERY")


def test_faq_and_howto_schema_validity_is_separate_from_google_availability() -> None:
    faq = _audit_jsonld(
        {
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": "How is a tree assessed?",
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": "A qualified arborist reviews the tree.",
                    },
                }
            ],
        }
    )
    howto = _audit_jsonld(
        {
            "@type": "HowTo",
            "name": "Inspect a tree",
            "step": [
                {
                    "@type": "HowToStep",
                    "name": "Look for damage",
                    "text": "Observe the trunk and limbs.",
                }
            ],
            "totalTime": "PT10M",
        }
    )
    for audit, expected_rule in (
        (faq, "GOOGLE_FAQ_AVAILABILITY_UNVERIFIED"),
        (howto, "GOOGLE_HOWTO_AVAILABILITY_UNVERIFIED"),
    ):
        policy_finding = _findings(audit, expected_rule)
        assert policy_finding
        assert policy_finding[0].status == "unavailable"
        assert policy_finding[0].category == "not_assessed"
        assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")


def test_common_pricing_and_contact_markup_does_not_raise_range_warnings() -> None:
    audit = _audit_jsonld({
        "@graph": [
            {"@type": "Product", "name": "Plan", "offers": {
                "@type": "AggregateOffer", "offers": {"@type": "Offer", "price": 10},
            }},
            {"@type": "ContactPoint", "areaServed": "India"},
            {"@type": "HowToStep", "position": 1},
        ],
    })
    assert not _findings(audit, "PROPERTY_VALUE_SHAPE_MISMATCH")
    assert not any(
        finding.category == "vocabulary_warning"
        and any(term in finding.observed for term in ("areaServed", "position", "offers"))
        for finding in audit.findings
    )


def test_outdated_google_policy_snapshot_fails_closed_and_is_testable() -> None:
    assert policy_is_stale(
        GOOGLE_POLICY_REVIEWED_AT,
        today=date(2027, 5, 1),
    )
    assert not policy_is_stale(
        GOOGLE_POLICY_REVIEWED_AT,
        today=GOOGLE_POLICY_REVIEWED_AT,
    )
    stale = _audit_jsonld(
        {"@type": "Article", "headline": "Tree care"},
        current_date=date(2027, 5, 1),
    )
    assert _findings(stale, "GOOGLE_POLICY_REVIEW_REQUIRED")
    assert not _findings(stale, "GOOGLE_ARTICLE_HEADLINE_RECOMMENDED")


def test_m81_findings_and_reports_carry_version_provenance_and_acceptance(
    tmp_path: Path,
) -> None:
    audit = _audit_jsonld({"@type": "LocalBusiness"})
    finding = _findings(audit, "GOOGLE_LOCAL_BUSINESS_NAME_REQUIRED")[0]
    assert finding.entity_id == audit.entities[0].entity_id
    assert finding.source_location
    assert finding.rule_version
    assert finding.rule_reference_url
    assert finding.rationale
    assert finding.acceptance_test
    assert 0 <= finding.confidence <= 1
    assert finding.human_review_required

    reports = write_reports(audit, Path("m81"), approved_root=tmp_path)
    rendered = reports[STRUCTURED_DATA_REPORT].read_text()
    assert finding.rule_version in rendered
    assert finding.rule_reference_url in rendered
    assert finding.acceptance_test in rendered
