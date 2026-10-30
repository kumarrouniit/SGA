import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.advanced_content.schemas import (
    AdvancedContentAuditResponse,
    AdvancedContentFinding,
    ContentEvidence,
    IntegratedEvidenceReference,
)
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
    CompetitorGap,
)
from sga.crawler.schemas import CrawlResponse, HeadingEvidence, PageEvidence
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.reports import (
    KEYWORD_IMPLEMENTATION_PLAN,
    KEYWORD_OPPORTUNITIES,
    REPORT_JSON,
    TOPIC_CLUSTER_PLAN,
)
from sga.keyword_audit.schemas import (
    KeywordAuditRequest,
    KeywordAuditResponse,
    KeywordEvidence,
)
from sga.keyword_research_v2.adapter import (
    _normalize_intent,
    adapt_keyword_research_v2,
    validate_keyword_research_v2_response,
)
from sga.keyword_research_v2.schemas import (
    AggregateMarketComparison,
    ExistingAuditReference,
    KeywordResearchV2Request,
    KeywordResearchV2Response,
    MarketScope,
    RegisteredEvidenceReference,
)
from sga.keyword_research_v2.topic_intelligence import analyze_keyword_research_v23

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
FETCHED = NOW - timedelta(days=1)
URL_ADAPTER = TypeAdapter(AnyHttpUrl)
PAGE_URL = "https://guavatrees.com/services/tree-care"
PROPERTY_URL = "https://guavatrees.com/"
COMPETITOR_URL = "https://arbora.example/services/tree-pruning"


def _page(
    url: str = PAGE_URL, *, body: str = "Tree care and oak pruning services."
) -> PageEvidence:
    return PageEvidence(
        final_url=URL_ADAPTER.validate_python(url),
        requested_url=URL_ADAPTER.validate_python(url),
        http_status=200,
        page_title="Tree Care Services",
        meta_robots=[],
        headings=["Tree Care Services", "Oak Pruning"],
        heading_elements=[
            HeadingEvidence(tag="h1", text="Tree Care Services"),
            HeadingEvidence(tag="h2", text="Oak Pruning"),
        ],
        heading_structure_available=True,
        internal_links=[],
        outbound_links=[],
        images=[],
        link_evidence_available=True,
        link_evidence_complete=True,
        main_text=body,
        word_count=len(body.split()),
        main_content_available=True,
        main_content_source="main",
        fetched_at=FETCHED,
        content_fingerprint=hashlib.sha256(f"{url}|{body}".encode()).hexdigest(),
    )


def _crawl(*pages: PageEvidence) -> CrawlResponse:
    return CrawlResponse(
        requested_url=PROPERTY_URL,
        pages=list(pages),
        failures=[],
        site_discovery_urls=[page.final_url for page in pages],
        request_count=len(pages),
        elapsed_ms=2,
        completed_at=FETCHED,
    )


def _m5(crawl: CrawlResponse | None = None) -> KeywordAuditResponse:
    crawl = crawl or _crawl(_page())
    request = KeywordAuditRequest(
        audited_at=NOW,
        crawl_evidence=crawl,
        keyword_evidence=[
            KeywordEvidence(
                keyword="tree pruning",
                evidence_kind="search_query_evidence",
                source_name="fixture export",
                observed_at=FETCHED,
                evidence_status="provider_reported",
                page_urls=[crawl.pages[0].final_url],
            )
        ],
    )
    return KeywordIntelligenceEngine().analyze(crawl, request)


def _v2_request(
    *,
    audit_references: list[ExistingAuditReference] | None = None,
    trusted: list[RegisteredEvidenceReference] | None = None,
    pages: list[str] | None = None,
    markets: list[MarketScope] | None = None,
    languages: list[str] | None = None,
    aggregate: AggregateMarketComparison | None = None,
) -> KeywordResearchV2Request:
    return KeywordResearchV2Request(
        audit_id="M10.1-fixture-audit",
        audited_at=NOW,
        canonical_property_url=PROPERTY_URL,
        authorized_target_pages=pages or [PAGE_URL],
        market_scopes=markets or [],
        requested_language_scopes=languages or [],
        existing_audit_references=audit_references or [],
        trusted_source_references=trusted or [],
        aggregate_market_comparison=aggregate,
    )


def _m5_reference(
    audit: KeywordAuditResponse,
) -> tuple[ExistingAuditReference, RegisteredEvidenceReference]:
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    return (
        ExistingAuditReference(
            module="M5",
            audit_id=audit.audit_id,
            evidence_ids=[candidate.keyword_id],
        ),
        RegisteredEvidenceReference(
            module="M5",
            evidence_id=candidate.keyword_id,
            parent_audit_id=audit.audit_id,
            ownership="first_party",
            canonical_property_url=PROPERTY_URL,
            canonical_page_url=PAGE_URL,
        ),
    )


def _m6(
    *,
    evidence_ref: str | None = None,
    affected_url: str = PAGE_URL,
    integrated: list[IntegratedEvidenceReference] | None = None,
) -> AdvancedContentAuditResponse:
    findings = []
    if evidence_ref is not None:
        findings.append(
            AdvancedContentFinding(
                finding_id="M6-1234567890abcdef",
                rule_id="M6_TOPIC_COVERAGE_REVIEW",
                affected_url=affected_url,
                title="Review topic coverage",
                status="inferred",
                priority="low",
                confidence=0.4,
                evidence=[
                    ContentEvidence(
                        reference=evidence_ref,
                        observed="Supplied source observation",
                        provenance="registered test source",
                    )
                ],
                decision="NEEDS_HUMAN_REVIEW",
                rationale="A supplied topic may merit editorial review.",
                recommendation="Review the supplied page evidence.",
                limitations=["No ranking or demand inference."],
                missing_information=[],
                acceptance_tests=["An editor verifies the page scope."],
            )
        )
    return AdvancedContentAuditResponse(
        audit_id="M6-AUDIT-1234567890abcdef",
        audited_at=NOW,
        requested_url=PROPERTY_URL,
        pages_analyzed=1,
        profiles=[],
        findings=findings,
        unavailable_checks=[],
        interview_briefs=[],
        engagement_observations=[],
        snippet_assessments=[],
        trust_assessments=[],
        integrated_evidence=integrated or [],
        semantic_advisories=[],
        semantic_analysis_status="not_requested",
        summary="Validated synthetic M6 response.",
    )


