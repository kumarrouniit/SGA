import hashlib
import signal
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.crawler.schemas import CrawlResponse, HeadingEvidence, PageEvidence
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.schemas import KeywordAuditRequest, KeywordEvidence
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
