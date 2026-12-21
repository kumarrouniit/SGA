import hashlib
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from sga.advanced_content.schemas import (
    AdvancedContentAuditResponse,
    IntegratedEvidenceReference,
)
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
    CompetitorCandidate,
    CompetitorPageEvidence,
)
from sga.keyword_audit.schemas import (
    IntentEvidenceSufficiency,
    KeywordAuditResponse,
    KeywordPageMapping,
    KeywordProvenance,
)
from sga.keyword_research_v2.schemas import (
    CONTRACT_VERSION,
    INTENT_VOCABULARY_VERSION,
    CompatibleAuditSummary,
    FieldProvenance,
    IntentNormalization,
    IntentV2,
    IntentVocabularyV2,
    KeywordEvidenceRecord,
    KeywordResearchV2Request,
    KeywordResearchV2Response,
    KeywordTopicCandidateV2,
    M5PageMappingV2,
    RegisteredEvidenceReference,
    UnavailableMetric,
    VerificationStatus,
)

UNAVAILABLE_METRICS: list[UnavailableMetric] = [
    "search_volume",
    "ranking_position",
    "keyword_difficulty",
    "cost_per_click",
    "traffic",
    "clicks",
    "conversions",
]
UNSUPPORTED_FIELD_NAMES: list[str] = [str(item) for item in UNAVAILABLE_METRICS]

_INTENT_MAP: dict[str, IntentV2] = {
    "informational": "informational",
    "navigational": "navigational",
    "commercial": "commercial",
    "local": "local",
    "commercial_investigation": "commercial_investigation",
    "transactional": "transactional",
    "mixed": "mixed",
    "unknown": "unknown",
}