def _m7_pair() -> tuple[CompetitorAuditRequest, CompetitorAuditResponse]:
    request = CompetitorAuditRequest.model_validate(
        {
            "audited_at": NOW,
            "guava_crawl_evidence": _crawl(_page()).model_dump(mode="json"),
            "guava_service_page_urls": [PAGE_URL],
            "target_services": ["tree pruning"],
            "target_audiences": ["homeowners"],
            "target_markets": ["India"],
            "candidates": [
                {
                    "candidate_id": "arbora",
                    "name": "Arbora",
                    "homepage_url": "https://arbora.example/",
                    "profile": {
                        "services": ["tree pruning"],
                        "audiences": ["homeowners"],
                        "markets": ["India"],
                        "business_type": "service_provider",
                        "evidence_ids": ["arbora-page"],
                    },
                    "pages": [
                        {
                            "evidence_id": "arbora-page",
                            "url": COMPETITOR_URL,
                            "observed_at": FETCHED,
                            "source_name": "supplied fixture",
                            "page_type": "service",
                            "title": "Tree pruning for homeowners in India",
                            "headings": ["Tree pruning"],
                            "main_text": "Tree pruning for homeowners in India.",
                            "extraction_complete": True,
                        }
                    ],
                }
            ],
        }
    )
    return request, CompetitorIntelligenceEngine().analyze(request)


def test_m5_candidates_adapt_deterministically_without_mutation() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(
        audit_references=[audit_ref],
        trusted=[source_ref],
    )
    before = audit.model_dump(mode="json")

    first = adapt_keyword_research_v2(request, m5=audit)
    second = adapt_keyword_research_v2(request, m5=audit)

    candidate = next(
        item for item in first.keyword_topic_candidates if item.term == "tree pruning"
    )
    assert candidate.source_audit_id == audit.audit_id
    assert candidate.evidence_ids == [candidate.candidate_id]
    assert candidate.source_intent.original_label == "unknown"
    assert candidate.source_intent.normalized_label == "unknown"
    expected_mappings = [
        item
        for item in audit.page_mappings
        if item.keyword_id == candidate.candidate_id
    ]
    assert expected_mappings
    assert candidate.associated_page_urls == sorted(
        {
            str(url)
            for item in audit.keywords
            if item.keyword_id == candidate.candidate_id
            for url in item.page_urls
        }
    )
    assert {
        (item.page_url, item.candidate_role, item.mapping_status)
        for item in candidate.m5_page_mappings
    } == {
        (item.page_url, item.candidate_role, item.mapping_status)
        for item in expected_mappings
    }
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert first.deterministic_identifiers == sorted(first.deterministic_identifiers)
    assert audit.model_dump(mode="json") == before
    assert first.existing_audit_summaries[0].module == "M5"
    assert first.unavailable_metrics == [
        "search_volume",
        "ranking_position",
        "keyword_difficulty",
        "cost_per_click",
        "traffic",
        "clicks",
        "conversions",
    ]


def test_m10_3_competitor_gap_stays_competitor_owned_and_unconfirmed() -> None:
    m7_request, m7_response = _m7_pair()
    gap = CompetitorGap(
        finding_id="M7-0123456789abcdef",
        candidate_id="arbora",
        topic="arborist assessment",
        status="CANDIDATE_GAP",
        guava_page_urls=[URL_ADAPTER.validate_python(PAGE_URL)],
        competitor_evidence_refs=["arbora-page"],
        guava_evidence_refs=[],
        rationale="Offline candidate comparison.",
    )
    m7_response = CompetitorAuditResponse.model_validate(
        m7_response.model_copy(update={"gaps": [gap]}).model_dump(mode="python")
    )
    request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[
            RegisteredEvidenceReference(
                module="M7",
                evidence_id="arbora-page",
                ownership="competitor",
                canonical_competitor_url=COMPETITOR_URL,
            )
        ],
    )

    result = analyze_keyword_research_v23(
        request,
        m7=m7_response,
        m7_request=m7_request,
    )

    finding = result.topic_gap_findings[0]
    competitor_record = next(
        item
        for item in result.foundation.source_response.evidence_records
        if item.evidence_id == "arbora-page"
    )
    assert competitor_record.ownership == "competitor"
    assert finding.competitor_evidence_references == ["arbora-page"]
    assert finding.first_party_evidence_references == []
    assert finding.status == "insufficient_evidence"
    assert finding.search_opportunity_status == "not_a_ranking_claim"
    assert "ranking" in finding.limitations[1]


def test_m10_3_rejects_competitor_gap_evidence_from_another_candidate() -> None:
    m7_request, m7_response = _m7_pair()
    gap = CompetitorGap(
        finding_id="M7-1123456789abcdef",
        candidate_id="arbora",
        topic="arborist assessment",
        status="CANDIDATE_GAP",
        guava_page_urls=[URL_ADAPTER.validate_python(PAGE_URL)],
        competitor_evidence_refs=["forged-competitor-page"],
        rationale="Adversarial fixture.",
    )
    m7_response = m7_response.model_copy(update={"gaps": [gap]})
    request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[
            RegisteredEvidenceReference(
                module="M7",
                evidence_id="arbora-page",
                ownership="competitor",
                canonical_competitor_url=COMPETITOR_URL,
            )
        ],
    )

    with pytest.raises(
        ValueError,
        match="competitor reference from another candidate",
    ):
        analyze_keyword_research_v23(
            request,
            m7=m7_response,
            m7_request=m7_request,
        )


