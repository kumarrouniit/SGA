import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.advanced_content.schemas import (
    AdvancedContentAuditResponse,
    PageContentProfile,
)
from sga.crawler.schemas import CrawlResponse, HeadingEvidence, PageEvidence
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.schemas import (
    KeywordAuditRequest,
    KeywordAuditResponse,
    KeywordEvidence,
    TopicGap,
)
from sga.keyword_research_v2.intelligence import (
    _assess_intent,
    _classify_pair,
    _clusters_with_metrics,
    _normalize_term,
    _page_mappings,
    _page_mappings_with_metrics,
    _relationships,
    analyze_keyword_research_v21,
    analyze_keyword_research_v22,
    labeled_evaluation_metrics,
    validate_keyword_research_v21_response,
    validate_keyword_research_v22_response,
)
from sga.keyword_research_v2.intelligence_schemas import KeywordResearchV22Response
from sga.keyword_research_v2.schemas import (
    UNAVAILABLE_METRICS,
    ExistingAuditReference,
    FieldProvenance,
    IntentNormalization,
    KeywordEvidenceRecord,
    KeywordResearchV2Request,
    KeywordResearchV2Response,
    KeywordTopicCandidateV2,
    M5PageMappingV2,
    RegisteredEvidenceReference,
)
from sga.keyword_research_v2.topic_intelligence import (
    KeywordResearchResourceLimitError,
    _classify_page_overlap,
    _combined_scope_compatibility,
    _count_evidence_reference_strings,
    _enforce_serialized_response_size,
    _fixture_assignment,
    _indexed_pair_comparison_count,
    _iter_indexed_pair_matches,
    analyze_keyword_research_v23,
    labeled_candidate_metrics_v23,
    validate_keyword_research_v23_response,
)
from sga.keyword_research_v2.topic_intelligence_schemas import (
    KeywordResearchV23Response,
)

NOW = datetime(2026, 10, 23, 12, 0, tzinfo=UTC)
FETCHED = NOW - timedelta(days=1)
PROPERTY_URL = "https://guavatrees.com/"
PAGES = [
    "https://guavatrees.com/services/tree-care",
    "https://guavatrees.com/guides/tree-health",
]
URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def _page(url: str, text: str) -> PageEvidence:
    return PageEvidence(
        final_url=URL_ADAPTER.validate_python(url),
        requested_url=URL_ADAPTER.validate_python(url),
        http_status=200,
        page_title="Tree Care and Arborist Services",
        meta_robots=[],
        headings=["Tree Care", "Arborist Services"],
        heading_elements=[
            HeadingEvidence(tag="h1", text="Tree Care"),
            HeadingEvidence(tag="h2", text="Arborist Services"),
        ],
        heading_structure_available=True,
        internal_links=[],
        outbound_links=[],
        images=[],
        link_evidence_available=True,
        link_evidence_complete=True,
        main_text=text,
        word_count=len(text.split()),
        main_content_available=True,
        main_content_source="main",
        fetched_at=FETCHED,
        content_fingerprint=hashlib.sha256(f"{url}|{text}".encode()).hexdigest(),
    )


def _base(
    terms: list[str],
    *,
    page_urls: list[str] | None = None,
    intents: dict[str, str] | None = None,
    alias_texts: dict[str, str] | None = None,
    markets=None,
    languages=None,
):
    page_urls = page_urls or [PAGES[0]]
    page_models = [
        _page(url, "Tree care, pruning, arborist and tree health.") for url in page_urls
    ]
    crawl = CrawlResponse(
        requested_url=PROPERTY_URL,
        pages=page_models,
        failures=[],
        site_discovery_urls=[item.final_url for item in page_models],
        request_count=len(page_models),
        elapsed_ms=1,
        completed_at=FETCHED,
    )
    audit_request = KeywordAuditRequest(
        audited_at=NOW,
        crawl_evidence=crawl,
        keyword_evidence=[
            KeywordEvidence(
                keyword=term,
                evidence_kind="search_query_evidence",
                source_name="offline fixture",
                observed_at=FETCHED,
                evidence_status="provider_reported",
                page_urls=[
                    URL_ADAPTER.validate_python(page_urls[index % len(page_urls)])
                ],
            )
            for index, term in enumerate(terms)
        ],
    )
    audit = KeywordIntelligenceEngine().analyze(crawl, audit_request)
    keyword_updates = []
    for candidate in audit.keywords:
        update = {}
        if intents and candidate.keyword in intents:
            update["intent"] = intents[candidate.keyword]
            update["intent_evidence_sufficiency"] = "medium"
        if alias_texts and candidate.keyword in alias_texts:
            update["provenance"] = [
                part.model_copy(
                    update={
                        "observed_text": alias_texts[candidate.keyword],
                        "evidence_status": "verified_crawl",
                    }
                )
                for part in candidate.provenance
            ]
        keyword_updates.append(
            candidate.model_copy(update=update) if update else candidate
        )
    audit = audit.model_copy(update={"keywords": keyword_updates})
    source_refs = [
        RegisteredEvidenceReference(
            module="M5",
            evidence_id=item.keyword_id,
            parent_audit_id=audit.audit_id,
            ownership="first_party",
            canonical_property_url=PROPERTY_URL,
            canonical_page_url=str(item.page_urls[0]),
        )
        for item in audit.keywords
        if item.page_urls
    ]
    request = KeywordResearchV2Request(
        audit_id="M10.2-test-audit",
        audited_at=NOW,
        canonical_property_url=PROPERTY_URL,
        authorized_target_pages=page_urls,
        market_scopes=markets or [],
        requested_language_scopes=languages or [],
        existing_audit_references=[
            ExistingAuditReference(
                module="M5",
                audit_id=audit.audit_id,
                evidence_ids=[item.keyword_id for item in audit.keywords],
            )
        ],
        trusted_source_references=source_refs,
    )
    return request, audit


def _intent_payload(label="informational"):
    return SimpleNamespace(
        original_label=label,
        normalized_label=label,
        evidence_sufficiency="medium",
    )


def test_intent_labels_are_preserved_and_conflicts_remain_uncertain() -> None:
    request, audit = _base(
        ["commercial investigation", "buy tree pruning"],
        intents={
            "commercial investigation": "commercial_investigation",
            "buy tree pruning": "transactional",
        },
    )
    result = analyze_keyword_research_v21(request, m5=audit)
    by_term = {
        candidate.term: next(
            item
            for item in result.intent_assessments
            if item.candidate_id == candidate.candidate_id
        )
        for candidate in result.source_response.keyword_topic_candidates
    }
    assert (
        by_term["commercial investigation"].normalized_label
        == "commercial_investigation"
    )
    assert by_term["buy tree pruning"].normalized_label == "transactional"
    assert by_term["commercial investigation"].model_advisory is None
    assert all("SERP" in item.limitations[0] for item in result.intent_assessments)

    candidate = SimpleNamespace(
        candidate_id="KEYWORD-0000000000000001",
        evidence_ids=["source-a", "source-b"],
        source_intent=_intent_payload(),
    )
    records = {
        "source-a": SimpleNamespace(
            ownership="first_party",
            source_intent=_intent_payload("informational"),
        ),
        "source-b": SimpleNamespace(
            ownership="first_party",
            source_intent=_intent_payload("transactional"),
        ),
    }
    conflict = _assess_intent(candidate, records)
    assert conflict.status == "conflicting_evidence"
    assert conflict.normalized_label == "unknown"
    assert conflict.confidence == "insufficient"
    assert set(conflict.evidence_references) == {"source-a", "source-b"}
    mixed = _assess_intent(
        SimpleNamespace(
            candidate_id="KEYWORD-0000000000000002",
            evidence_ids=[],
            source_intent=_intent_payload("mixed"),
        ),
        {},
    )
    assert mixed.status == "ambiguous"
    assert mixed.normalized_label == "mixed"
    assert mixed.confidence == "insufficient"


def test_intent_compatibility_does_not_collapse_commercial_investigation() -> None:
    relation, confidence, _, equivalent = _classify_pair(
        "compare arborist services",
        "hire arborist service",
        frozenset({"compare", "arborist"}),
        frozenset({"hire", "arborist"}),
        False,
        False,
        "different",
        "compatible",
    )
    assert relation == "unrelated"
    assert confidence == "medium"
    assert equivalent is False