def adapt_keyword_research_v2(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV2Response:
    """Adapt validated M5/M6/M7 results without changing their evidence or claims."""
    response = _build_keyword_research_v2_response(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    validated_request = KeywordResearchV2Request.model_validate(
        request.model_dump(mode="python")
    )
    _validate_field_provenance_registry(response, validated_request, m5=m5)
    return response


def validate_keyword_research_v2_response(
    value: KeywordResearchV2Response | dict[str, object] | str | bytes,
    *,
    request: KeywordResearchV2Request,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV2Response:
    """Validate a response against separately supplied trusted source inputs.

    Ordinary response deserialization validates the contract's structure only.
    This function re-adapts the supplied source models and compares the complete
    response, so serialized response data cannot authenticate its own registry.
    """
    if isinstance(value, (str, bytes)):
        response = KeywordResearchV2Response.model_validate_json(value)
    elif isinstance(value, KeywordResearchV2Response):
        response = KeywordResearchV2Response.model_validate(
            value.model_dump(mode="python")
        )
    else:
        response = KeywordResearchV2Response.model_validate(value)
    validated_request = KeywordResearchV2Request.model_validate(
        request.model_dump(mode="python")
    )
    expected = _build_keyword_research_v2_response(
        validated_request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    _validate_field_provenance_registry(response, validated_request, m5=m5)
    if response.model_dump(mode="python") != expected.model_dump(mode="python"):
        raise ValueError(
            "keyword research v2 response does not match its trusted source inputs"
        )
    return response


def _build_keyword_research_v2_response(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV2Response:
    request = KeywordResearchV2Request.model_validate(request.model_dump(mode="python"))
    m5 = _revalidate(m5, KeywordAuditResponse)
    m6 = _revalidate(m6, AdvancedContentAuditResponse)
    m7 = _revalidate(m7, CompetitorAuditResponse)
    m7_request = _revalidate(m7_request, CompetitorAuditRequest)

    _validate_audit_references(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    source_registry = {
        (item.module, item.evidence_id): item
        for item in request.trusted_source_references
    }
    _validate_registered_references(
        request,
        source_registry,
        m5=m5,
        m6=m6,
        m7_request=m7_request,
    )
    warnings: list[str] = []
    abstentions: list[str] = []
    records: dict[str, KeywordEvidenceRecord] = {}
    candidates: list[KeywordTopicCandidateV2] = []
    summaries: list[CompatibleAuditSummary] = []

    if m5 is None:
        summaries.append(
            _unavailable_summary("M5", "No M5 keyword audit was supplied.")
        )
        abstentions.append("M5 keyword candidates are unavailable.")
    else:
        m5_records, m5_candidates, m5_warnings, m5_abstentions = _adapt_m5(
            request,
            m5,
            source_registry,
        )
        _merge_records(records, m5_records)
        candidates.extend(m5_candidates)
        warnings.extend(m5_warnings)
        abstentions.extend(m5_abstentions)
        summaries.append(
            CompatibleAuditSummary(
                module="M5",
                audit_id=m5.audit_id,
                status="partial" if m5_warnings else "adapted",
                source_record_count=len(m5.keywords),
                adapted_record_count=len(m5_records),
                limitations=[
                    "M5 intent and mappings remain evidence-limited candidates.",
                    "M5 has no market or language segmentation; requested scopes do not establish source scope.",
                    "Search demand, position, difficulty, CPC, traffic, clicks, and conversions are unavailable.",
                ],
            )
        )

    if m6 is None:
        summaries.append(
            _unavailable_summary("M6", "No M6 content audit was supplied.")
        )
    else:
        if not request.settings.include_m6_content_evidence:
            summaries.append(
                CompatibleAuditSummary(
                    module="M6",
                    audit_id=m6.audit_id,
                    status="unavailable",
                    source_record_count=len(m6.findings) + len(m6.integrated_evidence),
                    adapted_record_count=0,
                    limitations=[
                        "M6 evidence adaptation was disabled by request settings."
                    ],
                )
            )
            abstentions.append("M6 evidence adaptation was explicitly disabled.")
        else:
            m6_records, m6_warnings, m6_abstentions = _adapt_m6(
                request,
                m6,
                source_registry,
                records,
            )
            _merge_records(records, m6_records)
            warnings.extend(m6_warnings)
            abstentions.extend(m6_abstentions)
            summaries.append(
                CompatibleAuditSummary(
                    module="M6",
                    audit_id=m6.audit_id,
                    status="partial" if m6_warnings or m6_abstentions else "adapted",
                    source_record_count=len(m6.findings) + len(m6.integrated_evidence),
                    adapted_record_count=len(m6_records),
                    limitations=[
                        "M6 evidence describes supplied content analysis, not search-demand or ranking observations.",
                        "A finding is adapted only when every cited reference is in the supplied evidence registry.",
                    ],
                )
            )

    if m7 is None:
        if m7_request is not None:
            raise ValueError(
                "M7 request evidence cannot be supplied without its response"
            )
        summaries.append(
            _unavailable_summary("M7", "No M7 competitor audit was supplied.")
        )
    else:
        if m7_request is None:
            raise ValueError(
                "M7 adaptation requires its validated request to establish competitor ownership"
            )
        if m7_request.keyword_evidence is not None and (
            m5 is None
            or m7_request.keyword_evidence.model_dump(mode="python")
            != m5.model_dump(mode="python")
        ):
            raise ValueError(
                "M7 request's embedded M5 evidence must match the supplied M5 response"
            )
        if m7_request.advanced_content_evidence is not None and (
            m6 is None
            or m7_request.advanced_content_evidence.model_dump(mode="python")
            != m6.model_dump(mode="python")
        ):
            raise ValueError(
                "M7 request's embedded M6 evidence must match the supplied M6 response"
            )
        if not request.settings.include_m7_competitor_evidence:
            summaries.append(
                CompatibleAuditSummary(
                    module="M7",
                    audit_id=None,
                    status="unavailable",
                    source_record_count=(
                        len(m7.comparisons) + len(m7.gaps) + len(m7.opportunities)
                    ),
                    adapted_record_count=0,
                    limitations=[
                        "M7 evidence adaptation was disabled by request settings."
                    ],
                )
            )
            abstentions.append(
                "M7 competitor evidence adaptation was explicitly disabled."
            )
        else:
            m7_records, m7_warnings = _adapt_m7(
                request,
                m7,
                m7_request,
                source_registry,
                set(records),
            )
            _merge_records(records, m7_records)
            warnings.extend(m7_warnings)
            summaries.append(
                CompatibleAuditSummary(
                    module="M7",
                    audit_id=None,
                    status="partial" if m7_warnings else "adapted",
                    source_record_count=(
                        len(m7.comparisons) + len(m7.gaps) + len(m7.opportunities)
                    ),
                    adapted_record_count=len(m7_records),
                    limitations=[
                        "M7 exposes no audit ID or common market/language scope.",
                        "Competitor records remain competitor-owned and cannot support first-party claims.",
                        "M7 comparisons are caller-supplied evidence assessments, not independent SERP observations.",
                    ],
                )
            )

    if len(records) > 5_000:
        raise ValueError("adapted evidence exceeds the v2 record bound")
    if not records:
        abstentions.append("No evidence records could be safely adapted.")

    available_ids = set(records)
    for candidate in candidates:
        if not set(candidate.evidence_ids).issubset(available_ids):
            raise ValueError(
                "candidate references evidence outside the adapted registry"
            )
    source_ids = sorted(records)
    deterministic_ids = sorted(
        set(source_ids) | {item.candidate_id for item in candidates}
    )
    evidence_completeness = (
        "insufficient"
        if not records
        else "partial"
        if warnings
        or abstentions
        or not request.market_scopes
        or any(
            item.market_id is None and request.market_scopes
            for item in records.values()
        )
        or any(
            item.language_code is None and request.requested_language_scopes
            for item in records.values()
        )
        else "complete_for_declared_inputs"
    )
    if not request.market_scopes:
        warnings.append(
            "No explicit market scope was requested; records remain market-unsegmented."
        )
    if not request.requested_language_scopes:
        warnings.append(
            "No explicit language scope was requested; language is not inferred."
        )

    return KeywordResearchV2Response(
        contract_version=CONTRACT_VERSION,
        intent_vocabulary_version=INTENT_VOCABULARY_VERSION,
        request_audit_id=request.audit_id,
        audit_id=request.audit_id,
        audited_at=request.audited_at,
        canonical_property_url=request.canonical_property_url,
        authorized_target_pages=request.authorized_target_pages,
        market_scopes=request.market_scopes,
        requested_language_scopes=request.requested_language_scopes,
        aggregate_market_comparison=request.aggregate_market_comparison,
        existing_audit_summaries=sorted(summaries, key=lambda item: item.module),
        source_evidence_references=source_ids,
        evidence_records=[records[key] for key in source_ids],
        keyword_topic_candidates=sorted(
            candidates,
            key=lambda item: (item.normalized_term, item.candidate_id),
        ),
        intent_vocabulary=IntentVocabularyV2(
            mappings=dict(sorted(_INTENT_MAP.items())),
            limitations=[
                "Existing M5/M6/M7 labels are preserved; only the known labels are mapped.",
                "commercial and commercial_investigation remain distinct labels.",
                "mixed and unknown are never promoted to a confident intent.",
            ],
        ),
        evidence_completeness=evidence_completeness,
        unavailable_metrics=UNAVAILABLE_METRICS,
        deterministic_identifiers=deterministic_ids,
        warnings=_bounded_messages(warnings, "warnings"),
        abstentions=_bounded_messages(abstentions, "abstentions"),
    )


def _bounded_messages(messages: list[str], kind: str) -> list[str]:
    unique = sorted(set(messages))
    if len(unique) <= 100:
        return unique
    return [
        *unique[:99],
        f"{len(unique) - 99} additional {kind} omitted from this bounded display. Omitted messages do not establish evidence sufficiency; review the source audit and registered evidence scope.",
    ]


def _validate_field_provenance_registry(
    response: KeywordResearchV2Response,
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
) -> None:
    # One M5 keyword can be observed on multiple pages. A registration anchors
    # that keyword to one proven page; other provenance pages are accepted only
    # when the original supplied M5 record independently contains them.
    known_m5_pages = {}
    registered_m5 = {
        item.evidence_id
        for item in request.trusted_source_references
        if item.module == "M5"
    }
    if m5 is not None:
        for item in m5.keywords:
            if item.keyword_id not in registered_m5:
                continue
            values = [
                *item.page_urls,
                *(part.page_url for part in item.provenance if part.page_url),
            ]
            known_m5_pages[item.keyword_id] = {
                _canonical_page(value, request, set(request.authorized_target_pages))
                for value in values
            }

    registry = {
        (item.module, item.evidence_id): item
        for item in request.trusted_source_references
    }
    for record in response.evidence_records:
        for field in record.field_provenance:
            source = registry.get((field.source_module, field.source_reference))
            if source is None:
                raise ValueError(
                    "field provenance reference is absent from the trusted source registry"
                )
            if source.ownership != record.ownership:
                raise ValueError(
                    "field provenance ownership conflicts with its evidence record"
                )
            if (
                source.canonical_page_url is not None
                and field.canonical_page_url is not None
                and source.canonical_page_url != field.canonical_page_url
            ):
                known = known_m5_pages.get(field.source_reference, set())
                if not (
                    m5 is not None
                    and field.source_module == "M5"
                    and record.source_type == "m5_keyword_candidate"
                    and record.evidence_id == field.source_reference
                    and source.parent_audit_id == record.parent_audit_id == m5.audit_id
                    and source.canonical_page_url in known
                    and field.canonical_page_url in known
                ):
                    raise ValueError(
                        "field provenance page conflicts with its trusted source"
                    )
            if source.market_id != field.market_id:
                raise ValueError(
                    "field provenance market conflicts with its trusted source"
                )
            if source.language_code != field.language_code:
                raise ValueError(
                    "field provenance language conflicts with its trusted source"
                )


def _revalidate(value, model_type):
    if value is None:
        return None
    return model_type.model_validate(value.model_dump(mode="python"))


def validate_keyword_research_v2_source_references(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> None:
    """Validate supplied audit identities and evidence IDs against the request."""
    validated_request = KeywordResearchV2Request.model_validate(
        request.model_dump(mode="python")
    )
    m5 = _revalidate(m5, KeywordAuditResponse)
    m6 = _revalidate(m6, AdvancedContentAuditResponse)
    m7 = _revalidate(m7, CompetitorAuditResponse)
    m7_request = _revalidate(m7_request, CompetitorAuditRequest)
    _validate_audit_references(
        validated_request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    registry = {
        (item.module, item.evidence_id): item
        for item in validated_request.trusted_source_references
    }
    _validate_registered_references(
        validated_request,
        registry,
        m5=m5,
        m6=m6,
        m7_request=m7_request,
    )


def _validate_audit_references(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7: CompetitorAuditResponse | None,
    m7_request: CompetitorAuditRequest | None,
) -> None:
    references = {item.module: item for item in request.existing_audit_references}
    for module in ("M5", "M6", "M7"):
        reference = references.get(module)
        if module == "M5":
            audit_id = m5.audit_id if m5 is not None else None
            known_ids = _audit_evidence_ids("M5", m5) if m5 is not None else set()
        elif module == "M6":
            audit_id = m6.audit_id if m6 is not None else None
            known_ids = _audit_evidence_ids("M6", m6) if m6 is not None else set()
        else:
            audit_id = None
            known_ids = _audit_evidence_ids("M7", m7) if m7 is not None else set()
            if m7_request is not None:
                known_ids.update(
                    page.evidence_id
                    for candidate in m7_request.candidates
                    for page in candidate.pages
                )
        if audit_id is None and module != "M7" or (module == "M7" and m7 is None):
            if reference is not None:
                raise ValueError(f"{module} audit reference has no matching response")
            continue
        if reference is None:
            raise ValueError(f"{module} response requires an explicit audit reference")
        if reference.audit_id != audit_id:
            raise ValueError(f"{module} audit ID does not match the supplied response")
        if module == "M7" and m7_request is None:
            raise ValueError("M7 response requires its source request")
        if reference.evidence_ids and not set(reference.evidence_ids).issubset(
            known_ids
        ):
            raise ValueError(f"{module} audit reference contains unknown evidence IDs")


def _validate_registered_references(
    request: KeywordResearchV2Request,
    registry: dict[tuple[str, str], RegisteredEvidenceReference],
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7_request: CompetitorAuditRequest | None,
) -> None:
    m5_keywords = (
        {item.keyword_id: item for item in m5.keywords} if m5 is not None else {}
    )
    m6_integrated = (
        {(item.module, item.reference): item for item in m6.integrated_evidence}
        if m6 is not None
        else {}
    )
    m6_findings = {item.finding_id: item for item in m6.findings} if m6 else {}
    m7_pages = (
        {
            page.evidence_id: page
            for candidate in m7_request.candidates
            for page in candidate.pages
        }
        if m7_request is not None
        else {}
    )

    for (module, evidence_id), reference in registry.items():
        if module == "M5":
            item = m5_keywords.get(evidence_id)
            if item is not None:
                if m5 is None or reference.parent_audit_id != m5.audit_id:
                    raise ValueError(
                        "trusted M5 reference has conflicting or missing audit identity"
                    )
                known_pages = {
                    *item.page_urls,
                    *(
                        part.page_url
                        for part in item.provenance
                        if part.page_url is not None
                    ),
                }
                normalized_pages = {
                    _canonical_page(url, request, set(request.authorized_target_pages))
                    for url in known_pages
                }
                if (
                    reference.canonical_page_url is not None
                    and reference.canonical_page_url not in normalized_pages
                ):
                    raise ValueError(
                        "trusted M5 reference page conflicts with candidate provenance"
                    )
                if reference.canonical_page_url is None or not normalized_pages:
                    raise ValueError(
                        "trusted M5 reference requires a proven canonical page association"
                    )
                if (
                    reference.canonical_property_url is not None
                    and reference.canonical_property_url
                    != request.canonical_property_url
                ):
                    raise ValueError(
                        "trusted M5 reference property conflicts with the request"
                    )
            else:
                integrated = m6_integrated.get(("M5", evidence_id))
                if (
                    m6 is None
                    or integrated is None
                    or reference.parent_audit_id != m6.audit_id
                ):
                    raise ValueError(
                        "trusted M5 reference is absent from both M5 and M6 source evidence"
                    )
                page_url = _canonical_page(
                    integrated.url,
                    request,
                    set(request.authorized_target_pages),
                )
                if reference.canonical_page_url != page_url:
                    raise ValueError(
                        "M6-integrated M5 reference has conflicting page scope"
                    )
                _validate_m5_integrated_reference(m5, evidence_id, page_url)
            if (
                reference.ownership != "first_party"
                or reference.market_id is not None
                or reference.language_code is not None
            ):
                raise ValueError(
                    "M5 evidence must remain first-party and market-unsegmented"
                )
        elif module in {"M2", "M3", "M4A", "M4B"}:
            item = m6_integrated.get((module, evidence_id))
            if m6 is None or item is None:
                raise ValueError(
                    "trusted integrated reference is absent from supplied M6 evidence"
                )
            if (
                reference.parent_audit_id != m6.audit_id
                or reference.ownership != "first_party"
                or reference.market_id is not None
                or reference.language_code is not None
            ):
                raise ValueError(
                    "trusted M6 integrated reference has conflicting provenance"
                )
            page_url = _canonical_page(
                item.url,
                request,
                set(request.authorized_target_pages),
            )
            if reference.canonical_page_url != page_url:
                raise ValueError(
                    "trusted M6 integrated reference page is conflicting or missing"
                )
        elif module == "M6":
            item = m6_findings.get(evidence_id)
            if m6 is None or item is None:
                raise ValueError(
                    "trusted M6 finding is absent from supplied M6 evidence"
                )
            if (
                reference.parent_audit_id != m6.audit_id
                or reference.ownership != "first_party"
                or reference.market_id is not None
                or reference.language_code is not None
            ):
                raise ValueError(
                    "trusted M6 finding reference has conflicting provenance"
                )
            page_url = _canonical_page(
                item.affected_url,
                request,
                set(request.authorized_target_pages),
            )
            if reference.canonical_page_url != page_url:
                raise ValueError(
                    "trusted M6 finding reference has conflicting page scope"
                )
        elif module == "M7":
            page = m7_pages.get(evidence_id)
            if page is None:
                raise ValueError(
                    "trusted M7 reference is absent from the supplied competitor request"
                )
            if (
                reference.canonical_competitor_url != str(page.url)
                or reference.parent_audit_id is not None
                or reference.market_id is not None
                or reference.language_code is not None
            ):
                raise ValueError(
                    "trusted M7 reference has conflicting or unsupported scope"
                )
        else:
            raise ValueError("unsupported trusted evidence source module")


def _validate_m5_integrated_reference(
    audit: KeywordAuditResponse | None,
    evidence_id: str,
    page_url: str,
) -> None:
    if audit is None:
        raise ValueError("M6-integrated M5 references require the source M5 audit")
    if evidence_id.startswith("entity:"):
        entity_id = evidence_id.removeprefix("entity:")
        if not any(
            item.entity_id == entity_id and page_url in item.page_urls
            for item in audit.semantic_entities
        ):
            raise ValueError(
                "M6-integrated M5 entity reference is not present on the cited page"
            )
        return
    if evidence_id.startswith("mapping:"):
        keyword_id = evidence_id.removeprefix("mapping:")
        if not any(
            item.keyword_id == keyword_id and item.page_url == page_url
            for item in audit.page_mappings
        ):
            raise ValueError(
                "M6-integrated M5 mapping reference is not present on the cited page"
            )
        return
    if evidence_id.startswith("topic_gap:"):
        digest = evidence_id.removeprefix("topic_gap:")
        for item in audit.topic_gaps:
            expected = hashlib.sha256(item.topic.encode()).hexdigest()[:16]
            if digest == expected and page_url in item.page_urls:
                return
        raise ValueError("M6-integrated M5 topic-gap reference is not page-scoped")
    if evidence_id.startswith("relationship:"):
        parts = evidence_id.removeprefix("relationship:").split(":")
        if len(parts) == 2 and any(
            item.source_entity_id == parts[0]
            and item.target_entity_id == parts[1]
            and page_url in item.evidence_page_urls
            for item in audit.entity_relationships
        ):
            return
        raise ValueError("M6-integrated M5 relationship reference is not page-scoped")
    raise ValueError("M6-integrated M5 reference has an unsupported identity format")


def _audit_evidence_ids(module: str, audit) -> set[str]:
    if module == "M5":
        return {
            *[item.keyword_id for item in audit.keywords],
            *[item.cluster_id for item in audit.keyword_clusters],
            *[item.entity_id for item in audit.semantic_entities],
            *[item.finding_id for item in audit.findings],
        }
    if module == "M6":
        return {
            *[item.finding_id for item in audit.findings],
            *[item.reference for item in audit.integrated_evidence],
        }
    return {
        *[item.finding_id for item in audit.semantic_findings],
        *[item.finding_id for item in audit.gaps],
        *[item.opportunity_id for item in audit.opportunities],
    }


def _adapt_m5(
    request: KeywordResearchV2Request,
    audit: KeywordAuditResponse,
    registry: dict[tuple[str, str], RegisteredEvidenceReference],
) -> tuple[
    list[KeywordEvidenceRecord],
    list[KeywordTopicCandidateV2],
    list[str],
    list[str],
]:
    _require_same_property(request, audit.requested_url, "M5")
    _require_aware_timestamp(audit.audited_at, "M5 audit")
    if audit.audited_at > request.audited_at:
        raise ValueError("M5 audit timestamp follows the v2 audit")
    page_urls = set(request.authorized_target_pages)
    records: list[KeywordEvidenceRecord] = []
    candidates: list[KeywordTopicCandidateV2] = []
    warnings: list[str] = []
    abstentions: list[str] = []
    mappings_by_keyword: dict[str, list[KeywordPageMapping]] = defaultdict(list)
    for mapping in audit.page_mappings:
        mappings_by_keyword[mapping.keyword_id].append(mapping)
    for item in audit.keywords:
        source = registry.get(("M5", item.keyword_id))
        if source is None:
            abstentions.append(
                f"M5 candidate {item.keyword_id} was not adapted because it lacks a trusted source registration."
            )
            continue
        if source is not None:
            if (
                source.parent_audit_id != audit.audit_id
                or source.ownership != "first_party"
            ):
                raise ValueError(
                    "M5 source reference has conflicting audit or ownership"
                )
            if (
                source.canonical_property_url is not None
                and source.canonical_property_url != request.canonical_property_url
            ):
                raise ValueError("M5 source reference conflicts with target property")
            if source.market_id is not None or source.language_code is not None:
                raise ValueError(
                    "M5 does not expose source market or language metadata"
                )
        item_pages = {
            _canonical_page(url, request, page_urls) for url in item.page_urls
        }
        for provenance in item.provenance:
            if provenance.page_url is not None:
                _canonical_page(provenance.page_url, request, page_urls)
        if not item_pages:
            abstentions.append(
                f"M5 candidate {item.keyword_id} was not adapted because it has no authorized page association."
            )
            continue
        if (
            source is not None
            and source.canonical_page_url is not None
            and source.canonical_page_url not in item_pages
        ):
            raise ValueError("M5 registered page conflicts with candidate provenance")
        candidate_mappings = []
        for mapping in mappings_by_keyword[item.keyword_id]:
            mapping_page = _canonical_page(mapping.page_url, request, page_urls)
            candidate_mappings.append(
                M5PageMappingV2(
                    page_url=mapping_page,
                    mapping_status=mapping.mapping_status,
                    relevance_score=mapping.relevance_score,
                    relevance_evidence=mapping.relevance_evidence,
                    intent_compatibility=mapping.intent_compatibility,
                    evidence_sufficiency=mapping.evidence_sufficiency,
                    candidate_role=mapping.candidate_role,
                    limitation=mapping.limitation,
                )
            )
        candidate_mappings.sort(key=lambda mapping: mapping.page_url)
        field_provenance = [
            FieldProvenance(
                field_name="keyword",
                source_reference=item.keyword_id,
                source_module="M5",
                observed_value=(
                    f"{provenance.source_name}: {provenance.observed_text}"
                )[:500],
                verification_status=provenance.evidence_status,
                observed_at=provenance.observed_at,
                canonical_page_url=(
                    _canonical_page(provenance.page_url, request, page_urls)
                    if provenance.page_url is not None
                    else None
                ),
                market_id=None,
                language_code=None,
            )
            for provenance in item.provenance
        ]
        timestamps = sorted({part.observed_at for part in item.provenance})
        for timestamp in timestamps:
            _require_aware_timestamp(timestamp, "M5 source evidence")
        status = _combined_verification(item.provenance)
        if any(_is_stale(timestamp, request) for timestamp in timestamps):
            status = "insufficient"
            warnings.append(
                f"M5 candidate {item.keyword_id} includes stale source evidence."
            )
        limitations = [
            "M5 provides no source market or language segmentation.",
            "M5 keyword and page mappings are evidence-based candidates, not search rankings.",
            "M5 does not provide search volume, keyword difficulty, CPC, traffic, clicks, or conversions.",
        ]
        if source is None:
            warnings.append(
                f"M5 candidate {item.keyword_id} has no trusted source-scope registration."
            )
        if request.market_scopes or request.requested_language_scopes:
            warnings.append(
                f"M5 candidate {item.keyword_id} has no source market/language evidence."
            )
        if len(item_pages) == 1:
            page_url = next(iter(item_pages))
            property_url = None
        else:
            page_url = None
            property_url = request.canonical_property_url
        provider_names = sorted(
            {
                part.source_name
                for part in item.provenance
                if part.evidence_status == "provider_reported"
            }
        )
        intent = _normalize_intent(item.intent, item.intent_evidence_sufficiency)
        record = KeywordEvidenceRecord(
            evidence_id=item.keyword_id,
            source_type="m5_keyword_candidate",
            source_identity=f"M5:{audit.audit_id}",
            parent_audit_id=audit.audit_id,
            ownership="first_party",
            canonical_property_url=property_url or request.canonical_property_url,
            canonical_page_url=page_url,
            provider_name=provider_names[0] if len(provider_names) == 1 else None,
            collection_timestamp=None,
            observed_at=timestamps[0] if len(timestamps) == 1 else None,
            observation_timestamps=timestamps if len(timestamps) > 1 else [],
            market_id=None,
            language_code=None,
            verification_status=status,
            evidence_kind="observation",
            observation=item.keyword,
            interpretation=None,
            source_intent=intent,
            field_provenance=field_provenance,
            missing_fields=[
                "collection_timestamp",
                "provider_name",
                "source_market_coverage",
            ],
            unsupported_fields=UNSUPPORTED_FIELD_NAMES,
            limitations=limitations,
        )
        records.append(record)
        candidates.append(
            KeywordTopicCandidateV2(
                candidate_id=item.keyword_id,
                term=item.keyword,
                normalized_term=item.normalized_keyword,
                source_module="M5",
                source_audit_id=audit.audit_id,
                evidence_ids=[item.keyword_id],
                associated_page_urls=sorted(item_pages),
                m5_page_mappings=candidate_mappings,
                source_intent=intent,
                status="supported_candidate",
                market_id=None,
                language_code=None,
                limitations=limitations,
            )
        )
    return records, candidates, warnings, abstentions


def _adapt_m6(
    request: KeywordResearchV2Request,
    audit: AdvancedContentAuditResponse,
    registry: dict[tuple[str, str], RegisteredEvidenceReference],
    existing_records: dict[str, KeywordEvidenceRecord],
) -> tuple[list[KeywordEvidenceRecord], list[str], list[str]]:
    _require_same_property(request, audit.requested_url, "M6")
    _require_aware_timestamp(audit.audited_at, "M6 audit")
    if audit.audited_at > request.audited_at:
        raise ValueError("M6 audit timestamp follows the v2 audit")
    allowed_pages = set(request.authorized_target_pages)
    _assert_pages_in_scope(
        request,
        [item.url for item in audit.profiles]
        + [item.affected_url for item in audit.findings]
        + [item.url for item in audit.integrated_evidence],
        allowed_pages,
        "M6",
    )
    warnings: list[str] = []
    abstentions: list[str] = []
    records: list[KeywordEvidenceRecord] = []
    registered_by_evidence_id = {
        evidence_id: reference
        for (_module, evidence_id), reference in registry.items()
        if reference.ownership == "first_party"
    }
    trusted_ids = set(registered_by_evidence_id) | set(existing_records)

    integrated_by_reference: dict[str, list[IntegratedEvidenceReference]] = defaultdict(
        list
    )
    for item in audit.integrated_evidence:
        _require_aware_timestamp(item.observed_at, "M6 integrated evidence")
        integrated_by_reference[item.reference].append(item)
    for evidence_id, occurrences in sorted(integrated_by_reference.items()):
        associations = {
            (item.module, item.url, item.observed_at) for item in occurrences
        }
        if len(associations) != 1:
            warnings.append(
                f"M6 integrated evidence {evidence_id} has conflicting page or timestamp associations."
            )
            continue
        item = occurrences[0]
        reference = registry.get((item.module, evidence_id))
        canonical_url = _canonical_page(item.url, request, allowed_pages)
        if (
            reference is None
            or reference.parent_audit_id != audit.audit_id
            or reference.ownership != "first_party"
            or reference.canonical_page_url != canonical_url
        ):
            warnings.append(
                f"M6 integrated evidence {item.reference} lacks a matching registered source association."
            )
            continue
        if reference.market_id is not None or reference.language_code is not None:
            raise ValueError("M6 does not expose source market or language metadata")
        if item.observed_at > audit.audited_at or item.observed_at > request.audited_at:
            raise ValueError("M6 integrated evidence timestamp follows its audit")
        if _is_stale(item.observed_at, request):
            warnings.append(f"M6 integrated evidence {evidence_id} is stale.")
        records.append(
            KeywordEvidenceRecord(
                evidence_id=item.reference,
                source_type="m6_integrated_evidence",
                source_identity=f"M6 integrated {item.module} evidence",
                parent_audit_id=audit.audit_id,
                ownership="first_party",
                canonical_property_url=request.canonical_property_url,
                canonical_page_url=canonical_url,
                collection_timestamp=None,
                observed_at=item.observed_at,
                market_id=None,
                language_code=None,
                verification_status="insufficient",
                evidence_kind="observation",
                observation=item.summary,
                field_provenance=[
                    FieldProvenance(
                        field_name="summary",
                        source_reference=item.reference,
                        source_module=item.module,
                        observed_value=item.summary[:500],
                        verification_status="insufficient",
                        observed_at=item.observed_at,
                        canonical_page_url=canonical_url,
                        market_id=None,
                        language_code=None,
                    )
                ],
                missing_fields=["source_collection_timestamp"],
                unsupported_fields=UNSUPPORTED_FIELD_NAMES,
                limitations=[
                    "This is M6-integrated evidence linked to a registered source reference.",
                    "The source is not independently re-fetched or independently verified by this adapter.",
                ],
            )
        )

    for item in audit.findings:
        evidence_refs = {part.reference for part in item.evidence}
        if not evidence_refs or not evidence_refs.issubset(trusted_ids):
            abstentions.append(
                f"M6 finding {item.finding_id} was not adapted because one or more cited evidence references are unregistered."
            )
            continue
        if item.finding_id in existing_records:
            raise ValueError("duplicate evidence ID across M5 and M6")
        page_url = _canonical_page(item.affected_url, request, allowed_pages)
        fields: list[FieldProvenance] = []
        page_associations_valid = True
        for part in item.evidence:
            source = registered_by_evidence_id.get(part.reference)
            m5_record = existing_records.get(part.reference)
            source_module = source.module if source is not None else "M5"
            source_page = (
                source.canonical_page_url
                if source is not None
                else (m5_record.canonical_page_url if m5_record is not None else None)
            )
            if source_page != page_url:
                page_associations_valid = False
            fields.append(
                FieldProvenance(
                    field_name="finding_evidence",
                    source_reference=part.reference,
                    source_module=source_module,
                    observed_value=part.observed[:500],
                    verification_status=(
                        "insufficient" if source is None else "unverified"
                    ),
                    observed_at=None,
                    canonical_page_url=page_url,
                    market_id=None,
                    language_code=None,
                )
            )
        if not page_associations_valid:
            abstentions.append(
                f"M6 finding {item.finding_id} was not adapted because a cited source does not prove the same audited page."
            )
            continue
        if _is_stale(audit.audited_at, request):
            abstentions.append(
                f"M6 finding {item.finding_id} is stale and was not adapted as current evidence."
            )
            continue
        records.append(
            KeywordEvidenceRecord(
                evidence_id=item.finding_id,
                source_type="m6_content_finding",
                source_identity="M6 content audit",
                parent_audit_id=audit.audit_id,
                ownership="first_party",
                canonical_property_url=request.canonical_property_url,
                canonical_page_url=page_url,
                collection_timestamp=None,
                observed_at=None,
                verification_status="insufficient",
                evidence_kind=(
                    "candidate_recommendation"
                    if item.status == "inferred"
                    else "observation"
                ),
                observation=f"{item.title}: {item.rationale}",
                interpretation=item.recommendation,
                field_provenance=fields,
                missing_fields=[
                    "finding_observation_timestamp",
                    "collection_timestamp",
                ],
                unsupported_fields=UNSUPPORTED_FIELD_NAMES,
                limitations=[
                    "M6 is a content-analysis interpretation, not a search-performance measurement.",
                    "All cited references were checked against the supplied trusted evidence registry.",
                    *item.limitations[:8],
                ],
            )
        )
    return records, warnings, abstentions


def _adapt_m7(
    request: KeywordResearchV2Request,
    audit: CompetitorAuditResponse,
    original_request: CompetitorAuditRequest,
    registry: dict[tuple[str, str], RegisteredEvidenceReference],
    existing_ids: set[str],
) -> tuple[list[KeywordEvidenceRecord], list[str]]:
    _require_same_property(
        request, original_request.guava_crawl_evidence.requested_url, "M7"
    )
    _require_aware_timestamp(audit.audited_at, "M7 audit")
    _require_aware_timestamp(original_request.audited_at, "M7 source request")
    if audit.audited_at != original_request.audited_at:
        raise ValueError("M7 response timestamp does not match its source request")
    if audit.audited_at > request.audited_at:
        raise ValueError("M7 audit timestamp follows the v2 audit")
    allowed_pages = set(request.authorized_target_pages)
    selected_page_list = [
        _canonical_page(str(url), request, allowed_pages)
        for url in original_request.guava_service_page_urls
    ]
    if len(selected_page_list) != len(set(selected_page_list)):
        raise ValueError("M7 selected first-party pages must be unique")
    selected_pages = set(selected_page_list)
    if not selected_pages.issubset(allowed_pages):
        raise ValueError(
            "M7 selected first-party pages are outside the v2 authorization"
        )
    competitor_pages: dict[str, tuple[CompetitorCandidate, CompetitorPageEvidence]] = {}
    for candidate in original_request.candidates:
        for page in candidate.pages:
            if page.evidence_id in competitor_pages:
                raise ValueError("M7 competitor evidence IDs must be globally unique")
            competitor_pages[page.evidence_id] = (candidate, page)
    candidate_ids = {
        competitor.candidate_id for competitor in original_request.candidates
    }
    if len(candidate_ids) != len(original_request.candidates):
        raise ValueError("M7 competitor candidate IDs must be unique")
    candidates_by_id = {
        candidate.candidate_id: candidate for candidate in original_request.candidates
    }
    page_ids_by_candidate = {
        candidate_id: {page.evidence_id for page in candidate.pages}
        for candidate_id, candidate in candidates_by_id.items()
    }
    response_candidate_ids = {item.candidate_id for item in audit.qualifications}
    if response_candidate_ids != candidate_ids:
        raise ValueError(
            "M7 qualifications do not match the supplied competitor candidates"
        )
        for qualification in audit.qualifications:
            valid_refs = page_ids_by_candidate[qualification.candidate_id]
            if not set(qualification.evidence_refs).issubset(valid_refs):
                raise ValueError("M7 qualification cites unknown competitor evidence")

    used_refs: set[str] = set()
    first_party_registry = _m7_first_party_registry(
        request,
        original_request,
        registry,
    )
    for item in audit.comparisons:
        candidate = candidates_by_id.get(item.candidate_id)
        if candidate is None:
            raise ValueError("M7 comparison references an unknown competitor candidate")
        page_urls = {str(page.url) for page in candidate.pages}
        if str(item.competitor_page_url) not in page_urls:
            raise ValueError("M7 comparison page is outside its competitor candidate")
        if not set(item.competitor_evidence_refs).issubset(
            page_ids_by_candidate[item.candidate_id]
        ):
            raise ValueError(
                "M7 comparison contains an unknown competitor evidence reference"
            )
        used_refs.update(item.competitor_evidence_refs)
        if not set(item.guava_evidence_refs).issubset(first_party_registry):
            raise ValueError(
                "M7 comparison contains an unknown first-party evidence reference"
            )
    for item in [*audit.gaps, *audit.opportunities]:
        candidate_page_ids = page_ids_by_candidate.get(item.candidate_id)
        if candidate_page_ids is None:
            raise ValueError("M7 result references an unknown competitor candidate")
        if not set(item.competitor_evidence_refs).issubset(candidate_page_ids):
            raise ValueError(
                "M7 result contains a competitor reference from another candidate"
            )
        if not set(item.guava_evidence_refs).issubset(first_party_registry):
            raise ValueError(
                "M7 result contains an unknown first-party evidence reference"
            )
        if hasattr(item, "affected_url"):
            affected_page = _canonical_page(
                str(item.affected_url),
                request,
                allowed_pages,
            )
            if affected_page not in selected_pages:
                raise ValueError("M7 result affects a page outside selected scope")
        if hasattr(item, "guava_page_urls") and any(
            _canonical_page(str(url), request, allowed_pages) not in selected_pages
            for url in item.guava_page_urls
        ):
            raise ValueError(
                "M7 gap references a first-party page outside selected scope"
            )
        used_refs.update(item.competitor_evidence_refs)
    if not used_refs:
        return [], ["M7 returned no competitor evidence references to adapt."]
    if existing_ids.intersection(used_refs):
        raise ValueError(
            "competitor evidence IDs collide with first-party evidence IDs"
        )

    warnings: list[str] = []
    records: list[KeywordEvidenceRecord] = []
    for evidence_id in sorted(used_refs):
        candidate, page = competitor_pages[evidence_id]
        _require_aware_timestamp(page.observed_at, "M7 competitor observation")
        registered = registry.get(("M7", evidence_id))
        if registered is None:
            warnings.append(
                f"M7 competitor source {evidence_id} was not adapted because it lacks trusted source registration."
            )
            continue
        canonical_url = str(page.url)
        if (
            registered.ownership != "competitor"
            or registered.canonical_competitor_url != canonical_url
        ):
            raise ValueError(
                "M7 source registration conflicts with competitor page ownership"
            )
        if registered.parent_audit_id is not None:
            raise ValueError(
                "M7 source reference cannot claim an unavailable parent audit ID"
            )
        if registered.market_id is not None or registered.language_code is not None:
            raise ValueError("M7 does not expose validated market or language metadata")
        observation = " | ".join(
            item
            for item in [page.title, *page.headings, *page.technical_topics]
            if item
        )[:2_000]
        if not observation:
            observation = f"Competitor page evidence {evidence_id} was supplied without page text."
        timestamps = [page.observed_at]
        if page.observed_at > audit.audited_at or page.observed_at > request.audited_at:
            raise ValueError("M7 competitor observation timestamp follows the audit")
        verification_status = (
            "insufficient" if _is_stale(page.observed_at, request) else "unverified"
        )
        records.append(
            KeywordEvidenceRecord(
                evidence_id=evidence_id,
                source_type="m7_competitor_page",
                source_identity=(f"M7 {candidate.candidate_id}: {page.source_name}")[
                    :100
                ],
                parent_audit_id=None,
                ownership="competitor",
                canonical_competitor_url=canonical_url,
                provider_name=None,
                collection_timestamp=None,
                observed_at=timestamps[0],
                market_id=None,
                language_code=None,
                verification_status=verification_status,
                evidence_kind="observation",
                observation=observation,
                interpretation=None,
                source_intent=_normalize_intent(page.intent, "insufficient"),
                field_provenance=[
                    FieldProvenance(
                        field_name="competitor_page_content",
                        source_reference=evidence_id,
                        source_module="M7",
                        observed_value=observation[:500],
                        verification_status="unverified",
                        observed_at=page.observed_at,
                        market_id=None,
                        language_code=None,
                    ),
                ],
                missing_fields=[
                    "parent_audit_id",
                    "collection_timestamp",
                    "first_party_market_association",
                ],
                unsupported_fields=UNSUPPORTED_FIELD_NAMES,
                limitations=[
                    "This record is competitor-owned; it is not first-party Guava Trees evidence.",
                    "M7 does not expose an audit ID, so parent audit identity is unavailable.",
                    "Competitor market and language are not inferred from page content or target-market labels.",
                    "M7 response-derived comparisons and recommendations are not copied; only request-validated competitor observations are adapted.",
                ],
            )
        )
    return records, warnings


def _m7_first_party_registry(
    request: KeywordResearchV2Request,
    m7_request: CompetitorAuditRequest,
    trusted_registry: dict[tuple[str, str], RegisteredEvidenceReference],
) -> dict[str, Literal["M2", "M3", "M4A", "M4B", "M5", "M6"]]:
    selected_pages = {
        _canonical_page(str(url), request, set(request.authorized_target_pages))
        for url in m7_request.guava_service_page_urls
    }
    result: dict[str, Literal["M2", "M3", "M4A", "M4B", "M5", "M6"]] = {
        f"M2:{page.final_url}": "M2"
        for page in m7_request.guava_crawl_evidence.pages
        if str(page.final_url) in selected_pages
    }
    result.update(
        (str(page.final_url), "M2")
        for page in m7_request.guava_crawl_evidence.pages
        if f"M2:{page.final_url}" in result
    )
    if m7_request.onpage_evidence is not None:
        result.update(
            (item.finding_id, "M4A")
            for item in m7_request.onpage_evidence.findings
            if item.affected_url in selected_pages
        )
    if m7_request.link_evidence is not None:
        result.update(
            (item.observation_id, "M4B")
            for item in m7_request.link_evidence.observations
            if item.source_url in selected_pages
        )
    if m7_request.advanced_content_evidence is not None:
        audit = m7_request.advanced_content_evidence
        result[f"M6:{audit.audit_id}"] = "M6"
        result.update(
            (item.finding_id, "M6")
            for item in audit.findings
            if item.affected_url in selected_pages
        )
        result.update(
            (evidence.reference, "M6")
            for finding in audit.findings
            if finding.affected_url in selected_pages
            for evidence in finding.evidence
        )
        result.update(
            (item.reference, item.module)
            for item in audit.integrated_evidence
            if item.url in selected_pages
        )
        for assessment in audit.trust_assessments:
            result.update((item, "M6") for item in assessment.evidence_ids)
    if m7_request.keyword_evidence is not None:
        audit = m7_request.keyword_evidence
        result[f"M5:{audit.audit_id}"] = "M5"
        result[audit.audit_id] = "M5"
        result.update(
            (item.entity_id, "M5")
            for item in audit.semantic_entities
            if item.page_urls and set(item.page_urls).issubset(selected_pages)
        )
        result.update(
            (item.keyword_id, "M5")
            for item in audit.keywords
            if item.page_urls and set(item.page_urls).issubset(selected_pages)
        )
        result.update(
            (item.cluster_id, "M5")
            for item in audit.keyword_clusters
            if item.evidence_page_urls
            and set(item.evidence_page_urls).issubset(selected_pages)
        )
        result.update(
            (
                f"M5_MAPPING:{item.keyword_id}:{item.page_url}",
                "M5",
            )
            for item in audit.page_mappings
            if item.page_url in selected_pages
        )
        result.update(
            (
                f"M5_TOPIC:{item.topic}:{item.status}",
                "M5",
            )
            for item in audit.topic_gaps
            if set(item.page_urls).issubset(selected_pages)
        )
        result.update(
            (
                f"M5_REL:{item.source_entity_id}:{item.target_entity_id}",
                "M5",
            )
            for item in audit.entity_relationships
            if set(item.evidence_page_urls).issubset(selected_pages)
        )
    source_modules: dict[str, Literal["M2", "M3", "M4A", "M4B", "M5", "M6"]] = {
        "M2": "M2",
        "M3": "M3",
        "M4A": "M4A",
        "M4B": "M4B",
        "M5": "M5",
        "M6": "M6",
    }
    for (module, evidence_id), reference in trusted_registry.items():
        source_module = source_modules.get(module)
        if (
            source_module is not None
            and reference.ownership == "first_party"
            and reference.canonical_page_url in selected_pages
        ):
            result[evidence_id] = source_module
    return result


def _normalize_intent(
    source_label: str,
    sufficiency: IntentEvidenceSufficiency,
) -> IntentNormalization:
    normalized = _INTENT_MAP.get(source_label)
    if normalized is None:
        return IntentNormalization(
            original_label=source_label,
            normalized_label="unknown",
            normalization_note="Unrecognized source label was retained and mapped to unknown.",
            evidence_sufficiency="insufficient",
        )
    if normalized in {"mixed", "unknown"} and sufficiency in {"high", "medium"}:
        sufficiency = "low"
    return IntentNormalization(
        original_label=source_label,
        normalized_label=normalized,
        normalization_note=(
            "Source label is preserved without semantic relabeling."
            if source_label == normalized
            else f"Mapped known source label {source_label!r} to {normalized!r}."
        ),
        evidence_sufficiency=sufficiency,
    )


def _combined_verification(
    provenance: list[KeywordProvenance],
) -> VerificationStatus:
    statuses = {item.evidence_status for item in provenance}
    if len(statuses) != 1:
        return "insufficient"
    status = next(iter(statuses))
    status_map: dict[str, VerificationStatus] = {
        "verified_crawl": "verified_crawl",
        "provider_reported": "provider_reported",
        "independently_verified": "independently_verified",
        "analyst_supplied": "analyst_supplied",
        "unverified": "unverified",
    }
    return status_map.get(status, "insufficient")


def _is_stale(observed_at, request: KeywordResearchV2Request) -> bool:
    _require_aware_timestamp(observed_at, "source evidence")
    if observed_at > request.audited_at:
        raise ValueError("source observation timestamp follows the requested audit")
    return request.audited_at - observed_at > timedelta(
        days=request.settings.maximum_evidence_age_days
    )


def _require_aware_timestamp(value: datetime, source: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{source} timestamp must include a timezone")


def _canonical_page(
    value: str,
    request: KeywordResearchV2Request,
    allowed_pages: set[str],
) -> str:
    from sga.keyword_research_v2.schemas import canonical_first_party_url

    canonical = canonical_first_party_url(value)
    if (
        urlsplit(canonical).hostname
        != urlsplit(request.canonical_property_url).hostname
    ):
        raise ValueError("evidence page belongs to another property")
    if canonical not in allowed_pages:
        raise ValueError("evidence page is outside the authorized target page set")
    return canonical


def _assert_pages_in_scope(
    request: KeywordResearchV2Request,
    values: list[str],
    allowed_pages: set[str],
    module: str,
) -> None:
    for value in values:
        _canonical_page(value, request, allowed_pages)
    if not values and allowed_pages:
        return
    if not allowed_pages and values:
        raise ValueError(
            f"{module} page evidence cannot be proven without authorized pages"
        )


def _require_same_property(
    request: KeywordResearchV2Request, value: str, module: str
) -> None:
    from sga.keyword_research_v2.schemas import canonical_first_party_url

    canonical = canonical_first_party_url(value)
    if (
        urlsplit(canonical).hostname
        != urlsplit(request.canonical_property_url).hostname
    ):
        raise ValueError(f"{module} audit belongs to a different target property")


def _unavailable_summary(
    module: Literal["M5", "M6", "M7"],
    reason: str,
) -> CompatibleAuditSummary:
    return CompatibleAuditSummary(
        module=module,
        audit_id=None,
        status="not_supplied",
        source_record_count=0,
        adapted_record_count=0,
        limitations=[reason],
    )


def _merge_records(
    target: dict[str, KeywordEvidenceRecord],
    additions: list[KeywordEvidenceRecord],
) -> None:
    for item in additions:
        if item.evidence_id in target:
            raise ValueError(
                f"duplicate evidence ID across adapted sources: {item.evidence_id}"
            )
        target[item.evidence_id] = item