def test_m10_3_rejects_unbounded_competitor_topic_text() -> None:
    m7_request, m7_response = _m7_pair()
    gap = CompetitorGap(
        finding_id="M7-2123456789abcdef",
        candidate_id="arbora",
        topic="x" * 201,
        status="CANDIDATE_GAP",
        guava_page_urls=[URL_ADAPTER.validate_python(PAGE_URL)],
        competitor_evidence_refs=["arbora-page"],
        rationale="Oversized adversarial fixture.",
    )
    m7_response = m7_response.model_copy(update={"gaps": [gap]})
    request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[
            RegisteredEvidenceReference(
                module="M7",
                evidence_id="arbora-page",
                ownership="competitor",
                canonical_competitor_url=COMPETITOR_URL,
            )
        ],
    )

    with pytest.raises(ValueError, match="M7 topic exceeds"):
        analyze_keyword_research_v23(
            request,
            m7=m7_response,
            m7_request=m7_request,
        )


def test_m5_mapping_targets_can_be_other_authorized_pages() -> None:
    other_page = "https://guavatrees.com/guides/tree-health"
    audit = _m5(_crawl(_page(), _page(other_page)))
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(
        audit_references=[audit_ref],
        trusted=[source_ref],
        pages=[PAGE_URL, other_page],
    )

    result = adapt_keyword_research_v2(request, m5=audit)
    candidate = next(
        item for item in result.keyword_topic_candidates if item.term == "tree pruning"
    )

    assert candidate.associated_page_urls == [PAGE_URL]
    assert other_page not in candidate.associated_page_urls
    assert any(item.page_url == other_page for item in candidate.m5_page_mappings)
    assert {item.page_url for item in candidate.m5_page_mappings} == {
        item.page_url
        for item in audit.page_mappings
        if item.keyword_id == candidate.candidate_id
    }


def test_m5_candidates_without_trusted_associations_are_abstained() -> None:
    audit = _m5()
    reference = ExistingAuditReference(module="M5", audit_id=audit.audit_id)

    result = adapt_keyword_research_v2(
        _v2_request(audit_references=[reference]),
        m5=audit,
    )

    assert result.keyword_topic_candidates == []
    assert result.evidence_records == []
    assert any("trusted source registration" in item for item in result.abstentions)


@pytest.mark.parametrize(
    ("source_label", "expected"),
    [
        ("informational", "informational"),
        ("navigational", "navigational"),
        ("commercial_investigation", "commercial_investigation"),
        ("transactional", "transactional"),
        ("mixed", "mixed"),
        ("unknown", "unknown"),
    ],
)
def test_intent_labels_are_preserved_without_semantic_promotion(
    source_label: str,
    expected: str,
) -> None:
    audit = _m5()
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    changed_candidate = candidate.model_copy(update={"intent": source_label})
    audit = audit.model_copy(
        update={
            "keywords": [
                changed_candidate if item.keyword_id == candidate.keyword_id else item
                for item in audit.keywords
            ]
        }
    )
    audit_ref, source_ref = _m5_reference(audit)

    result = adapt_keyword_research_v2(
        _v2_request(audit_references=[audit_ref], trusted=[source_ref]),
        m5=audit,
    )

    intent = next(
        item for item in result.keyword_topic_candidates if item.term == "tree pruning"
    ).source_intent
    assert intent.original_label == source_label
    assert intent.normalized_label == expected


def test_intent_vocabulary_maps_all_declared_labels_and_abstains_on_unknowns() -> None:
    for label in (
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "transactional",
        "mixed",
        "unknown",
    ):
        mapped = _normalize_intent(label, "low")
        assert mapped.original_label == label
        assert mapped.normalized_label == label
    ambiguous = _normalize_intent("local-service", "high")
    assert ambiguous.original_label == "local-service"
    assert ambiguous.normalized_label == "unknown"
    assert ambiguous.evidence_sufficiency == "insufficient"
    for label in ("mixed", "unknown"):
        uncertain = _normalize_intent(label, "high")
        assert uncertain.normalized_label == label
        assert uncertain.evidence_sufficiency == "low"


def test_malformed_intents_and_unapproved_metrics_are_rejected() -> None:
    audit = _m5()
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])

    malformed_intent = candidate.model_copy(update={"intent": "purchase"})
    with pytest.raises(ValidationError):
        adapt_keyword_research_v2(
            request,
            m5=audit.model_copy(
                update={
                    "keywords": [
                        malformed_intent
                        if item.keyword_id == candidate.keyword_id
                        else item
                        for item in audit.keywords
                    ]
                }
            ),
        )

    result = adapt_keyword_research_v2(request, m5=audit)
    record = next(
        item
        for item in result.evidence_records
        if item.evidence_id == candidate.keyword_id
    )
    tampered = record.model_dump(mode="python")
    tampered["search_volume"] = 1200
    with pytest.raises(ValidationError):
        type(record).model_validate(tampered)


def test_naive_source_timestamps_and_unapproved_modules_fail_closed() -> None:
    audit = _m5()
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])
    naive_provenance = candidate.provenance[0].model_copy(
        update={"observed_at": datetime(2026, 10, 21, 12, 0)}
    )
    tampered_candidate = candidate.model_copy(update={"provenance": [naive_provenance]})
    with pytest.raises(ValueError, match="must include a timezone"):
        adapt_keyword_research_v2(
            request,
            m5=audit.model_copy(
                update={
                    "keywords": [
                        tampered_candidate
                        if item.keyword_id == candidate.keyword_id
                        else item
                        for item in audit.keywords
                    ]
                }
            ),
        )
    with pytest.raises(ValidationError):
        RegisteredEvidenceReference.model_validate(
            {
                "module": "GSC",
                "evidence_id": "provider-row",
                "ownership": "provider",
                "provider_name": "test-only",
            }
        )