def test_relationship_classes_separate_lexical_overlap_from_equivalence() -> None:
    cases = [
        (
            "same",
            "same",
            frozenset({"same"}),
            frozenset({"same"}),
            False,
            False,
            "compatible",
            "compatible",
            "exact_duplicate",
            True,
        ),
        (
            "tree care",
            "care tree",
            frozenset({"tree", "care"}),
            frozenset({"tree", "care"}),
            False,
            False,
            "compatible",
            "compatible",
            "lexical_variant",
            False,
        ),
        (
            "arborist care",
            "tree care",
            frozenset({"arborist", "care"}),
            frozenset({"tree", "care"}),
            False,
            True,
            "compatible",
            "compatible",
            "verified_alias",
            True,
        ),
        (
            "tree care",
            "tree care cost",
            frozenset({"tree", "care"}),
            frozenset({"tree", "care", "cost"}),
            False,
            False,
            "compatible",
            "compatible",
            "broader_concept",
            False,
        ),
        (
            "oak pruning",
            "oak health",
            frozenset({"oak", "pruning"}),
            frozenset({"oak", "health"}),
            True,
            False,
            "compatible",
            "compatible",
            "related_entity_or_topic",
            False,
        ),
        (
            "tree removal",
            "roof repair",
            frozenset({"tree", "removal"}),
            frozenset({"roof", "repair"}),
            False,
            False,
            "compatible",
            "compatible",
            "unrelated",
            False,
        ),
        (
            "tree service",
            "tree service",
            frozenset({"tree"}),
            frozenset({"tree"}),
            False,
            False,
            "different",
            "compatible",
            "exact_duplicate",
            False,
        ),
        (
            "tree care",
            "tree care",
            frozenset({"tree"}),
            frozenset({"tree"}),
            False,
            False,
            "unknown",
            "unknown",
            "exact_duplicate",
            False,
        ),
    ]
    for (
        left,
        right,
        left_tokens,
        right_tokens,
        shared_page,
        verified_alias,
        intent,
        scope,
        expected_relation,
        expected_equivalence,
    ) in cases:
        relation, _, _, equivalent = _classify_pair(
            left,
            right,
            left_tokens,
            right_tokens,
            shared_page,
            verified_alias,
            intent,
            scope,
        )
        assert relation == expected_relation
        assert equivalent is expected_equivalence


def test_unicode_duplicate_and_scope_conflicts_are_not_overstated() -> None:
    assert (
        _classify_pair(
            _normalize_term("ＣＡＦÉ"),
            "café",
            frozenset({"café"}),
            frozenset({"café"}),
            False,
            False,
            "compatible",
            "compatible",
        )[0]
        == "exact_duplicate"
    )
    assert (
        _classify_pair(
            "jaguar repair",
            "jaguar wildlife",
            frozenset({"jaguar", "repair"}),
            frozenset({"jaguar", "wildlife"}),
            False,
            False,
            "compatible",
            "compatible",
        )[0]
        == "potentially_related"
    )
    assert (
        _classify_pair(
            "tree care",
            "tree care",
            frozenset({"tree", "care"}),
            frozenset({"tree", "care"}),
            False,
            False,
            "compatible",
            "different",
        )[3]
        is False
    )


def test_cluster_size_and_admission_work_are_bounded(monkeypatch) -> None:
    candidates = [
        SimpleNamespace(
            candidate_id=f"KEYWORD-{index:016x}",
            term=f"alias term {index}",
            normalized_term=f"alias term {index}",
            market_id=None,
            language_code=None,
        )
        for index in range(51)
    ]
    relationships = [
        SimpleNamespace(
            source_candidate_id=candidates[left].candidate_id,
            target_candidate_id=candidates[right].candidate_id,
            relationship_id=f"REL-{left:08x}{right:08x}",
            relationship="verified_alias",
            equivalent_for_clustering=True,
            intent_compatible="compatible",
            scope_compatible="compatible",
        )
        for left in range(len(candidates))
        for right in range(left + 1, len(candidates))
    ]
    intents = [
        SimpleNamespace(
            candidate_id=candidate.candidate_id,
            normalized_label="informational",
            status="supplied_label",
        )
        for candidate in candidates
    ]
    result = _clusters_with_metrics(
        SimpleNamespace(keyword_topic_candidates=candidates),
        relationships,
        intents,
    )
    assert [len(item.candidate_ids) for item in result["clusters"]] == [50]
    assert result["cluster_size_limit_reached"] is True
    assert result["cluster_size_membership_checks_omitted"] == 1
    assert result["truncated"] is False

    monkeypatch.setattr(
        "sga.keyword_research_v2.intelligence.MAX_CLUSTER_MEMBER_CHECKS",
        2,
    )
    limited = _clusters_with_metrics(
        SimpleNamespace(keyword_topic_candidates=candidates),
        relationships,
        intents,
    )
    assert limited["truncated"] is True
    assert limited["candidates_omitted"] == 49
    assert all(len(item.candidate_ids) == 2 for item in limited["clusters"])


def test_verified_alias_requires_verified_first_party_evidence_and_complete_link() -> (
    None
):
    request, audit = _base(
        ["arborist care", "tree care", "tree canopy care"],
        intents={
            "arborist care": "informational",
            "tree care": "informational",
            "tree canopy care": "informational",
        },
        alias_texts={
            "arborist care": "Arborist care is also known as tree care.",
            "tree care": "Tree care is also known as tree canopy care.",
        },
    )
    first = analyze_keyword_research_v21(request, m5=audit)
    second = analyze_keyword_research_v21(request, m5=audit)
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    aliases = [
        item
        for item in first.semantic_relationships
        if item.relationship == "verified_alias"
    ]
    assert len(aliases) == 2
    assert all(item.equivalent_for_clustering for item in aliases)
    assert len(first.keyword_clusters) == 1
    cluster_ids = set(first.keyword_clusters[0].candidate_ids)
    assert len(cluster_ids) == 2
    assert len(cluster_ids) < len(first.source_response.keyword_topic_candidates)

    unverified_request, unverified_audit = _base(
        ["arborist care", "tree care"],
        intents={"arborist care": "informational", "tree care": "informational"},
    )
    unverified_audit = unverified_audit.model_copy(
        update={
            "keywords": [
                item.model_copy(
                    update={
                        "provenance": [
                            part.model_copy(
                                update={
                                    "observed_text": "Arborist care, also known as tree care.",
                                    "evidence_status": "unverified",
                                }
                            )
                            for part in item.provenance
                        ]
                    }
                )
                if item.keyword == "arborist care"
                else item
                for item in unverified_audit.keywords
            ]
        }
    )
    unverified = analyze_keyword_research_v21(unverified_request, m5=unverified_audit)
    assert all(
        item.relationship != "verified_alias"
        for item in unverified.semantic_relationships
    )
    assert unverified.keyword_clusters == []


def test_opposite_intents_shared_generic_terms_and_market_scope_never_merge() -> None:
    request, audit = _base(
        ["tree service", "service tree"],
        intents={"tree service": "informational", "service tree": "transactional"},
    )
    result = analyze_keyword_research_v21(request, m5=audit)
    assert result.keyword_clusters == []
    assert all(
        not item.equivalent_for_clustering for item in result.semantic_relationships
    )

    market_request, market_audit = _base(
        ["tree care", "tree care"],
        markets=[
            {"market_id": "india-en", "country_code": "IN", "language_code": "en"},
            {"market_id": "uae-en", "country_code": "AE", "language_code": "en"},
        ],
        languages=["en"],
    )
    scoped = analyze_keyword_research_v21(market_request, m5=market_audit)
    assert scoped.keyword_clusters == []
    assert any("market provenance" in item for item in scoped.warnings)
    assert all(
        mapping.market_language_compatibility == "unknown"
        for mapping in scoped.page_mappings
    )

    language_request, language_audit = _base(
        ["tree care", "tree care"],
        languages=["en", "fr"],
    )
    language_scoped = analyze_keyword_research_v21(
        language_request,
        m5=language_audit,
    )
    assert language_scoped.keyword_clusters == []
    assert any("language provenance" in item for item in language_scoped.warnings)

    duplicate_request, duplicate_audit = _base(["tree pruning", "tree pruning"])
    duplicate_result = analyze_keyword_research_v21(
        duplicate_request,
        m5=duplicate_audit,
    )
    candidate_ids = [
        item.candidate_id
        for item in duplicate_result.source_response.keyword_topic_candidates
    ]
    assert len(candidate_ids) == len(set(candidate_ids))
    assert all(
        item.source_candidate_id != item.target_candidate_id
        for item in duplicate_result.semantic_relationships
    )


def test_mapping_preserves_m5_roles_and_uses_only_page_scoped_evidence(
    tmp_path,
) -> None:
    request, audit = _base(
        ["tree pruning"],
        intents={"tree pruning": "informational"},
    )
    result = analyze_keyword_research_v21(request, m5=audit)
    candidate = result.source_response.keyword_topic_candidates[0]
    mappings = [
        item
        for item in result.page_mappings
        if item.candidate_id == candidate.candidate_id
    ]
    assert mappings
    for mapping in mappings:
        prior = next(
            (
                item
                for item in candidate.m5_page_mappings
                if item.page_url == mapping.canonical_target_page
            ),
            None,
        )
        if prior:
            assert mapping.existing_m5_relevance_score == prior.relevance_score
            assert mapping.existing_m5_mapping_status == prior.mapping_status
        assert mapping.canonical_target_page in request.authorized_target_pages
        assert mapping.role in {"primary", "supporting", "unassigned"}
        assert "ranking" in " ".join(mapping.limitations)
    assert list(tmp_path.iterdir()) == []