def test_market_scopes_are_explicit_and_legacy_evidence_stays_unsegmented() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    markets = [
        MarketScope(market_id="india-en", country_code="IN", language_code="en"),
        MarketScope(market_id="uae-ar", country_code="AE", language_code="ar"),
        MarketScope(market_id="saudi-ar", country_code="SA", language_code="ar"),
    ]
    request = _v2_request(
        audit_references=[audit_ref],
        trusted=[source_ref],
        markets=markets,
        languages=["en", "ar"],
        aggregate=AggregateMarketComparison(
            aggregate_id="gcc-and-india-review",
            market_ids=["india-en", "uae-ar", "saudi-ar"],
            rationale="Explicit aggregate comparison authorization.",
        ),
    )

    result = adapt_keyword_research_v2(request, m5=audit)

    assert [item.market_id for item in result.market_scopes] == [
        "india-en",
        "uae-ar",
        "saudi-ar",
    ]
    assert result.aggregate_market_comparison is not None
    assert result.aggregate_market_comparison.market_ids == [
        "india-en",
        "uae-ar",
        "saudi-ar",
    ]
    assert all(item.market_id is None for item in result.evidence_records)
    assert all(item.language_code is None for item in result.evidence_records)
    assert result.evidence_completeness == "partial"
    assert any("no source market/language evidence" in item for item in result.warnings)


def test_m6_page_scoped_integrated_evidence_is_adapted() -> None:
    page = _page()
    crawl = _crawl(page)
    m5_audit = _m5(crawl)
    m5_audit_ref, m5_source_ref = _m5_reference(m5_audit)
    m6_audit = _m6(
        integrated=[
            IntegratedEvidenceReference(
                module="M2",
                reference=f"content_fingerprint:{page.content_fingerprint}",
                url=PAGE_URL,
                observed_at=FETCHED,
                summary="Read-only extraction from the authorized page.",
            )
        ]
    )
    m6_reference = ExistingAuditReference(
        module="M6",
        audit_id=m6_audit.audit_id,
        evidence_ids=[m6_audit.integrated_evidence[0].reference],
    )
    m6_source = RegisteredEvidenceReference(
        module="M2",
        evidence_id=m6_audit.integrated_evidence[0].reference,
        parent_audit_id=m6_audit.audit_id,
        ownership="first_party",
        canonical_property_url=PROPERTY_URL,
        canonical_page_url=PAGE_URL,
    )
    request = _v2_request(
        audit_references=[m5_audit_ref, m6_reference],
        trusted=[m5_source_ref, m6_source],
    )
    m5_before = m5_audit.model_dump(mode="json")
    m6_before = m6_audit.model_dump(mode="json")

    result = adapt_keyword_research_v2(request, m5=m5_audit, m6=m6_audit)

    adapted = next(
        item
        for item in result.evidence_records
        if item.evidence_id == m6_audit.integrated_evidence[0].reference
    )
    assert adapted.canonical_page_url == PAGE_URL
    assert adapted.parent_audit_id == m6_audit.audit_id
    assert adapted.ownership == "first_party"
    assert adapted.verification_status == "insufficient"
    assert m5_audit.model_dump(mode="json") == m5_before
    assert m6_audit.model_dump(mode="json") == m6_before


def test_m6_positive_finding_requires_same_registered_page_reference() -> None:
    audit = _m5()
    m5_ref, source_ref = _m5_reference(audit)
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    m6_audit = _m6(evidence_ref=candidate.keyword_id)
    m6_ref = ExistingAuditReference(module="M6", audit_id=m6_audit.audit_id)

    valid = adapt_keyword_research_v2(
        _v2_request(audit_references=[m5_ref, m6_ref], trusted=[source_ref]),
        m5=audit,
        m6=m6_audit,
    )
    assert "M6-1234567890abcdef" in {
        item.evidence_id for item in valid.evidence_records
    }

    other_page = "https://guavatrees.com/guides/tree-care"
    m6_tampered = m6_audit.model_copy(
        update={
            "findings": [
                m6_audit.findings[0].model_copy(update={"affected_url": other_page})
            ]
        }
    )
    request = _v2_request(
        audit_references=[m5_ref, m6_ref],
        trusted=[source_ref],
        pages=[PAGE_URL, other_page],
    )
    abstained = adapt_keyword_research_v2(
        request,
        m5=audit,
        m6=m6_tampered,
    )
    assert "M6-1234567890abcdef" not in {
        item.evidence_id for item in abstained.evidence_records
    }
    assert any("same audited page" in item for item in abstained.abstentions)


def test_m6_unregistered_or_missing_page_reference_never_becomes_positive() -> None:
    m6_audit = _m6(evidence_ref="M2:forged-page")
    request = _v2_request(
        audit_references=[
            ExistingAuditReference(module="M6", audit_id=m6_audit.audit_id)
        ]
    )

    result = adapt_keyword_research_v2(request, m6=m6_audit)

    assert result.evidence_records == []
    assert result.evidence_completeness == "insufficient"
    assert any("unregistered" in item for item in result.abstentions)

    integrated = IntegratedEvidenceReference(
        module="M2",
        reference="content_fingerprint:missing-page-binding",
        url=PAGE_URL,
        observed_at=FETCHED,
        summary="Unproven integrated source.",
    )
    unbound_m6 = _m6(integrated=[integrated])
    unbound_request = _v2_request(
        audit_references=[
            ExistingAuditReference(module="M6", audit_id=unbound_m6.audit_id)
        ],
        trusted=[
            RegisteredEvidenceReference(
                module="M2",
                evidence_id=integrated.reference,
                parent_audit_id=unbound_m6.audit_id,
                ownership="first_party",
                canonical_property_url=PROPERTY_URL,
            )
        ],
    )
    with pytest.raises(ValueError, match="page is conflicting or missing"):
        adapt_keyword_research_v2(unbound_request, m6=unbound_m6)

    duplicate = IntegratedEvidenceReference(
        module="M2",
        reference="content_fingerprint:conflicting-period",
        url=PAGE_URL,
        observed_at=FETCHED - timedelta(hours=1),
        summary="Conflicting duplicate association.",
    )
    duplicate_m6 = _m6(
        integrated=[
            IntegratedEvidenceReference(
                module="M2",
                reference=duplicate.reference,
                url=PAGE_URL,
                observed_at=FETCHED,
                summary="First association.",
            ),
            duplicate,
        ]
    )
    duplicate_request = _v2_request(
        audit_references=[
            ExistingAuditReference(module="M6", audit_id=duplicate_m6.audit_id)
        ],
        trusted=[
            RegisteredEvidenceReference(
                module="M2",
                evidence_id=duplicate.reference,
                parent_audit_id=duplicate_m6.audit_id,
                ownership="first_party",
                canonical_property_url=PROPERTY_URL,
                canonical_page_url=PAGE_URL,
            )
        ],
    )
    duplicate_result = adapt_keyword_research_v2(
        duplicate_request,
        m6=duplicate_m6,
    )
    assert duplicate_result.evidence_records == []
    assert any(
        "conflicting page or timestamp associations" in item
        for item in duplicate_result.warnings
    )


def test_cross_property_and_tampered_m5_page_references_are_rejected() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    with pytest.raises(ValidationError):
        _v2_request(
            audit_references=[audit_ref],
            trusted=[source_ref],
            pages=["https://example.org/other"],
        )

    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    tampered_candidate = candidate.model_copy(
        update={"page_urls": ["https://example.org/other"]}
    )
    tampered_audit = audit.model_copy(
        update={
            "keywords": [
                tampered_candidate,
                *[item for item in audit.keywords if item != candidate],
            ]
        }
    )
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])
    with pytest.raises(ValueError, match="authorized HTTPS policy"):
        adapt_keyword_research_v2(request, m5=tampered_audit)


def test_forged_duplicate_and_unrelated_audit_references_fail_closed() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    with pytest.raises(ValidationError):
        RegisteredEvidenceReference(
            module="M5",
            evidence_id="bad id with spaces",
            parent_audit_id=audit.audit_id,
            ownership="first_party",
        )
    with pytest.raises(ValidationError):
        _v2_request(
            trusted=[
                source_ref,
                source_ref.model_copy(update={"canonical_page_url": None}),
            ]
        )
    wrong_audit_reference = ExistingAuditReference(
        module="M5",
        audit_id="KEYWORD-AUDIT-0000000000000000",
    )
    with pytest.raises(ValueError, match="audit ID"):
        adapt_keyword_research_v2(
            _v2_request(audit_references=[wrong_audit_reference]),
            m5=audit,
        )
    forged_registry = source_ref.model_copy(
        update={"evidence_id": "KEYWORD-deadbeefdeadbeef"}
    )
    with pytest.raises(ValueError, match="absent from both M5 and M6"):
        adapt_keyword_research_v2(
            _v2_request(audit_references=[audit_ref], trusted=[forged_registry]),
            m5=audit,
        )


def test_market_language_country_and_aggregate_boundaries() -> None:
    for values in [
        {"market_id": "x", "country_code": "XX"},
        {"market_id": "x", "country_code": "IN", "language_code": "EN"},
        {"market_id": "x", "country_code": "AE", "region_code": "uae"},
    ]:
        with pytest.raises(ValidationError):
            MarketScope.model_validate(values)
    assert (
        MarketScope(
            market_id="india-zh",
            country_code="IN",
            language_code="zh-Hant",
        ).language_code
        == "zh-Hant"
    )
    with pytest.raises(ValidationError):
        MarketScope(market_id="bad-tag", country_code="IN", language_code="EN-us")
    assert (
        MarketScope(
            market_id="india-delhi-en",
            country_code="IN",
            region_code="IN-DL",
            language_code="en",
        ).region_code
        == "IN-DL"
    )
    with pytest.raises(ValidationError):
        MarketScope(
            market_id="uae-india-region",
            country_code="AE",
            region_code="IN-DL",
        )
    with pytest.raises(ValidationError):
        MarketScope(
            market_id="bad-coverage",
            country_code="IN",
            data_source_market_coverage=["", "x" * 81],
        )
    with pytest.raises(ValidationError):
        _v2_request(languages=["en", "en"])
    with pytest.raises(ValidationError):
        _v2_request(
            markets=[
                MarketScope(market_id="india-en", country_code="IN", language_code="en")
            ],
            languages=["en"],
            aggregate=AggregateMarketComparison(
                aggregate_id="invalid",
                market_ids=["india-en", "uae-en"],
                rationale="References a market not requested.",
            ),
        )
    ten_markets = [
        MarketScope(
            market_id=f"market-{index}",
            country_code=country,
        )
        for index, country in enumerate(
            ["IN", "AE", "SA", "BH", "KW", "OM", "QA", "IN", "AE", "SA"]
        )
    ]
    request = _v2_request(markets=ten_markets)
    assert len(request.market_scopes) == 10
    with pytest.raises(ValidationError):
        _v2_request(
            markets=[*ten_markets, MarketScope(market_id="extra", country_code="IN")]
        )


def test_stale_and_future_evidence_are_not_presented_as_current() -> None:
    stale_time = NOW - timedelta(days=500)
    page = _page()
    stale_audit = _m5(_crawl(page))
    old_candidate = next(
        item for item in stale_audit.keywords if item.keyword == "tree pruning"
    )
    old_provenance = old_candidate.provenance[0].model_copy(
        update={"observed_at": stale_time}
    )
    stale_candidate = old_candidate.model_copy(
        update={"provenance": [old_provenance, *old_candidate.provenance[1:]]}
    )
    stale_audit = stale_audit.model_copy(
        update={
            "keywords": [
                stale_candidate if item.keyword_id == old_candidate.keyword_id else item
                for item in stale_audit.keywords
            ]
        }
    )
    audit_ref, source_ref = _m5_reference(stale_audit)
    result = adapt_keyword_research_v2(
        _v2_request(audit_references=[audit_ref], trusted=[source_ref]),
        m5=stale_audit,
    )
    stale_record = next(
        item
        for item in result.evidence_records
        if item.evidence_id == old_candidate.keyword_id
    )
    assert stale_record.verification_status == "insufficient"
    assert any("stale source evidence" in item for item in result.warnings)

    future_candidate = old_candidate.model_copy(
        update={
            "provenance": [
                old_candidate.provenance[0].model_copy(
                    update={"observed_at": NOW + timedelta(days=1)}
                ),
                *old_candidate.provenance[1:],
            ]
        }
    )
    future_audit = stale_audit.model_copy(
        update={
            "keywords": [
                future_candidate
                if item.keyword_id == old_candidate.keyword_id
                else item
                for item in stale_audit.keywords
            ]
        }
    )
    with pytest.raises(ValueError, match="follows the requested audit"):
        adapt_keyword_research_v2(
            _v2_request(audit_references=[audit_ref], trusted=[source_ref]),
            m5=future_audit,
        )