def test_page_mapping_evidence_does_not_bleed_across_target_pages() -> None:
    candidate = SimpleNamespace(
        candidate_id="KEYWORD-0000000000000001",
        term="tree pruning",
        evidence_ids=["first-page"],
        associated_page_urls=[PAGES[0]],
        m5_page_mappings=[
            SimpleNamespace(
                page_url=PAGES[1],
                candidate_role="primary",
                mapping_status="candidate",
                relevance_score=0.8,
                intent_compatibility="compatible",
                evidence_sufficiency="medium",
            )
        ],
        market_id=None,
        language_code=None,
    )
    source_response = SimpleNamespace(
        keyword_topic_candidates=[candidate],
        evidence_records=[],
        market_scopes=[],
        requested_language_scopes=[],
    )
    records = {
        "first-page": SimpleNamespace(
            evidence_id="first-page",
            ownership="first_party",
            canonical_page_url=PAGES[0],
            source_type="m5_keyword_candidate",
            field_provenance=[],
        ),
        "second-page": SimpleNamespace(
            evidence_id="second-page",
            ownership="first_party",
            canonical_page_url=PAGES[1],
            source_type="m6_content_finding",
            field_provenance=[],
        ),
    }
    records.update(
        {
            f"second-page-{index:03d}": SimpleNamespace(
                evidence_id=f"second-page-{index:03d}",
                ownership="first_party",
                canonical_page_url=PAGES[1],
                source_type="m6_content_finding",
                field_provenance=[],
            )
            for index in range(101)
        }
    )
    source_response.evidence_records = list(records.values())
    mappings = _page_mappings(source_response, records)
    by_page = {item.canonical_target_page: item for item in mappings}
    assert by_page[PAGES[0]].content_evidence == ["first-page"]
    assert len(by_page[PAGES[1]].content_evidence) == 100
    assert len(by_page[PAGES[1]].page_purpose_evidence) == 100
    assert any("limited to 100" in item for item in by_page[PAGES[1]].limitations)
    assert by_page[PAGES[1]].role == "primary"
    assert by_page[PAGES[1]].existing_m5_relevance_score == 0.8
    candidate.market_id = "india-en"
    partial_scope_mappings = _page_mappings(source_response, records)
    assert all(
        item.market_language_compatibility == "unknown"
        for item in partial_scope_mappings
    )


def test_relationship_evidence_references_are_bounded_and_reported() -> None:
    page = PAGES[0]
    candidates = {
        candidate_id: SimpleNamespace(
            candidate_id=candidate_id,
            term=term,
            normalized_term=term,
            associated_page_urls=[page],
            source_intent=_intent_payload("informational"),
            evidence_ids=[f"{source_id}-{index:03d}" for index in range(60)],
            market_id=None,
            language_code=None,
        )
        for candidate_id, term, source_id in (
            ("KEYWORD-0000000000000001", "oak pruning", "candidate-a"),
            ("KEYWORD-0000000000000002", "oak health", "candidate-b"),
        )
    }
    records = {
        f"page-{index:03d}": SimpleNamespace(
            evidence_id=f"page-{index:03d}",
            ownership="first_party",
            canonical_page_url=page,
            source_type="m6_content_finding",
            verification_status="unverified",
            observation="page content",
            field_provenance=[],
        )
        for index in range(101)
    }
    source_response = SimpleNamespace(
        market_scopes=[],
        requested_language_scopes=[],
    )
    relationships, _, _, _, _ = _relationships(source_response, candidates, records)
    assert len(relationships[0].evidence_references) == 100
    assert any("limited to 100" in item for item in relationships[0].limitations)


def test_trusted_serialized_validation_rejects_tampered_relationships_mappings_and_records() -> (
    None
):
    request, audit = _base(
        ["tree care", "oak disease"],
        intents={"tree care": "informational", "oak disease": "informational"},
    )
    response = analyze_keyword_research_v21(request, m5=audit)
    assert response.semantic_relationships
    payload = response.model_dump(mode="json")
    payload["page_mappings"][0]["content_evidence"] = ["forged-source-id"]
    with pytest.raises(ValidationError, match="evidence"):
        validate_keyword_research_v21_response(payload, request=request, m5=audit)

    forged_relation = response.model_dump(mode="json")
    forged_relation["semantic_relationships"][0]["evidence_references"] = [
        "forged-source-id"
    ]
    with pytest.raises(ValidationError, match="source response evidence"):
        validate_keyword_research_v21_response(
            forged_relation,
            request=request,
            m5=audit,
        )

    tampered_source = response.model_dump(mode="json")
    tampered_source["source_response"]["evidence_records"][0]["observation"] = (
        "forged finding"
    )
    with pytest.raises(ValueError, match="trusted source inputs"):
        validate_keyword_research_v21_response(
            tampered_source,
            request=request,
            m5=audit,
        )


def test_fixed_labeled_evaluation_reports_actual_binary_metrics() -> None:
    result = labeled_evaluation_metrics()
    assert result["fixture_count"] == 12
    assert result["true_positive"] == 3
    assert result["false_positive"] == 0
    assert result["false_negative"] == 0
    assert result["precision"] == 1.0
    assert result["recall"] == 1.0
    assert result["accuracy"] == 1.0
    assert result["precision"] == result["true_positive"] / (
        result["true_positive"] + result["false_positive"]
    )
    assert result["recall"] == result["true_positive"] / (
        result["true_positive"] + result["false_negative"]
    )
    assert any(
        item["predicted_relationship"] == "lexical_variant"
        and item["expected_clusterable"] is False
        for item in result["dataset"]
    )


def test_pair_comparisons_are_bounded_for_500_candidates() -> None:
    candidates = {
        f"KEYWORD-{index:016x}": SimpleNamespace(
            candidate_id=f"KEYWORD-{index:016x}",
            term=f"tree pruning topic {index}",
            normalized_term=f"tree pruning topic {index}",
            associated_page_urls=[],
            source_intent=_intent_payload("unknown"),
            evidence_ids=[],
            market_id=None,
            language_code=None,
        )
        for index in range(500)
    }
    response = SimpleNamespace(market_scopes=[], requested_language_scopes=[])
    relationships, comparisons, truncated, _alias_truncated, metrics = _relationships(
        response,
        candidates,
        {},
    )
    assert comparisons == 20_000
    assert len(relationships) == 20_000
    assert truncated is True
    assert metrics["relationship_comparisons_possible"] == 124_750


def test_relationship_comparison_limit_boundary_and_candidate_cap() -> None:
    candidates = {
        f"KEYWORD-{index:016x}": SimpleNamespace(
            candidate_id=f"KEYWORD-{index:016x}",
            term=f"tree care topic {index}",
            normalized_term=f"tree care topic {index}",
            associated_page_urls=[],
            source_intent=_intent_payload("unknown"),
            evidence_ids=[],
            market_id=None,
            language_code=None,
        )
        for index in range(201)
    }
    response = SimpleNamespace(market_scopes=[], requested_language_scopes=[])
    _, completed, truncated, _, metrics = _relationships(response, candidates, {})
    assert metrics["relationship_comparisons_possible"] == 20_100
    assert completed == 20_000
    assert metrics["relationship_comparisons_possible"] - completed == 100
    assert truncated is True

    request, audit = _base(["tree care"])
    source_response = analyze_keyword_research_v21(request, m5=audit).source_response
    payload = source_response.model_dump(mode="python")
    payload["keyword_topic_candidates"] = payload["keyword_topic_candidates"] * 501
    with pytest.raises(ValidationError, match="at most 500"):
        KeywordResearchV2Response.model_validate(payload)


def test_alias_index_preserves_verified_alias_semantics_for_small_reference_case() -> (
    None
):
    request, audit = _base(
        ["tree care", "arborist care", "oak pruning", "tree care"],
        intents={
            "tree care": "informational",
            "arborist care": "informational",
            "oak pruning": "informational",
        },
        alias_texts={
            "tree care": "Tree care is also known as arborist care.",
        },
    )
    result = analyze_keyword_research_v21(request, m5=audit)
    candidates = {
        item.normalized_term: item.candidate_id
        for item in result.source_response.keyword_topic_candidates
    }
    aliases = [
        item
        for item in result.semantic_relationships
        if item.relationship == "verified_alias"
    ]
    assert len(aliases) == 1
    assert {
        aliases[0].source_candidate_id,
        aliases[0].target_candidate_id,
    } == {
        candidates["tree care"],
        candidates["arborist care"],
    }
    assert aliases[0].equivalent_for_clustering is True
    assert aliases[0].evidence_references


def _valid_stress_inputs(candidate_count: int, alias_record_count: int):
    audit_id = "KEYWORD-AUDIT-0123456789abcdef"
    intent = IntentNormalization(
        original_label="informational",
        normalized_label="informational",
        normalization_note="Fixed synthetic stress-test intent.",
        evidence_sufficiency="medium",
    )
    candidates = {}
    records = {}
    for index in range(candidate_count):
        evidence_id = f"EVID-{index:04d}"
        pair_index = index // 2
        term = (
            f"tree care query {pair_index}"
            if index % 2 == 0
            else f"arborist care query {pair_index}"
        )
        candidates[f"KEYWORD-{index:016x}"] = KeywordTopicCandidateV2(
            candidate_id=f"KEYWORD-{index:016x}",
            term=term,
            normalized_term=term,
            source_module="M5",
            source_audit_id=audit_id,
            evidence_ids=[evidence_id],
            associated_page_urls=[],
            m5_page_mappings=[],
            source_intent=intent,
            status="supported_candidate",
            limitations=["Synthetic offline resource fixture."],
        )
        records[evidence_id] = KeywordEvidenceRecord(
            evidence_id=evidence_id,
            source_type="m5_keyword_candidate",
            source_identity=f"M5:{audit_id}",
            parent_audit_id=audit_id,
            ownership="first_party",
            canonical_property_url=PROPERTY_URL,
            verification_status="unverified",
            evidence_kind="observation",
            observation=f"Observed query candidate {index}.",
            unsupported_fields=list(UNAVAILABLE_METRICS),
            limitations=["Synthetic offline alias evidence."],
        )
    for index in range(candidate_count, candidate_count + alias_record_count):
        evidence_id = f"ALIAS-{index:04d}"
        pair_index = index % max(1, candidate_count // 2)
        records[evidence_id] = KeywordEvidenceRecord(
            evidence_id=evidence_id,
            source_type="m5_keyword_candidate",
            source_identity=f"M5:{audit_id}",
            parent_audit_id=audit_id,
            ownership="first_party",
            canonical_property_url=PROPERTY_URL,
            verification_status="verified_crawl",
            evidence_kind="observation",
            observation=(
                f"tree care query {pair_index} is also known as "
                f"arborist care query {pair_index}"
            ),
            unsupported_fields=list(UNAVAILABLE_METRICS),
            limitations=["Synthetic offline alias evidence."],
        )
    return (
        SimpleNamespace(market_scopes=[], requested_language_scopes=[]),
        candidates,
        records,
    )


def test_500_candidate_500_alias_relationship_work_is_bounded() -> None:
    source_response, candidates, records = _valid_stress_inputs(500, 500)
    previous_handler = signal.getsignal(signal.SIGALRM)

    def timeout(_signum, _frame):
        raise TimeoutError("alias relationship stress case exceeded 15 seconds")

    signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, 15)
    started = time.perf_counter()
    try:
        relationships, comparisons, truncated, alias_truncated, metrics = (
            _relationships(source_response, candidates, records)
        )
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
    elapsed = time.perf_counter() - started

    assert elapsed < 15
    assert comparisons == 20_000
    assert truncated is True
    assert alias_truncated is False
    assert metrics["alias_evidence_records_accepted"] == 500
    assert metrics["alias_source_records_inspected"] == 500
    assert metrics["alias_source_records_uninspected"] == 0
    assert metrics["alias_lookup_operations"] <= 80_000
    assert metrics["alias_reference_candidates_inspected"] <= 8_000_000
    assert len(relationships) == 20_000
    assert sum(item.relationship == "verified_alias" for item in relationships) >= 20


@pytest.mark.parametrize("candidate_count", [0, 1, 50, 200])
def test_candidate_workload_counts_are_exact_below_cap(candidate_count: int) -> None:
    response, candidates, records = _valid_stress_inputs(candidate_count, 0)
    relationships, completed, truncated, _, metrics = _relationships(
        response,
        candidates,
        records,
    )
    possible = candidate_count * (candidate_count - 1) // 2
    assert completed == possible
    assert metrics["relationship_comparisons_possible"] == possible
    assert len(relationships) == possible
    assert truncated is False


@pytest.mark.parametrize("alias_count", [0, 1, 100, 500])
def test_alias_evidence_workload_counts_are_exact(alias_count: int) -> None:
    response, candidates, records = _valid_stress_inputs(2, alias_count)
    relationships, completed, _, alias_truncated, metrics = _relationships(
        response,
        candidates,
        records,
    )
    assert completed == 1
    assert metrics["alias_evidence_records_accepted"] == alias_count
    assert metrics["alias_source_records_inspected"] == alias_count
    assert metrics["alias_source_records_uninspected"] == 0
    assert alias_truncated is False
    if alias_count:
        assert relationships[0].relationship == "verified_alias"


def test_alias_record_and_text_scan_truncation_are_explicit(monkeypatch) -> None:
    response, candidates, records = _valid_stress_inputs(2, 501)
    _, _, _, alias_truncated, metrics = _relationships(
        response,
        candidates,
        records,
    )
    assert alias_truncated is True
    assert metrics["alias_evidence_records_accepted"] == 500
    assert metrics["alias_evidence_records_omitted"] == 1
    assert metrics["alias_text_values_omitted"] == 0

    monkeypatch.setattr(
        "sga.keyword_research_v2.intelligence.MAX_ALIAS_TEXT_VALUES_INSPECTED",
        1,
    )
    _, _, _, alias_truncated, metrics = _relationships(
        response,
        candidates,
        records,
    )
    assert alias_truncated is True
    assert (
        metrics["alias_source_records_inspected"]
        + metrics["alias_source_records_uninspected"]
        == 501
    )
    assert metrics["alias_evidence_records_omitted"] is None
    assert metrics["alias_text_values_examined"] == 1
    assert metrics["alias_text_values_omitted"] is None


def test_maximum_provenance_scan_stops_at_text_work_limit() -> None:
    response, candidates, records = _valid_stress_inputs(2, 0)
    alias_text = "tree care query 0 is also known as arborist care query 0"
    for index in range(500):
        evidence_id = f"MAX-ALIAS-{index:04d}"
        records[evidence_id] = KeywordEvidenceRecord(
            evidence_id=evidence_id,
            source_type="m6_content_finding",
            source_identity=f"M6:synthetic-{index}",
            ownership="first_party",
            canonical_property_url=PROPERTY_URL,
            verification_status="independently_verified",
            evidence_kind="observation",
            observation=alias_text,
            field_provenance=[
                FieldProvenance(
                    field_name=f"body-{field_index}",
                    source_reference=f"https://guavatrees.com/evidence/{index}",
                    source_module="M6",
                    observed_value=alias_text,
                    verification_status="independently_verified",
                )
                for field_index in range(100)
            ],
            unsupported_fields=list(UNAVAILABLE_METRICS),
            limitations=["Maximum provenance-boundary fixture."],
        )
    _, _, _, alias_truncated, metrics = _relationships(response, candidates, records)
    assert alias_truncated is True
    assert metrics["alias_text_values_examined"] == 50_000
    assert metrics["alias_source_records_inspected"] == 496
    assert metrics["alias_source_records_uninspected"] == 4
    assert metrics["alias_evidence_records_accepted"] == 496
    assert metrics["alias_evidence_records_omitted"] is None
    assert metrics["alias_text_values_omitted"] is None


def test_mapping_work_is_bounded_at_supported_five_thousand_records() -> None:
    _, candidates, records = _valid_stress_inputs(500, 0)
    pages = [f"https://guavatrees.com/target/{index}" for index in range(10)]
    mapped_candidates = [
        candidate.model_copy(update={"associated_page_urls": pages})
        for candidate in candidates.values()
    ]
    result = _page_mappings_with_metrics(
        SimpleNamespace(
            keyword_topic_candidates=mapped_candidates,
            evidence_records=list(records.values()),
            market_scopes=[],
            requested_language_scopes=[],
        ),
        records,
    )
    assert result["possible"] == 5_000
    assert result["completed"] == 5_000
    assert result["truncated"] is False
    assert len(result["mappings"]) == 5_000


def test_mapping_work_above_cap_reports_omitted_opportunities() -> None:
    _, candidates, records = _valid_stress_inputs(500, 0)
    associated_pages = [f"https://guavatrees.com/target/{index}" for index in range(10)]
    mapped_pages = [f"https://guavatrees.com/target/{index}" for index in range(10, 20)]
    mapped_candidates = []
    for candidate in candidates.values():
        mapped_candidates.append(
            candidate.model_copy(
                update={
                    "associated_page_urls": associated_pages,
                    "m5_page_mappings": [
                        M5PageMappingV2(
                            page_url=page,
                            mapping_status="candidate",
                            relevance_score=0.5,
                            relevance_evidence=[],
                            intent_compatibility="compatible",
                            evidence_sufficiency="medium",
                            candidate_role="primary",
                            limitation="Synthetic deterministic cap fixture.",
                        )
                        for page in mapped_pages
                    ],
                }
            )
        )
    result = _page_mappings_with_metrics(
        SimpleNamespace(
            keyword_topic_candidates=mapped_candidates,
            evidence_records=list(records.values()),
            market_scopes=[],
            requested_language_scopes=[],
        ),
        records,
    )
    assert result["possible"] == 10_000
    assert result["completed"] == 5_000
    assert result["truncated"] is True
    assert len(result["mappings"]) == 5_000


def test_v22_reports_deterministic_resource_completeness() -> None:
    request, audit = _base(
        ["tree care", "arborist care"],
        intents={
            "tree care": "informational",
            "arborist care": "informational",
        },
        alias_texts={
            "tree care": "Tree care is also known as arborist care.",
        },
    )
    v21 = analyze_keyword_research_v21(request, m5=audit)
    v22 = analyze_keyword_research_v22(request, m5=audit)
    resource = v22.resource_assessment
    assert v21.contract_version == "2.1"
    assert v22.contract_version == "2.2"
    candidate_count = len(v22.source_response.keyword_topic_candidates)
    possible = candidate_count * (candidate_count - 1) // 2
    assert resource.relationship_comparisons_possible == possible
    assert resource.relationship_comparisons_completed == possible
    assert resource.relationship_comparisons_unevaluated == 0
    assert resource.alias_evidence_records_accepted == 1
    assert resource.alias_analysis_truncated is False
    assert resource.mapping_opportunities_possible == len(v22.page_mappings)
    assert resource.mapping_opportunities_omitted == 0
    assert resource.alias_lookup_operations <= 80_000
    assert resource.alias_reference_candidates_inspected <= 8_000_000
    assert resource.assessment_completeness == "evidence_limited"
    assert (
        validate_keyword_research_v22_response(
            v22.model_dump(mode="json"),
            request=request,
            m5=audit,
        )
        == v22
    )
    tampered = v22.model_dump(mode="json")
    tampered["resource_assessment"]["relationship_comparisons_unevaluated"] += 1
    with pytest.raises(ValidationError, match="resource relationship counts"):
        KeywordResearchV22Response.model_validate(tampered)