def test_m7_evidence_remains_competitor_owned_and_market_unsegmented() -> None:
    competitor_request, competitor_response = _m7_pair()
    source_reference = RegisteredEvidenceReference(
        module="M7",
        evidence_id="arbora-page",
        ownership="competitor",
        canonical_competitor_url=COMPETITOR_URL,
    )
    request = _v2_request(
        audit_references=[
            ExistingAuditReference(
                module="M7",
                evidence_ids=["arbora-page"],
            )
        ],
        trusted=[source_reference],
        markets=[
            MarketScope(market_id="india-en", country_code="IN", language_code="en")
        ],
        languages=["en"],
    )
    response_before = competitor_response.model_dump(mode="json")

    result = adapt_keyword_research_v2(
        request,
        m7=competitor_response,
        m7_request=competitor_request,
    )

    record = next(
        item for item in result.evidence_records if item.evidence_id == "arbora-page"
    )
    assert record.ownership == "competitor"
    assert record.canonical_property_url is None
    assert record.canonical_competitor_url == COMPETITOR_URL
    assert record.parent_audit_id is None
    assert record.market_id is None
    assert record.language_code is None
    assert record.interpretation is None
    assert record.source_intent is not None
    assert record.source_intent.original_label == "unknown"
    assert record.source_intent.normalized_label == "unknown"
    assert competitor_response.model_dump(mode="json") == response_before
    tampered_interpretation = competitor_response.model_copy(
        update={
            "comparisons": [
                competitor_response.comparisons[0].model_copy(
                    update={"summary": "Search volume is 100000 and rankings are #1."}
                ),
                *competitor_response.comparisons[1:],
            ]
        }
    )
    tampered_result = adapt_keyword_research_v2(
        request,
        m7=tampered_interpretation,
        m7_request=competitor_request,
    )
    assert tampered_result.model_dump(mode="json") == result.model_dump(mode="json")
    assert "M7 exposes no audit ID" in " ".join(
        result.existing_audit_summaries[2].limitations
    )
    assert all(item.source_module == "M7" for item in record.field_provenance)

    without_registration = adapt_keyword_research_v2(
        _v2_request(
            audit_references=[
                ExistingAuditReference(
                    module="M7",
                    evidence_ids=["arbora-page"],
                )
            ]
        ),
        m7=competitor_response,
        m7_request=competitor_request,
    )
    assert without_registration.evidence_records == []
    assert any(
        "trusted source registration" in item for item in without_registration.warnings
    )


def test_m7_cross_domain_citation_and_fake_parent_audit_are_rejected() -> None:
    competitor_request, competitor_response = _m7_pair()
    with pytest.raises(ValidationError, match="M7 does not expose"):
        RegisteredEvidenceReference(
            module="M7",
            evidence_id="arbora-page",
            parent_audit_id="M7-fabricated-audit",
            ownership="competitor",
            canonical_competitor_url=COMPETITOR_URL,
        )

    altered_response = competitor_response.model_copy(
        update={
            "comparisons": [
                competitor_response.comparisons[0].model_copy(
                    update={
                        "competitor_page_url": URL_ADAPTER.validate_python(
                            "https://other.example/page"
                        )
                    }
                ),
                *competitor_response.comparisons[1:],
            ]
        }
    )
    request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[
            RegisteredEvidenceReference(
                module="M7",
                evidence_id="arbora-page",
                ownership="competitor",
                canonical_competitor_url=COMPETITOR_URL,
            )
        ],
    )
    with pytest.raises(ValueError, match="outside its competitor candidate"):
        adapt_keyword_research_v2(
            request,
            m7=altered_response,
            m7_request=competitor_request,
        )

    forged_citation = competitor_response.model_copy(
        update={
            "comparisons": [
                competitor_response.comparisons[0].model_copy(
                    update={"guava_evidence_refs": ["M2:https://evil.example/"]}
                ),
                *competitor_response.comparisons[1:],
            ]
        }
    )
    with pytest.raises(ValueError, match="unknown first-party evidence reference"):
        adapt_keyword_research_v2(
            request,
            m7=forged_citation,
            m7_request=competitor_request,
        )

    request_data = competitor_request.model_dump(mode="json")
    original_candidate_data = request_data["candidates"][0]
    other_candidate = {
        **original_candidate_data,
        "profile": {**original_candidate_data["profile"]},
        "pages": [{**original_candidate_data["pages"][0]}],
    }
    other_candidate["candidate_id"] = "bamboo"
    other_candidate["name"] = "Bamboo"
    other_candidate["homepage_url"] = "https://bamboo.example/"
    other_candidate["profile"]["evidence_ids"] = ["bamboo-page"]
    other_candidate["pages"][0]["evidence_id"] = "bamboo-page"
    other_candidate["pages"][0]["url"] = "https://bamboo.example/services/tree-pruning"
    request_data["candidates"].append(other_candidate)
    two_competitor_request = CompetitorAuditRequest.model_validate(request_data)
    two_competitor_response = CompetitorIntelligenceEngine().analyze(
        two_competitor_request
    )
    original_gap = next(
        item for item in two_competitor_response.gaps if item.candidate_id == "arbora"
    )
    cross_candidate_gap = original_gap.model_copy(
        update={"competitor_evidence_refs": ["bamboo-page"]}
    )
    tampered_gap_response = two_competitor_response.model_copy(
        update={
            "gaps": [
                cross_candidate_gap,
                *[
                    item
                    for item in two_competitor_response.gaps
                    if item.finding_id != original_gap.finding_id
                ],
            ]
        }
    )
    two_competitor_v2_request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[
            RegisteredEvidenceReference(
                module="M7",
                evidence_id=evidence_id,
                ownership="competitor",
                canonical_competitor_url=page_url,
            )
            for evidence_id, page_url in [
                ("arbora-page", COMPETITOR_URL),
                ("bamboo-page", "https://bamboo.example/services/tree-pruning"),
            ]
        ],
    )
    with pytest.raises(ValueError, match="from another candidate"):
        adapt_keyword_research_v2(
            two_competitor_v2_request,
            m7=tampered_gap_response,
            m7_request=two_competitor_request,
        )