def _two_page_m5(
    *,
    second_page_role: str = "primary",
    include_topic_gap: bool = False,
):
    request, audit = _base(
        ["tree pruning"],
        page_urls=[PAGES[0]],
        intents={"tree pruning": "informational"},
    )
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(update={"authorized_target_pages": list(PAGES)}).model_dump(
            mode="python"
        )
    )
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    original_mapping = next(
        mapping
        for mapping in audit.page_mappings
        if mapping.keyword_id == candidate.keyword_id
    ).model_copy(update={"candidate_role": "primary"})
    second_page = next(page for page in PAGES if page != original_mapping.page_url)
    second_mapping = original_mapping.model_copy(
        update={
            "page_url": second_page,
            "candidate_role": (
                "primary" if second_page_role == "primary" else "secondary"
            ),
        }
    )
    updates = {
        "keywords": [
            item.model_copy(update={"page_urls": sorted(PAGES)})
            if item.keyword_id == candidate.keyword_id
            else item
            for item in audit.keywords
        ],
        "page_mappings": [
            mapping
            for mapping in audit.page_mappings
            if mapping.keyword_id != candidate.keyword_id
        ]
        + [original_mapping, second_mapping],
    }
    if include_topic_gap:
        updates["topic_gaps"] = [
            TopicGap(
                topic=candidate.normalized_keyword,
                status="observed_insufficient_topic_coverage",
                page_urls=[PAGES[0]],
                intended_intent=None,
                business_relevance="medium",
                observed_coverage=[],
                justification="Offline fixture for a page-scoped candidate gap.",
                suggested_action="Have an editor verify the supplied page evidence.",
                evidence_sufficiency="medium",
                acceptance_test="A reviewer confirms the source and page scope.",
            )
        ]
    verified_audit = KeywordAuditResponse.model_validate(
        audit.model_copy(update=updates).model_dump(mode="python")
    )
    return request, verified_audit


def _many_term_two_page_m5(term_count: int):
    terms = [f"shared service topic {index:03d}" for index in range(term_count - 1)]
    terms.append("zzzz shared service topic")
    request, audit = _base(
        terms,
        page_urls=[PAGES[0]],
        intents={term: "informational" for term in terms},
    )
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(update={"authorized_target_pages": list(PAGES)}).model_dump(
            mode="python"
        )
    )
    selected_keywords = [item for item in audit.keywords if item.keyword in set(terms)]
    assert len(selected_keywords) == term_count
    mappings_by_keyword = {
        item.keyword_id: item
        for item in audit.page_mappings
        if item.keyword_id in {candidate.keyword_id for candidate in selected_keywords}
    }
    expanded_mappings = []
    for candidate in selected_keywords:
        mapping = mappings_by_keyword[candidate.keyword_id].model_copy(
            update={"candidate_role": "primary"}
        )
        expanded_mappings.append(mapping)
        expanded_mappings.append(
            mapping.model_copy(
                update={
                    "page_url": PAGES[1],
                    "candidate_role": (
                        "secondary"
                        if candidate.normalized_keyword == "zzzz shared service topic"
                        else "primary"
                    ),
                }
            )
        )
    keywords = [
        candidate.model_copy(update={"page_urls": sorted(PAGES)})
        for candidate in selected_keywords
    ]
    verified_audit = KeywordAuditResponse.model_validate(
        audit.model_copy(
            update={"keywords": keywords, "page_mappings": expanded_mappings}
        ).model_dump(mode="python")
    )
    selected_ids = {candidate.keyword_id for candidate in selected_keywords}
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(
            update={
                "existing_audit_references": [
                    item.model_copy(update={"evidence_ids": sorted(selected_ids)})
                    for item in request.existing_audit_references
                ],
                "trusted_source_references": [
                    item
                    for item in request.trusted_source_references
                    if item.evidence_id in selected_ids
                ],
            }
        ).model_dump(mode="python")
    )
    return request, verified_audit


def test_v23_identical_primary_mappings_are_candidates_not_confirmed_conflicts() -> (
    None
):
    request, audit = _two_page_m5()
    original_request = request.model_dump(mode="python")
    original_audit = audit.model_dump(mode="python")

    result = analyze_keyword_research_v23(request, m5=audit)
    finding = result.page_overlap_findings[0]

    assert finding.classification == "potential_cannibalization_candidate"
    assert finding.page_urls == sorted(PAGES)
    assert finding.scope_compatibility == "unsegmented"
    assert finding.market_id is None
    assert finding.language_code is None
    assert finding.performance_conflict_status == "unavailable"
    assert result.recommendations[0].kind == "obtain_search_performance_evidence"
    assert result.recommendations[0].human_review_required is True
    assert result.resource_assessment.page_pairs_possible == 1
    assert result.resource_assessment.page_pairs_completed == 1
    assert request.model_dump(mode="python") == original_request
    assert audit.model_dump(mode="python") == original_audit
    assert analyze_keyword_research_v23(request, m5=audit) == result
    assert (
        validate_keyword_research_v23_response(
            result.model_dump(mode="json"),
            request=request,
            m5=audit,
        )
        == result
    )


def test_v23_primary_supporting_roles_are_not_cannibalization_candidates() -> None:
    request, audit = _two_page_m5(second_page_role="supporting")
    result = analyze_keyword_research_v23(request, m5=audit)

    assert result.page_overlap_findings[0].classification == (
        "legitimate_supporting_relationship"
    )
    assert result.recommendations[0].kind == "keep_pages_separate"


def test_v23_supporting_relationship_is_valid_when_primary_is_second_page() -> None:
    request, audit = _two_page_m5()
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    reversed_roles = [
        mapping.model_copy(
            update={
                "candidate_role": (
                    "secondary" if mapping.page_url == PAGES[0] else "primary"
                )
            }
        )
        if mapping.keyword_id == candidate.keyword_id
        else mapping
        for mapping in audit.page_mappings
    ]
    audit = KeywordAuditResponse.model_validate(
        audit.model_copy(update={"page_mappings": reversed_roles}).model_dump(
            mode="python"
        )
    )

    result = analyze_keyword_research_v23(request, m5=audit)

    assert (
        result.page_overlap_findings[0].classification
        == "legitimate_supporting_relationship"
    )
    assert result.page_overlap_findings[0].supporting_relationship_observed is True


def test_v23_mixed_roles_keep_primary_overlap_visible_at_evidence_cap() -> None:
    request, audit = _many_term_two_page_m5(51)

    result = analyze_keyword_research_v23(request, m5=audit)

    finding = result.page_overlap_findings[0]
    assert finding.classification == "potential_cannibalization_candidate"
    assert finding.supporting_relationship_observed is True
    assert len(finding.keyword_evidence) == 100
    assert finding.keyword_evidence_items_omitted == 2
    assert any(
        item.normalized_term == "zzzz shared service topic"
        and item.page_role == "supporting"
        for item in finding.keyword_evidence
    )
    assert finding.performance_conflict_status == "unavailable"
    assert result.recommendations[0].kind == "obtain_search_performance_evidence"
    assert result.resource_assessment.keyword_evidence_items_observed == 102
    assert result.resource_assessment.keyword_evidence_items_emitted == 100
    assert result.resource_assessment.keyword_evidence_items_omitted == 2
    assert (
        validate_keyword_research_v23_response(
            result.model_dump(mode="json"),
            request=request,
            m5=audit,
        )
        == result
    )


def test_v23_aggregate_budgets_keep_findings_atomic_and_count_omissions(
    monkeypatch,
) -> None:
    from sga.keyword_research_v2 import topic_intelligence

    request, audit = _two_page_m5()
    complete = analyze_keyword_research_v23(request, m5=audit)
    complete_resource = complete.resource_assessment
    assert complete_resource.aggregate_evidence_items_emitted == (
        len(complete.foundation.source_response.evidence_records)
        + sum(len(item.keyword_evidence) for item in complete.page_overlap_findings)
    )
    assert complete_resource.aggregate_evidence_references_emitted == (
        _count_evidence_reference_strings(complete)
    )
    tampered_counters = complete.model_dump(mode="json")
    tampered_counters["resource_assessment"][
        "aggregate_evidence_references_emitted"
    ] += 1
    with pytest.raises(ValidationError, match="resource counts are inconsistent"):
        KeywordResearchV23Response.model_validate(tampered_counters)

    for budget, exact_value in (
        (
            "MAX_M103_AGGREGATE_EVIDENCE_ITEMS",
            complete_resource.aggregate_evidence_items_emitted,
        ),
        (
            "MAX_M103_AGGREGATE_EVIDENCE_REFERENCES",
            complete_resource.aggregate_evidence_references_emitted,
        ),
    ):
        monkeypatch.setattr(topic_intelligence, budget, exact_value - 1)
        limited = analyze_keyword_research_v23(request, m5=audit)
        assert limited.page_overlap_findings == []
        assert limited.recommendations == []
        assert limited.resource_assessment.findings_omitted == 1
        assert limited.resource_assessment.recommendations_omitted == 1
        assert limited.resource_assessment.finding_output_truncated is True
        assert (
            validate_keyword_research_v23_response(
                limited.model_dump_json(),
                request=request,
                m5=audit,
            )
            == limited
        )

        monkeypatch.setattr(topic_intelligence, budget, exact_value)
        at_limit = analyze_keyword_research_v23(request, m5=audit)
        assert len(at_limit.page_overlap_findings) == 1
        assert len(at_limit.recommendations) == 1
        assert (
            getattr(
                at_limit.resource_assessment,
                f"{budget.removeprefix('MAX_M103_').lower()}_emitted",
            )
            == exact_value
        )

        monkeypatch.setattr(topic_intelligence, budget, exact_value + 1)
        above_limit = analyze_keyword_research_v23(request, m5=audit)
        assert len(above_limit.page_overlap_findings) == 1
        assert len(above_limit.recommendations) == 1
        assert (
            getattr(
                above_limit.resource_assessment,
                f"{budget.removeprefix('MAX_M103_').lower()}_emitted",
            )
            == exact_value
        )


def test_v23_serialized_response_limit_accepts_boundary_and_rejects_overage(
    monkeypatch,
) -> None:
    from sga.keyword_research_v2 import topic_intelligence
    from sga.keyword_research_v2.topic_intelligence_schemas import (
        MAX_M103_RESPONSE_BYTES,
    )

    assert _enforce_serialized_response_size(b"x" * MAX_M103_RESPONSE_BYTES) == (
        MAX_M103_RESPONSE_BYTES
    )
    assert _enforce_serialized_response_size(b"x" * (MAX_M103_RESPONSE_BYTES - 1)) == (
        MAX_M103_RESPONSE_BYTES - 1
    )
    assert (
        _enforce_serialized_response_size("\u00e9" * (MAX_M103_RESPONSE_BYTES // 2))
        == MAX_M103_RESPONSE_BYTES
    )
    with pytest.raises(KeywordResearchResourceLimitError) as error:
        _enforce_serialized_response_size(b"x" * (MAX_M103_RESPONSE_BYTES + 1))
    assert error.value.details.resource == "serialized_response_bytes"
    assert error.value.details.limit == MAX_M103_RESPONSE_BYTES
    assert error.value.details.observed == MAX_M103_RESPONSE_BYTES + 1
    request, audit = _two_page_m5()
    with pytest.raises(KeywordResearchResourceLimitError) as validation_error:
        validate_keyword_research_v23_response(
            b"x" * (MAX_M103_RESPONSE_BYTES + 1),
            request=request,
            m5=audit,
        )
    assert validation_error.value.details.resource == "serialized_response_bytes"

    monkeypatch.setattr(topic_intelligence, "MAX_M103_RESPONSE_BYTES", 1)
    with pytest.raises(KeywordResearchResourceLimitError) as output_error:
        analyze_keyword_research_v23(request, m5=audit)
    assert output_error.value.details.resource == "serialized_response_bytes"
    assert output_error.value.details.observed > 1


def test_v23_existing_finding_and_recommendation_caps_are_unchanged() -> None:
    request, audit = _two_page_m5(include_topic_gap=True)
    response = analyze_keyword_research_v23(request, m5=audit)
    original = response.model_dump(mode="python")
    for field, limit in (
        ("page_overlap_findings", 45),
        ("topic_gap_findings", 500),
        ("recommendations", 500),
    ):
        template = original[field][0]
        for count in (limit - 1, limit, limit + 1):
            payload = dict(original)
            payload[field] = [template] * count
            with pytest.raises(ValidationError) as error:
                KeywordResearchV23Response.model_validate(payload)
            has_length_error = any(
                item["type"] == "too_long" and item["loc"] == (field,)
                for item in error.value.errors()
            )
            assert has_length_error is (count > limit)


def test_v23_concurrent_analysis_is_rejected_with_validated_error(
    monkeypatch,
) -> None:
    from sga.keyword_research_v2 import topic_intelligence

    request, audit = _two_page_m5()
    started = threading.Event()
    finish = threading.Event()
    results: list[KeywordResearchV23Response] = []
    original = topic_intelligence._analyze_keyword_research_v23

    def blocked_analysis(*args, **kwargs):
        started.set()
        if not finish.wait(timeout=10):
            raise AssertionError("test failed to release the in-flight analysis")
        return original(*args, **kwargs)

    monkeypatch.setattr(
        topic_intelligence,
        "_analyze_keyword_research_v23",
        blocked_analysis,
    )

    def run_first_analysis() -> None:
        results.append(analyze_keyword_research_v23(request, m5=audit))

    worker = threading.Thread(target=run_first_analysis)
    worker.start()
    try:
        assert started.wait(timeout=5)
        with pytest.raises(KeywordResearchResourceLimitError) as error:
            analyze_keyword_research_v23(request, m5=audit)
    finally:
        finish.set()
        worker.join(timeout=15)
    assert not worker.is_alive()
    assert len(results) == 1
    assert error.value.details.resource == "concurrent_jobs"
    assert error.value.details.limit == 1
    assert error.value.details.observed == 2


def test_v23_nested_repeated_evidence_references_are_counted() -> None:
    assert (
        _count_evidence_reference_strings(
            {
                "source_evidence_references": ["M5-EVIDENCE-a", "M5-EVIDENCE-a"],
                "nested": {
                    "content_evidence": ["M6-EVIDENCE-b"],
                    "unrelated_labels": ["café", "service"],
                },
            }
        )
        == 3
    )


@pytest.mark.parametrize(
    ("term_count", "emitted", "omitted"),
    [(49, 98, 0), (50, 100, 0)],
)
def test_v23_evidence_cap_is_exact_below_and_at_limit(
    term_count: int,
    emitted: int,
    omitted: int,
) -> None:
    request, audit = _many_term_two_page_m5(term_count)

    result = analyze_keyword_research_v23(request, m5=audit)

    finding = result.page_overlap_findings[0]
    assert len(finding.keyword_evidence) == emitted
    assert finding.keyword_evidence_items_observed == emitted + omitted
    assert finding.keyword_evidence_items_omitted == omitted
    assert finding.supporting_relationship_observed is True


def test_v23_topic_gaps_remain_page_scoped_candidates() -> None:
    request, audit = _two_page_m5(include_topic_gap=True)
    result = analyze_keyword_research_v23(request, m5=audit)

    assert len(result.page_overlap_findings) == 1
    assert result.page_overlap_findings[0].classification == (
        "potential_cannibalization_candidate"
    )
    finding = result.topic_gap_findings[0]
    assert finding.status == "candidate_gap"
    assert finding.affected_pages == [PAGES[0]]
    candidate = next(item for item in audit.keywords if item.keyword == "tree pruning")
    assert finding.first_party_evidence_references == [candidate.keyword_id]
    assert finding.business_offering_alignment == "unknown"
    assert finding.search_opportunity_status == "not_assessed"
    assert finding.confidence == "low"


def test_v23_maximum_m5_topic_gap_batch_stays_bounded_and_trusted() -> None:
    terms = [f"tree care topic {index:03d}" for index in range(500)]
    request, audit = _base(terms, page_urls=[PAGES[0]])
    gaps = [
        TopicGap(
            topic=term,
            status="observed_insufficient_topic_coverage",
            page_urls=[PAGES[0]],
            intended_intent=None,
            business_relevance="medium",
            observed_coverage=[],
            justification="Maximum-size offline page-scoped topic-gap fixture.",
            suggested_action="Ask an editor to verify the supplied page evidence.",
            evidence_sufficiency="medium",
            acceptance_test="A reviewer confirms the topic and source evidence.",
        )
        for term in terms
    ]
    audit = KeywordAuditResponse.model_validate(
        audit.model_copy(update={"topic_gaps": gaps}).model_dump(mode="python")
    )

    response = analyze_keyword_research_v23(request, m5=audit)
    serialized = response.model_dump_json().encode("utf-8")

    assert len(response.topic_gap_findings) == 500
    assert len(response.recommendations) == 500
    assert response.resource_assessment.findings_omitted == 0
    assert response.resource_assessment.recommendations_omitted == 0
    assert response.resource_assessment.aggregate_evidence_items_emitted <= 10_000
    assert response.resource_assessment.aggregate_evidence_references_emitted <= 110_000
    assert len(serialized) <= 32 * 1024 * 1024
    assert (
        validate_keyword_research_v23_response(
            serialized,
            request=request,
            m5=audit,
        )
        == response
    )


def test_v23_scope_and_intent_conflicts_abstain_from_conflict_candidate() -> None:
    request, _ = _base(["tree pruning"], page_urls=PAGES)
    first = _fixture_assignment("first", PAGES[0], "primary")
    second = _fixture_assignment("second", PAGES[1], "primary")
    first = first.model_copy(update={"market_id": "IN", "language_code": "en"})
    second = second.model_copy(update={"market_id": "AE", "language_code": "en"})

    assert _combined_scope_compatibility([first, second], request) == "different"
    assert _classify_page_overlap([first, second], "compatible", "different") == (
        "shared_keyword_overlap"
    )
    different_intent = [
        first,
        second.model_copy(update={"intent": "transactional"}),
    ]
    assert (
        _classify_page_overlap(
            different_intent,
            "different",
            "compatible",
        )
        == "shared_keyword_overlap"
    )


def test_v23_labeled_offline_fixture_reports_its_limited_metrics() -> None:
    metrics = labeled_candidate_metrics_v23()

    assert metrics["fixture_count"] == 9
    assert metrics["true_positive"] == 2
    assert metrics["false_positive"] == 0
    assert metrics["false_negative"] == 0
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0
    assert metrics["false_positive_examples"] == []


def test_v23_m6_profile_gap_is_limited_to_its_authorized_page() -> None:
    request, audit = _two_page_m5()
    m6 = AdvancedContentAuditResponse(
        audit_id="M6-AUDIT-1234567890abcdef",
        audited_at=NOW,
        requested_url=PROPERTY_URL,
        pages_analyzed=1,
        profiles=[
            PageContentProfile(
                url=PAGES[0],
                evidence_status="available",
                main_content_source="main",
                word_count=100,
                heading_count=2,
                h1_count=1,
                section_count=1,
                paragraph_count=4,
                sentence_count=4,
                average_sentence_words=12.0,
                repeated_passage_groups=0,
                topic_coverage_status="candidate_gaps",
                covered_required_topics=[],
                missing_required_topics=["tree risk assessment"],
                inferred_page_type="service",
                inferred_intent="informational",
                intent_confidence=0.6,
                provisional_decision="NEEDS_HUMAN_REVIEW",
                decision_rationale="Synthetic page-scoped coverage fixture.",
            )
        ],
        findings=[],
        unavailable_checks=[],
        interview_briefs=[],
        engagement_observations=[],
        snippet_assessments=[],
        trust_assessments=[],
        integrated_evidence=[],
        semantic_advisories=[],
        semantic_analysis_status="not_requested",
        summary="Synthetic M6 page profile.",
    )
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(
            update={
                "existing_audit_references": [
                    *request.existing_audit_references,
                    ExistingAuditReference(module="M6", audit_id=m6.audit_id),
                ]
            }
        ).model_dump(mode="python")
    )

    result = analyze_keyword_research_v23(request, m5=audit, m6=m6)

    gap = next(
        item
        for item in result.topic_gap_findings
        if item.topic == "tree risk assessment"
    )
    assert gap.status == "candidate_gap"
    assert gap.affected_pages == [PAGES[0]]
    assert gap.source_modules == ["M6"]
    assert gap.source_audit_ids == [m6.audit_id]
    assert gap.first_party_evidence_references


def test_v23_structural_and_trusted_validation_reject_tampered_claims() -> None:
    request, audit = _two_page_m5()
    result = analyze_keyword_research_v23(request, m5=audit)

    forged_ranking_claim = result.model_dump(mode="json")
    forged_ranking_claim["page_overlap_findings"][0]["performance_conflict_status"] = (
        "verified_conflict"
    )
    with pytest.raises(ValidationError, match="verified ranking conflicts"):
        KeywordResearchV23Response.model_validate(forged_ranking_claim)

    forged_classification = result.model_dump(mode="json")
    forged_classification["page_overlap_findings"][0]["classification"] = (
        "legitimate_supporting_relationship"
    )
    with pytest.raises(ValidationError, match="supporting relationship roles"):
        KeywordResearchV23Response.model_validate(forged_classification)

    missing_page_evidence = result.model_dump(mode="json")
    missing_page_evidence["page_overlap_findings"][0]["keyword_evidence"] = [
        item
        for item in missing_page_evidence["page_overlap_findings"][0][
            "keyword_evidence"
        ]
        if item["page_url"] == PAGES[0]
    ]
    with pytest.raises(ValidationError, match="must cover both reported pages"):
        KeywordResearchV23Response.model_validate(missing_page_evidence)

    forged_recommendation = result.model_dump(mode="json")
    forged_recommendation["recommendations"][0]["kind"] = "keep_pages_separate"
    with pytest.raises(
        ValueError,
        match="does not match trusted source inputs",
    ):
        validate_keyword_research_v23_response(
            forged_recommendation,
            request=request,
            m5=audit,
        )


@pytest.mark.parametrize(
    ("comparison_cap", "completed", "partially_assessed", "untouched"),
    [(0, 0, 0, 1), (11, 11, 1, 0), (12, 12, 0, 0)],
)
def test_v23_page_comparison_cap_reports_incomplete_work(
    monkeypatch,
    comparison_cap: int,
    completed: int,
    partially_assessed: int,
    untouched: int,
) -> None:
    from sga.keyword_research_v2 import topic_intelligence

    request, audit = _many_term_two_page_m5(12)
    monkeypatch.setattr(
        topic_intelligence,
        "MAX_PAGE_KEYWORD_COMPARISONS",
        comparison_cap,
    )

    result = analyze_keyword_research_v23(request, m5=audit)

    resource = result.resource_assessment
    assert resource.page_pairs_possible == 1
    assert resource.page_pairs_eligible == 1
    assert resource.page_pairs_completed == int(comparison_cap == 12)
    assert resource.page_pairs_partially_assessed == partially_assessed
    assert resource.page_pairs_untouched == untouched
    assert resource.page_pairs_unevaluated == partially_assessed + untouched
    assert resource.page_keyword_comparisons_possible == 12
    assert resource.page_keyword_comparisons_completed == completed
    assert resource.page_keyword_comparisons_unevaluated == 12 - completed
    truncated = comparison_cap < 12
    assert resource.page_keyword_comparisons_truncated is truncated
    if truncated and completed > 0:
        finding = result.page_overlap_findings[0]
        assert finding.analysis_status == "partial"
        assert finding.keyword_comparisons_completed == completed
        assert finding.keyword_comparisons_possible == 12
        assert "partially assessed" in result.recommendations[0].uncertainty
    assert resource.assessment_completeness == (
        "evidence_limited_and_truncated" if truncated else "evidence_limited"
    )


def test_v23_indexed_candidates_match_exhaustive_reference() -> None:
    left = [
        _fixture_assignment("left-a", PAGES[0], "primary").model_copy(
            update={
                "normalized_term": "oak pruning",
                "cluster_id": "CLUSTER-0000000000000001",
            }
        ),
        _fixture_assignment("left-b", PAGES[0], "primary").model_copy(
            update={
                "normalized_term": "maple care",
                "cluster_id": "CLUSTER-0000000000000001",
            }
        ),
    ]
    right = [
        _fixture_assignment("right-a", PAGES[1], "primary").model_copy(
            update={
                "normalized_term": "oak pruning",
                "cluster_id": "CLUSTER-0000000000000001",
            }
        ),
        _fixture_assignment("right-b", PAGES[1], "primary").model_copy(
            update={
                "normalized_term": "pine care",
                "cluster_id": "CLUSTER-0000000000000001",
            }
        ),
    ]
    left_terms = {item.normalized_term: [item] for item in left}
    right_terms = {item.normalized_term: [item] for item in right}
    left_clusters = {"CLUSTER-0000000000000001": left}
    right_clusters = {"CLUSTER-0000000000000001": right}
    exhaustive = {
        (first.candidate_id, second.candidate_id)
        for first in left
        for second in right
        if first.normalized_term == second.normalized_term
        or (first.cluster_id is not None and first.cluster_id == second.cluster_id)
    }
    indexed = list(
        _iter_indexed_pair_matches(
            left_terms,
            right_terms,
            left_clusters,
            right_clusters,
        )
    )

    assert len(indexed) == len(exhaustive) == 4
    assert {
        (first.candidate_id, second.candidate_id) for _, first, second in indexed
    } == exhaustive
    assert _indexed_pair_comparison_count(
        left_terms,
        right_terms,
        left_clusters,
        right_clusters,
    ) == len(exhaustive)


def test_v23_sparse_index_assesses_noneligible_page_pairs_without_budget() -> None:
    request, audit = _many_term_two_page_m5(1)
    pages = [
        *PAGES,
        *[f"https://guavatrees.com/coverage/{index}" for index in range(8)],
    ]
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(update={"authorized_target_pages": pages}).model_dump(
            mode="python"
        )
    )

    result = analyze_keyword_research_v23(request, m5=audit)
    resource = result.resource_assessment

    assert resource.page_pairs_possible == 45
    assert resource.page_pairs_eligible == 1
    assert resource.page_pairs_completed == 45
    assert resource.page_pairs_partially_assessed == 0
    assert resource.page_pairs_untouched == 0
    assert resource.page_keyword_comparisons_possible == 1
    assert resource.page_keyword_comparisons_completed == 1
    assert result.page_overlap_findings[0].analysis_status == "complete"