def test_empty_input_and_legacy_contract_names_remain_available(tmp_path) -> None:
    request = _v2_request(pages=[])
    result = adapt_keyword_research_v2(request)
    assert result.evidence_completeness == "insufficient"
    assert result.keyword_topic_candidates == []
    assert result.evidence_records == []
    assert len(result.existing_audit_summaries) == 3
    assert {
        REPORT_JSON,
        KEYWORD_OPPORTUNITIES,
        KEYWORD_IMPLEMENTATION_PLAN,
        TOPIC_CLUSTER_PLAN,
    } == {
        "keyword_intelligence_audit.json",
        "KEYWORD_OPPORTUNITIES.md",
        "KEYWORD_IMPLEMENTATION_PLAN.md",
        "TOPIC_CLUSTER_PLAN.md",
    }
    assert list(tmp_path.iterdir()) == []


def test_response_revalidation_rejects_tampered_page_scope() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    result = adapt_keyword_research_v2(
        _v2_request(
            audit_references=[audit_ref],
            trusted=[source_ref],
            pages=[PAGE_URL, "https://guavatrees.com/guides/tree-care"],
        ),
        m5=audit,
    )
    evidence = next(
        item
        for item in result.evidence_records
        if item.evidence_id == source_ref.evidence_id
    )
    tampered = result.model_copy(
        update={
            "evidence_records": [
                evidence.model_copy(
                    update={
                        "canonical_page_url": "https://guavatrees.com/not-authorized"
                    }
                ),
                *[
                    item
                    for item in result.evidence_records
                    if item.evidence_id != evidence.evidence_id
                ],
            ]
        }
    )
    with pytest.raises(ValidationError, match="outside response authorization"):
        type(result).model_validate(tampered.model_dump(mode="python"))


def test_trusted_response_validation_rejects_forged_nested_source_reference() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])
    result = adapt_keyword_research_v2(request, m5=audit)

    emitted_payload = result.model_dump(mode="json")
    emitted_payload["evidence_records"][0]["field_provenance"][0][
        "source_reference"
    ] = "M2:forged-outside-registry"
    structurally_valid = KeywordResearchV2Response.model_validate(emitted_payload)
    assert (
        structurally_valid.evidence_records[0].field_provenance[0].source_reference
        == "M2:forged-outside-registry"
    )

    with pytest.raises(ValueError, match="trusted source registry"):
        validate_keyword_research_v2_response(
            json.dumps(emitted_payload),
            request=request,
            m5=audit,
        )


def test_trusted_validation_checks_every_nested_reference_and_scope() -> None:
    m5_audit = _m5()
    m5_audit_ref, m5_source_ref = _m5_reference(m5_audit)
    m6_audit = _m6(evidence_ref=m5_source_ref.evidence_id)
    request = _v2_request(
        audit_references=[
            m5_audit_ref,
            ExistingAuditReference(module="M6", audit_id=m6_audit.audit_id),
        ],
        trusted=[m5_source_ref],
    )
    response = adapt_keyword_research_v2(request, m5=m5_audit, m6=m6_audit)
    source_locations = [
        (record_index, field_index)
        for record_index, record in enumerate(response.evidence_records)
        for field_index, _field in enumerate(record.field_provenance)
    ]
    assert len(source_locations) >= 2

    for record_index, field_index in source_locations:
        forged_payload = response.model_dump(mode="json")
        forged_payload["evidence_records"][record_index]["field_provenance"][
            field_index
        ]["source_reference"] = "M2:forged-outside-registry"
        with pytest.raises(ValueError, match="trusted source registry"):
            validate_keyword_research_v2_response(
                forged_payload,
                request=request,
                m5=m5_audit,
                m6=m6_audit,
            )

    altered_field_cases = []
    wrong_module_payload = response.model_dump(mode="json")
    wrong_module_payload["evidence_records"][0]["field_provenance"][0][
        "source_module"
    ] = "M6"
    altered_field_cases.append(wrong_module_payload)

    duplicate_payload = response.model_dump(mode="json")
    first_provenance = duplicate_payload["evidence_records"][0]["field_provenance"][0]
    duplicate_payload["evidence_records"][0]["field_provenance"].append(
        deepcopy(first_provenance)
    )
    altered_field_cases.append(duplicate_payload)

    missing_payload = response.model_dump(mode="json")
    missing_payload["evidence_records"][0]["field_provenance"] = []
    altered_field_cases.append(missing_payload)

    for payload in altered_field_cases:
        with pytest.raises(
            ValueError,
            match="trusted source registry|trusted source inputs",
        ):
            validate_keyword_research_v2_response(
                payload,
                request=request,
                m5=m5_audit,
                m6=m6_audit,
            )