def test_v23_no_shared_assignments_completes_pair_without_keyword_work() -> None:
    request, audit = _base(
        ["oak pruning"],
        page_urls=[PAGES[0]],
        intents={"oak pruning": "informational"},
    )
    request = KeywordResearchV2Request.model_validate(
        request.model_copy(update={"authorized_target_pages": list(PAGES)}).model_dump(
            mode="python"
        )
    )

    result = analyze_keyword_research_v23(request, m5=audit)
    resource = result.resource_assessment

    assert result.page_overlap_findings == []
    assert resource.page_pairs_possible == 1
    assert resource.page_pairs_eligible == 0
    assert resource.page_pairs_completed == 1
    assert resource.page_pairs_partially_assessed == 0
    assert resource.page_pairs_untouched == 0
    assert resource.page_keyword_comparisons_possible == 0


def test_v23_empty_inputs_are_offline_and_return_explicit_insufficient_scope(
    monkeypatch,
    tmp_path,
) -> None:
    def deny_network(*args, **kwargs):
        raise AssertionError("network access is not permitted in M10.3")

    monkeypatch.setattr("socket.socket", deny_network)
    request = KeywordResearchV2Request(
        audit_id="empty-v23",
        audited_at=NOW,
        canonical_property_url=PROPERTY_URL,
        authorized_target_pages=[],
    )

    result = analyze_keyword_research_v23(request)

    assert result.page_overlap_findings == []
    assert result.topic_gap_findings == []
    assert result.recommendations == []
    assert result.resource_assessment.assessment_completeness == "evidence_limited"
    assert list(tmp_path.iterdir()) == []


def test_v23_maximum_page_keyword_workload_is_bounded_in_watchdog_subprocess() -> None:
    root = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        [
            str(root / "tests"),
            str(root / "src"),
            environment.get("PYTHONPATH", ""),
        ]
    )
    script = """
import json
import resource
import time
from datetime import UTC, datetime

from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.keyword_research_v2.topic_intelligence import _page_overlap_findings
from sga.keyword_research_v2.topic_intelligence_schemas import KeywordPageEvidenceV23

pages = ["https://guavatrees.com/services/tree-care"]
pages.extend(f"https://guavatrees.com/coverage/{index}" for index in range(1, 10))
request = KeywordResearchV2Request(
    audit_id="m1031-index-stress",
    audited_at=datetime.now(UTC),
    canonical_property_url="https://guavatrees.com/",
    authorized_target_pages=pages,
)
assignments = {}
for page_index, page in enumerate(pages):
    assignments[page] = [
        KeywordPageEvidenceV23(
            candidate_id=f"KEYWORD-{keyword_index:016x}",
            page_url=page,
            term=f"arborist service concept {keyword_index:03d}",
            normalized_term=f"arborist service concept {keyword_index:03d}",
            intent="commercial",
            page_role="primary",
            mapping_id=f"MAP-{keyword_index * 10 + page_index:016x}",
            evidence_references=[f"M5-KEYWORD-{keyword_index:016x}"],
        )
        for keyword_index in range(500)
    ]
started = time.perf_counter()
result = _page_overlap_findings(request, assignments, {})
elapsed = time.perf_counter() - started
evidence_observed = sum(item.keyword_evidence_items_observed for item in result.findings)
evidence_emitted = sum(len(item.keyword_evidence) for item in result.findings)
evidence_omitted = sum(item.keyword_evidence_items_omitted for item in result.findings)
assert result.page_pairs_possible == 45
assert result.page_pairs_eligible == 45
assert result.comparisons_possible == 22_500
assert result.comparisons_completed == 20_000
assert result.page_pairs_completed == 0
assert result.page_pairs_partially_assessed == 45
assert result.page_pairs_untouched == 0
assert evidence_observed == 40_000
assert evidence_emitted == 4_500
assert evidence_omitted == 35_500
print(json.dumps({
    "elapsed_seconds": elapsed,
    "max_rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    "page_pairs_completed": result.page_pairs_completed,
    "page_pairs_partially_assessed": result.page_pairs_partially_assessed,
    "page_pairs_untouched": result.page_pairs_untouched,
    "page_pairs_eligible": result.page_pairs_eligible,
    "comparisons_possible": result.comparisons_possible,
    "comparisons_completed": result.comparisons_completed,
    "comparisons_omitted": result.comparisons_possible - result.comparisons_completed,
    "evidence_items_observed": evidence_observed,
    "evidence_items_emitted": evidence_emitted,
    "evidence_items_omitted": evidence_omitted,
    "pair_comparison_counts": [
        item.keyword_comparisons_completed
        for item in result.findings
    ],
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        check=True,
        cwd=root,
        env=environment,
        text=True,
        timeout=15,
    )
    metrics = json.loads(completed.stdout)

    assert metrics["elapsed_seconds"] < 15
    assert metrics["page_pairs_completed"] == 0
    assert metrics["page_pairs_partially_assessed"] == 45
    assert metrics["page_pairs_untouched"] == 0
    assert metrics["page_pairs_eligible"] == 45
    assert metrics["comparisons_possible"] == 22_500
    assert metrics["comparisons_completed"] == 20_000
    assert metrics["comparisons_omitted"] == 2_500
    assert len(set(metrics["pair_comparison_counts"])) == 2
    assert sorted(metrics["pair_comparison_counts"]) == [444] * 25 + [445] * 20
    assert metrics["evidence_items_observed"] == 40_000
    assert metrics["evidence_items_emitted"] == 4_500
    assert metrics["evidence_items_omitted"] == 35_500
    assert metrics["max_rss"] > 0


def test_v23_maximum_full_response_respects_aggregate_budgets_in_watchdog() -> None:
    root = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        [
            str(root / "tests"),
            str(root / "src"),
            environment.get("PYTHONPATH", ""),
        ]
    )
    script = """
import json
import resource
from test_keyword_research_v21 import PAGES, _base
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.keyword_research_v2.topic_intelligence import (
    analyze_keyword_research_v23,
    validate_keyword_research_v23_response,
)

pages = [PAGES[0], *(f"https://guavatrees.com/coverage/{index}" for index in range(1, 10))]
request, audit = _base(
    [f"arborist service concept {index:03d}" for index in range(500)],
    page_urls=[PAGES[0]],
)
request = KeywordResearchV2Request.model_validate(
    request.model_copy(update={"authorized_target_pages": pages}).model_dump(mode="python")
)
mapping_by_keyword = {item.keyword_id: item for item in audit.page_mappings}
audit = KeywordAuditResponse.model_validate(
    audit.model_copy(
        update={
            "keywords": [
                item.model_copy(update={"page_urls": pages}) for item in audit.keywords
            ],
            "page_mappings": [
                mapping_by_keyword[candidate.keyword_id].model_copy(update={"page_url": page})
                for candidate in audit.keywords
                for page in pages
            ],
        }
    ).model_dump(mode="python")
)
response = analyze_keyword_research_v23(request, m5=audit)
serialized = response.model_dump_json().encode("utf-8")
assert len(serialized) <= 32 * 1024 * 1024
assert response.resource_assessment.aggregate_evidence_items_emitted <= 10_000
assert response.resource_assessment.aggregate_evidence_references_emitted <= 110_000
assert response.resource_assessment.aggregate_evidence_references_emitted == 69_000
assert len(response.page_overlap_findings) == 45
assert response.resource_assessment.findings_omitted == 0
assert response.resource_assessment.recommendations_omitted == response.resource_assessment.findings_omitted
assert validate_keyword_research_v23_response(
    serialized,
    request=request,
    m5=audit,
) == response
repeat = analyze_keyword_research_v23(request, m5=audit)
assert repeat == response
print(json.dumps({
    "response_bytes": len(serialized),
    "peak_rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    "page_findings_emitted": len(response.page_overlap_findings),
    "findings_omitted": response.resource_assessment.findings_omitted,
    "evidence_items_emitted": response.resource_assessment.aggregate_evidence_items_emitted,
    "evidence_references_emitted": response.resource_assessment.aggregate_evidence_references_emitted,
    "comparisons_completed": response.resource_assessment.page_keyword_comparisons_completed,
    "partial_pairs": response.resource_assessment.page_pairs_partially_assessed,
    "untouched_pairs": response.resource_assessment.page_pairs_untouched,
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        check=True,
        cwd=root,
        env=environment,
        text=True,
        timeout=90,
    )
    metrics = json.loads(completed.stdout)
    assert metrics["response_bytes"] <= 32 * 1024 * 1024
    assert metrics["peak_rss"] > 0
    assert metrics["page_findings_emitted"] > 0
    assert metrics["evidence_items_emitted"] <= 10_000
    assert metrics["evidence_references_emitted"] == 69_000
    assert metrics["comparisons_completed"] == 20_000
    assert metrics["page_findings_emitted"] == 45
    assert metrics["findings_omitted"] == 0
    assert metrics["partial_pairs"] == 45
    assert metrics["untouched_pairs"] == 0


def test_no_provider_calls_and_empty_inputs_remain_offline(
    monkeypatch, tmp_path
) -> None:
    def deny_network(*args, **kwargs):
        raise AssertionError("network access is not permitted in M10.2")

    monkeypatch.setattr("socket.socket", deny_network)
    request = KeywordResearchV2Request(
        audit_id="empty",
        audited_at=NOW,
        canonical_property_url=PROPERTY_URL,
        authorized_target_pages=[],
    )
    result = analyze_keyword_research_v21(request)
    assert result.intent_assessments == []
    assert result.semantic_relationships == []
    assert result.keyword_clusters == []
    assert result.page_mappings == []
    assert result.source_response.evidence_completeness == "insufficient"
    assert list(tmp_path.iterdir()) == []