def test_trusted_validation_rejects_scope_and_ownership_substitution() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(
        audit_references=[audit_ref],
        trusted=[source_ref],
        pages=[PAGE_URL, "https://guavatrees.com/guides/tree-care"],
        markets=[
            MarketScope(market_id="india-en", country_code="IN", language_code="en")
        ],
        languages=["en"],
    )
    response = adapt_keyword_research_v2(request, m5=audit)

    for scope_field, scope_value in [
        ("market_id", "india-en"),
        ("language_code", "en"),
        ("canonical_page_url", "https://guavatrees.com/guides/tree-care"),
    ]:
        payload = response.model_dump(mode="json")
        payload["evidence_records"][0]["field_provenance"][0][scope_field] = scope_value
        with pytest.raises(ValueError, match="trusted source"):
            validate_keyword_research_v2_response(
                payload,
                request=request,
                m5=audit,
            )

    altered_registry = request.model_copy(
        update={
            "trusted_source_references": [
                source_ref.model_copy(update={"market_id": "india-en"})
            ]
        }
    )
    with pytest.raises(ValueError):
        validate_keyword_research_v2_response(
            response.model_dump_json(),
            request=altered_registry,
            m5=audit,
        )

    unrelated_audit_registry = request.model_copy(
        update={
            "trusted_source_references": [
                source_ref.model_copy(
                    update={"parent_audit_id": "KEYWORD-AUDIT-0000000000000000"}
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="audit identity"):
        validate_keyword_research_v2_response(
            response.model_dump_json(),
            request=unrelated_audit_registry,
            m5=audit,
        )

    competitor_request, competitor_response = _m7_pair()
    competitor_reference = RegisteredEvidenceReference(
        module="M7",
        evidence_id="arbora-page",
        ownership="competitor",
        canonical_competitor_url=COMPETITOR_URL,
    )
    competitor_v2_request = _v2_request(
        audit_references=[ExistingAuditReference(module="M7")],
        trusted=[competitor_reference],
    )
    competitor_v2_response = adapt_keyword_research_v2(
        competitor_v2_request,
        m7=competitor_response,
        m7_request=competitor_request,
    )
    competitor_payload = competitor_v2_response.model_dump(mode="json")
    competitor_payload["evidence_records"][0]["field_provenance"][0][
        "source_reference"
    ] = source_ref.evidence_id
    competitor_payload["evidence_records"][0]["field_provenance"][0][
        "source_module"
    ] = "M5"
    with pytest.raises(ValueError, match="trusted source registry|ownership"):
        validate_keyword_research_v2_response(
            competitor_payload,
            request=competitor_v2_request,
            m7=competitor_response,
            m7_request=competitor_request,
        )


def test_trusted_validation_rejects_registered_cross_ownership_references() -> None:
    m5_audit = _m5()
    m5_audit_ref, m5_source_ref = _m5_reference(m5_audit)
    competitor_request, competitor_response = _m7_pair()
    competitor_reference = RegisteredEvidenceReference(
        module="M7",
        evidence_id="arbora-page",
        ownership="competitor",
        canonical_competitor_url=COMPETITOR_URL,
    )
    request = _v2_request(
        audit_references=[
            m5_audit_ref,
            ExistingAuditReference(module="M7", evidence_ids=["arbora-page"]),
        ],
        trusted=[m5_source_ref, competitor_reference],
    )
    response = adapt_keyword_research_v2(
        request,
        m5=m5_audit,
        m7=competitor_response,
        m7_request=competitor_request,
    )

    first_party_payload = response.model_dump(mode="json")
    first_party_index = next(
        index
        for index, record in enumerate(response.evidence_records)
        if record.ownership == "first_party"
    )
    first_party_payload["evidence_records"][first_party_index]["field_provenance"][0][
        "source_reference"
    ] = competitor_reference.evidence_id
    first_party_payload["evidence_records"][first_party_index]["field_provenance"][0][
        "source_module"
    ] = "M7"

    competitor_payload = response.model_dump(mode="json")
    competitor_index = next(
        index
        for index, record in enumerate(response.evidence_records)
        if record.ownership == "competitor"
    )
    competitor_payload["evidence_records"][competitor_index]["field_provenance"][0][
        "source_reference"
    ] = m5_source_ref.evidence_id
    competitor_payload["evidence_records"][competitor_index]["field_provenance"][0][
        "source_module"
    ] = "M5"

    for payload in [first_party_payload, competitor_payload]:
        with pytest.raises(ValueError, match="ownership"):
            validate_keyword_research_v2_response(
                payload,
                request=request,
                m5=m5_audit,
                m7=competitor_response,
                m7_request=competitor_request,
            )


def test_trusted_response_validation_accepts_emitted_and_insufficient_responses() -> (
    None
):
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])
    result = adapt_keyword_research_v2(request, m5=audit)

    validated = validate_keyword_research_v2_response(
        result.model_dump_json(),
        request=request,
        m5=audit,
    )
    assert validated.model_dump(mode="json") == result.model_dump(mode="json")

    insufficient_request = _v2_request()
    insufficient = adapt_keyword_research_v2(insufficient_request)
    validated_insufficient = validate_keyword_research_v2_response(
        insufficient.model_dump_json(),
        request=insufficient_request,
    )
    assert validated_insufficient.evidence_completeness == "insufficient"


def test_trusted_response_validation_rejects_tampered_record_and_candidate_graph() -> (
    None
):
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    request = _v2_request(audit_references=[audit_ref], trusted=[source_ref])
    result = adapt_keyword_research_v2(request, m5=audit)
    payload = result.model_dump(mode="json")

    tampered_record = {
        **payload,
        "evidence_records": [
            {
                **payload["evidence_records"][0],
                "observation": "tampered source observation",
            }
        ],
    }
    with pytest.raises(ValueError, match="trusted source inputs"):
        validate_keyword_research_v2_response(
            tampered_record,
            request=request,
            m5=audit,
        )

    tampered_candidate = {
        **payload,
        "keyword_topic_candidates": [
            {
                **payload["keyword_topic_candidates"][0],
                "evidence_ids": ["M2:forged-outside-registry"],
            }
        ],
    }
    with pytest.raises(ValidationError):
        validate_keyword_research_v2_response(
            tampered_candidate,
            request=request,
            m5=audit,
        )

    altered_registry = request.model_copy(
        update={
            "trusted_source_references": [
                source_ref.model_copy(update={"canonical_page_url": None})
            ]
        }
    )
    with pytest.raises(ValueError):
        validate_keyword_research_v2_response(
            payload,
            request=altered_registry,
            m5=audit,
        )


def test_record_and_term_size_limits_are_enforced() -> None:
    audit = _m5()
    audit_ref, source_ref = _m5_reference(audit)
    result = adapt_keyword_research_v2(
        _v2_request(audit_references=[audit_ref], trusted=[source_ref]),
        m5=audit,
    )
    response = result.model_dump(mode="python")
    first_record = response["evidence_records"][0]
    response["evidence_records"] = [first_record] * 5_001
    with pytest.raises(ValidationError):
        type(result).model_validate(response)

    candidate = next(
        item for item in result.keyword_topic_candidates if item.term == "tree pruning"
    )
    candidate_data = candidate.model_dump(mode="python")
    candidate_data["term"] = "x" * 201
    with pytest.raises(ValidationError):
        type(candidate).model_validate(candidate_data)
