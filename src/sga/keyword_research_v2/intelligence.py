import hashlib
import itertools
import re
import unicodedata
from collections import defaultdict
from typing import Literal, overload

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.adapter import (
    adapt_keyword_research_v2,
    validate_keyword_research_v2_response,
)
from sga.keyword_research_v2.intelligence_schemas import (
    MAX_CLUSTER_SIZE,
    MAX_PAGE_MAPPINGS,
    MAX_RELATIONSHIP_COMPARISONS,
    IntentAssessmentV21,
    IntentConfidence,
    KeywordClusterV21,
    KeywordResearchV21Response,
    KeywordResearchV22Response,
    MappingConfidence,
    PageMappingIntelligenceV21,
    ResourceAssessmentV22,
    SemanticRelationshipV21,
)
from sga.keyword_research_v2.schemas import IntentV2, KeywordResearchV2Request

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_ALIAS_CUE_RE = re.compile(
    r"\b(?:also known as|commonly known as|also called|synonym(?:ous with)?|a\.?k\.?a\.?)\b",
    re.IGNORECASE,
)
_GENERIC_TOKENS = frozenset(
    {
        "a",
        "an",
        "and",
        "best",
        "for",
        "in",
        "near",
        "of",
        "on",
        "service",
        "services",
        "the",
        "to",
        "with",
    }
)
MAX_ALIAS_EVIDENCE_RECORDS = 500
MAX_ALIAS_TEXT_VALUES_INSPECTED = 50_000
MAX_EVIDENCE_REFERENCES = 100
MAX_CLUSTER_ADMISSION_CHECKS = 125_000
MAX_CLUSTER_MEMBER_CHECKS = 1_000_000
_EQUIVALENT_RELATIONSHIPS = frozenset({"exact_duplicate", "verified_alias"})


def analyze_keyword_research_v21(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV21Response:
    """Build deterministic v2.1 intelligence from trusted legacy source inputs."""
    source_response = adapt_keyword_research_v2(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    validate_keyword_research_v2_response(
        source_response,
        request=request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    return _build_intelligence(source_response)


def analyze_keyword_research_v22(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV22Response:
    """Build resource-observable v2.2 intelligence from trusted source inputs."""
    source_response = adapt_keyword_research_v2(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    validate_keyword_research_v2_response(
        source_response,
        request=request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    return _build_intelligence(source_response, version="2.2")


def validate_keyword_research_v21_response(
    value: KeywordResearchV21Response | dict[str, object] | str | bytes,
    *,
    request: KeywordResearchV2Request,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV21Response:
    """Validate serialized intelligence against separately supplied source inputs."""
    if isinstance(value, (str, bytes)):
        response = KeywordResearchV21Response.model_validate_json(value)
    elif isinstance(value, KeywordResearchV21Response):
        response = KeywordResearchV21Response.model_validate(
            value.model_dump(mode="python")
        )
    else:
        response = KeywordResearchV21Response.model_validate(value)
    expected = analyze_keyword_research_v21(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    if response.model_dump(mode="python") != expected.model_dump(mode="python"):
        raise ValueError("keyword v2.1 response does not match trusted source inputs")
    return response


def validate_keyword_research_v22_response(
    value: KeywordResearchV22Response | dict[str, object] | str | bytes,
    *,
    request: KeywordResearchV2Request,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV22Response:
    """Validate v2.2 output against independently supplied trusted source inputs."""
    if isinstance(value, (str, bytes)):
        response = KeywordResearchV22Response.model_validate_json(value)
    elif isinstance(value, KeywordResearchV22Response):
        response = KeywordResearchV22Response.model_validate(
            value.model_dump(mode="python")
        )
    else:
        response = KeywordResearchV22Response.model_validate(value)
    expected = analyze_keyword_research_v22(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    if response.model_dump(mode="python") != expected.model_dump(mode="python"):
        raise ValueError("keyword v2.2 response does not match trusted source inputs")
    return response


@overload
def _build_intelligence(
    source_response,
    *,
    version: Literal["2.1"] = "2.1",
) -> KeywordResearchV21Response: ...


@overload
def _build_intelligence(
    source_response,
    *,
    version: Literal["2.2"],
) -> KeywordResearchV22Response: ...


def _build_intelligence(
    source_response,
    *,
    version: str = "2.1",
) -> KeywordResearchV21Response | KeywordResearchV22Response:
    candidates = source_response.keyword_topic_candidates
    records_by_id = {
        item.evidence_id: item for item in source_response.evidence_records
    }
    candidate_by_id = {item.candidate_id: item for item in candidates}
    intent_assessments = [
        _assess_intent(candidate, records_by_id) for candidate in candidates
    ]
    (
        relations,
        comparisons,
        relationship_truncated,
        alias_evidence_truncated,
        relationship_metrics,
    ) = _relationships(source_response, candidate_by_id, records_by_id)
    cluster_result = _clusters_with_metrics(
        source_response,
        relations,
        intent_assessments,
    )
    mapping_result = _page_mappings_with_metrics(source_response, records_by_id)
    clusters = cluster_result["clusters"]
    mappings = mapping_result["mappings"]
    referenced = {
        reference
        for relationship in relations
        for reference in relationship.evidence_references
    }
    referenced.update(
        reference
        for mapping in mappings
        for reference in (
            mapping.page_purpose_evidence
            + mapping.content_evidence
            + mapping.anchor_evidence
        )
    )
    evidence_reference_operations = (
        sum(len(item.evidence_references) for item in relations)
        + sum(
            len(mapping.page_purpose_evidence)
            + len(mapping.content_evidence)
            + len(mapping.anchor_evidence)
            for mapping in mappings
        )
        + sum(len(candidate.evidence_ids) for candidate in candidates)
    )
    unavailable = sorted(
        {
            reference
            for candidate in candidates
            for reference in candidate.evidence_ids
            if reference not in referenced
        }
    )
    warnings = []
    if relationship_truncated:
        warnings.append(
            f"Relationship comparison limit {MAX_RELATIONSHIP_COMPARISONS} reached; remaining pairs were not evaluated."
        )
    if alias_evidence_truncated:
        if relationship_metrics["alias_text_values_omitted"] is None:
            warnings.append(
                f"Alias text inspection reached its {MAX_ALIAS_TEXT_VALUES_INSPECTED}-value limit; uninspected evidence was not used."
            )
        if relationship_metrics["alias_evidence_records_omitted"] is None or (
            relationship_metrics["alias_evidence_records_omitted"] > 0
        ):
            warnings.append(
                f"Alias indexing was limited to {MAX_ALIAS_EVIDENCE_RECORDS} eligible first-party evidence records."
            )
    if cluster_result["truncated"]:
        warnings.append(
            "Cluster admission work reached its deterministic limit; remaining candidates were not admitted."
        )
    if cluster_result["cluster_size_limit_reached"]:
        warnings.append(
            f"Cluster membership reached the {MAX_CLUSTER_SIZE}-candidate limit; additional memberships were not included."
        )
    if mapping_result["truncated"]:
        warnings.append(
            f"Mapping work was limited to {MAX_PAGE_MAPPINGS} candidate-page opportunities."
        )
    if source_response.market_scopes and any(
        candidate.market_id is None for candidate in candidates
    ):
        warnings.append(
            "Legacy candidates lack validated market provenance; cross-market grouping was withheld."
        )
    if source_response.requested_language_scopes and any(
        candidate.language_code is None for candidate in candidates
    ):
        warnings.append(
            "Legacy candidates lack validated language provenance; cross-language grouping was withheld."
        )
    result_values: dict[str, object] = {
        "source_response": source_response,
        "intent_assessments": intent_assessments,
        "semantic_relationships": relations,
        "keyword_clusters": clusters,
        "page_mappings": mappings,
        "relationship_comparisons_performed": comparisons,
        "relationship_comparisons_truncated": relationship_truncated,
        "unavailable_evidence_references": unavailable,
        "warnings": sorted(set(warnings)),
        "limitations": [
            "Intent labels are supplied legacy classifications, not verified SERP intent.",
            "No model or provider is called; no advisory suggestion is included.",
            "Token overlap is only a lexical cue and is not semantic understanding.",
            "Only explicit evidence text with an alias cue can establish a verified alias.",
            "Clusters require pairwise confirmed equivalence; related topics remain separate.",
            "Legacy market and language provenance is not inferred.",
            "Mappings are recommendations and are not ranking or cannibalization claims.",
        ],
    }
    if version == "2.1":
        return KeywordResearchV21Response.model_validate(result_values)
    total_possible_relationships = relationship_metrics[
        "relationship_comparisons_possible"
    ]
    alias_scan_truncated = relationship_metrics["alias_analysis_truncated"]
    mapping_truncated = mapping_result["truncated"]
    cluster_work_truncated = cluster_result["truncated"]
    cluster_size_limit_reached = cluster_result["cluster_size_limit_reached"]
    resource_assessment = ResourceAssessmentV22(
        relationship_comparisons_possible=total_possible_relationships,
        relationship_comparisons_completed=comparisons,
        relationship_comparisons_unevaluated=total_possible_relationships - comparisons,
        alias_source_records_inspected=relationship_metrics[
            "alias_source_records_inspected"
        ],
        alias_source_records_uninspected=relationship_metrics[
            "alias_source_records_uninspected"
        ],
        alias_evidence_records_accepted=relationship_metrics[
            "alias_evidence_records_accepted"
        ],
        alias_evidence_records_omitted=relationship_metrics[
            "alias_evidence_records_omitted"
        ],
        alias_text_values_examined=relationship_metrics["alias_text_values_examined"],
        alias_text_values_omitted=relationship_metrics["alias_text_values_omitted"],
        alias_lookup_operations=relationship_metrics["alias_lookup_operations"],
        alias_reference_candidates_inspected=relationship_metrics[
            "alias_reference_candidates_inspected"
        ],
        alias_analysis_truncated=alias_scan_truncated,
        cluster_admission_checks=cluster_result["admission_checks"],
        cluster_member_checks=cluster_result["member_checks"],
        cluster_candidates_omitted=cluster_result["candidates_omitted"],
        cluster_work_limit_reached=cluster_work_truncated,
        cluster_size_limit_reached=cluster_size_limit_reached,
        cluster_size_membership_checks_omitted=cluster_result[
            "cluster_size_membership_checks_omitted"
        ],
        mapping_opportunities_possible=mapping_result["possible"],
        mapping_opportunities_completed=mapping_result["completed"],
        mapping_opportunities_omitted=mapping_result["possible"]
        - mapping_result["completed"],
        mapping_evidence_reference_checks=mapping_result["reference_checks"],
        mapping_limits_reached=mapping_truncated,
        evidence_references_processed=evidence_reference_operations,
        generated_output_items=(
            len(intent_assessments) + len(relations) + len(clusters) + len(mappings)
        ),
        assessment_completeness=_assessment_completeness(
            truncated=(
                relationship_truncated
                or alias_scan_truncated
                or cluster_work_truncated
                or cluster_size_limit_reached
                or mapping_truncated
            ),
            evidence_limited=(
                bool(unavailable)
                or source_response.evidence_completeness
                != "complete_for_declared_inputs"
            ),
        ),
    )
    return KeywordResearchV22Response.model_validate(
        {
            **result_values,
            "resource_assessment": resource_assessment,
        }
    )


def _assessment_completeness(
    *,
    truncated: bool,
    evidence_limited: bool,
) -> Literal[
    "complete",
    "evidence_limited",
    "truncated",
    "evidence_limited_and_truncated",
]:
    if truncated and evidence_limited:
        return "evidence_limited_and_truncated"
    if truncated:
        return "truncated"
    if evidence_limited:
        return "evidence_limited"
    return "complete"


def _assess_intent(candidate, records_by_id) -> IntentAssessmentV21:
    labels: list[IntentV2] = []
    references: list[str] = []
    for evidence_id in candidate.evidence_ids:
        record = records_by_id.get(evidence_id)
        if record is None or record.ownership != "first_party":
            continue
        if record.source_intent is not None:
            labels.append(record.source_intent.normalized_label)
            references.append(evidence_id)
    if candidate.source_intent.original_label:
        labels.append(candidate.source_intent.normalized_label)
        references.extend(candidate.evidence_ids)
    unique_labels = sorted(set(labels))
    if len(unique_labels) > 1:
        normalized = "unknown"
        status = "conflicting_evidence"
        confidence = "insufficient"
    elif not unique_labels:
        normalized = "unknown"
        status = "unavailable"
        confidence = "insufficient"
    else:
        normalized = unique_labels[0]
        ambiguous = normalized in {"mixed", "unknown"}
        status = "ambiguous" if ambiguous else "supplied_label"
        confidence = (
            "insufficient"
            if ambiguous
            else candidate.source_intent.evidence_sufficiency
        )
    return IntentAssessmentV21(
        candidate_id=candidate.candidate_id,
        original_labels=sorted(
            {
                candidate.source_intent.original_label,
                *[
                    records_by_id[evidence_id].source_intent.original_label
                    for evidence_id in candidate.evidence_ids
                    if evidence_id in records_by_id
                    and records_by_id[evidence_id].source_intent is not None
                ],
            }
        ),
        normalized_label=normalized,
        evidence_references=sorted(set(references)),
        confidence=confidence,
        status=status,
        limitations=[
            "M5 intent is retained as supplied; it is not independently verified against SERP observations."
        ],
        model_advisory=None,
    )


def _relationships(source_response, candidate_by_id, records_by_id):
    candidate_ids = sorted(candidate_by_id)
    page_sets = {
        candidate_id: set(candidate_by_id[candidate_id].associated_page_urls)
        for candidate_id in candidate_ids
    }
    normalized_terms = {
        candidate_id: _normalize_term(candidate_by_id[candidate_id].normalized_term)
        for candidate_id in candidate_ids
    }
    tokens = {
        candidate_id: _tokens_from_normalized(normalized_terms[candidate_id])
        for candidate_id in candidate_ids
    }
    alias_term_forms = {
        candidate_id: frozenset(
            (
                _normalize_term(candidate_by_id[candidate_id].term),
                normalized_terms[candidate_id],
            )
        )
        for candidate_id in candidate_ids
    }
    possible_comparisons = len(candidate_ids) * (len(candidate_ids) - 1) // 2
    comparison_count = min(possible_comparisons, MAX_RELATIONSHIP_COMPARISONS)
    alias_index, alias_metrics = _verified_alias_index(records_by_id)
    page_context_by_url: dict[str, list[str]] = defaultdict(list)
    for record in records_by_id.values():
        if (
            record.ownership == "first_party"
            and record.canonical_page_url is not None
            and record.source_type in {"m6_content_finding", "m6_integrated_evidence"}
        ):
            page_context_by_url[record.canonical_page_url].append(record.evidence_id)
    page_context_by_url = {
        page: [min(evidence_ids)]
        for page, evidence_ids in page_context_by_url.items()
        if evidence_ids
    }
    results = []
    alias_lookup_operations = 0
    for pair_index, (left_id, right_id) in enumerate(
        itertools.combinations(candidate_ids, 2)
    ):
        if pair_index >= comparison_count:
            break
        left = candidate_by_id[left_id]
        right = candidate_by_id[right_id]
        scope = _scope_compatibility(source_response, left, right)
        intent = _intent_compatibility(
            left.source_intent.normalized_label,
            right.source_intent.normalized_label,
        )
        left_term = normalized_terms[left_id]
        right_term = normalized_terms[right_id]
        left_tokens = tokens[left_id]
        right_tokens = tokens[right_id]
        shared_pages = page_sets[left_id] & page_sets[right_id]
        alias_refs = []
        alias_references_truncated = False
        if scope != "different":
            alias_refs, lookups, alias_candidates, alias_references_truncated = (
                _verified_alias_references(
                    alias_term_forms[left_id],
                    alias_term_forms[right_id],
                    alias_index,
                )
            )
            alias_lookup_operations += lookups
            alias_metrics["alias_reference_candidates_inspected"] = (
                alias_metrics.get("alias_reference_candidates_inspected", 0)
                + alias_candidates
            )
        evidence_refs = sorted(set(left.evidence_ids + right.evidence_ids))
        (
            relation,
            confidence,
            rationale,
            equivalent,
        ) = _classify_pair(
            left_term,
            right_term,
            left_tokens,
            right_tokens,
            bool(shared_pages),
            bool(alias_refs),
            intent,
            scope,
        )
        if relation == "verified_alias":
            evidence_refs = sorted(set(evidence_refs + alias_refs))
        if relation == "related_entity_or_topic":
            evidence_refs = sorted(
                set(evidence_refs)
                | set(_page_context_references(shared_pages, page_context_by_url))
            )
        evidence_refs, references_truncated = _bounded_references(evidence_refs)
        references_truncated = references_truncated or alias_references_truncated
        limitations = [
            "No shared-word or token-overlap score is interpreted as semantic understanding.",
            "Potential and low-confidence relations require human review.",
        ]
        if references_truncated:
            limitations.append(
                f"Evidence references are limited to {MAX_EVIDENCE_REFERENCES} deterministic entries."
            )
        results.append(
            SemanticRelationshipV21(
                relationship_id=_stable_id("REL-", left_id, right_id, relation),
                source_candidate_id=left_id,
                target_candidate_id=right_id,
                relationship=relation,
                evidence_references=evidence_refs,
                rationale=rationale,
                confidence=confidence,
                equivalent_for_clustering=equivalent,
                intent_compatible=intent,
                scope_compatible=scope,
                limitations=limitations,
            )
        )
    truncated = comparison_count < possible_comparisons
    alias_metrics["alias_lookup_operations"] = alias_lookup_operations
    alias_metrics["relationship_comparisons_possible"] = possible_comparisons
    alias_metrics["alias_analysis_truncated"] = alias_metrics[
        "alias_analysis_truncated"
    ]
    return (
        results,
        comparison_count,
        truncated,
        alias_metrics["alias_evidence_records_omitted"] is None
        or alias_metrics["alias_evidence_records_omitted"] > 0
        or alias_metrics["alias_analysis_truncated"],
        alias_metrics,
    )


def _verified_alias_index(records_by_id):
    alias_sources = [
        (evidence_id, record)
        for evidence_id, record in sorted(records_by_id.items())
        if record.ownership == "first_party"
        and record.verification_status in {"verified_crawl", "independently_verified"}
    ]
    pair_references: dict[tuple[str, str], set[str]] = defaultdict(set)
    source_records_inspected = 0
    text_values_examined = 0
    accepted_records = 0
    truncated = False
    stop = False

    for evidence_id, record in alias_sources:
        if stop:
            break
        source_records_inspected += 1
        record_keys: set[tuple[str, str]] = set()
        has_alias_cue = False
        for text in _alias_text_values(record):
            if text_values_examined >= MAX_ALIAS_TEXT_VALUES_INSPECTED:
                truncated = True
                stop = True
                break
            text_values_examined += 1
            if not _ALIAS_CUE_RE.search(text):
                continue
            has_alias_cue = True
            statement = _alias_statement_terms(text)
            if statement is not None:
                left_statement, right_statement = statement
                record_keys.add(
                    (left_statement, right_statement)
                    if left_statement <= right_statement
                    else (right_statement, left_statement)
                )
        if has_alias_cue:
            accepted_records += 1
            if accepted_records <= MAX_ALIAS_EVIDENCE_RECORDS:
                for key in record_keys:
                    pair_references[key].add(evidence_id)
    if source_records_inspected < len(alias_sources):
        truncated = True

    omitted_records = (
        None if truncated else max(0, accepted_records - MAX_ALIAS_EVIDENCE_RECORDS)
    )
    return (
        {
            key: (
                tuple(sorted(evidence_ids)[:MAX_EVIDENCE_REFERENCES]),
                len(evidence_ids),
            )
            for key, evidence_ids in pair_references.items()
        },
        {
            "alias_source_records_inspected": source_records_inspected,
            "alias_source_records_uninspected": len(alias_sources)
            - source_records_inspected,
            "alias_evidence_records_accepted": min(
                accepted_records,
                MAX_ALIAS_EVIDENCE_RECORDS,
            ),
            "alias_evidence_records_omitted": omitted_records,
            "alias_text_values_examined": text_values_examined,
            "alias_text_values_omitted": None if truncated else 0,
            "alias_lookup_operations": 0,
            "alias_reference_candidates_inspected": 0,
            "alias_analysis_truncated": truncated
            or accepted_records > MAX_ALIAS_EVIDENCE_RECORDS,
        },
    )


def _classify_pair(
    left_term,
    right_term,
    left_tokens,
    right_tokens,
    shared_page,
    verified_alias,
    intent_compatibility,
    scope_compatibility,
):
    overlap = left_tokens & right_tokens
    if scope_compatibility == "different":
        return (
            "unknown",
            "insufficient",
            "Candidate market or language scopes conflict.",
            False,
        )
    if left_term == right_term:
        return (
            "exact_duplicate",
            "high",
            "Terms have identical Unicode-normalized, case-folded text.",
            intent_compatibility == "compatible"
            and scope_compatibility == "compatible",
        )
    if verified_alias and scope_compatibility == "compatible":
        return (
            "verified_alias",
            "high",
            "Trusted first-party source text explicitly links both terms with an alias cue.",
            intent_compatibility == "compatible",
        )
    if left_tokens and left_tokens == right_tokens:
        return (
            "lexical_variant",
            "low",
            "Terms contain the same lexical tokens in a different order; equivalence is not established.",
            False,
        )
    if (
        left_tokens
        and right_tokens
        and left_tokens < right_tokens
        and intent_compatibility != "different"
        and scope_compatibility == "compatible"
    ):
        return (
            "broader_concept",
            "low",
            "The left phrase is a strict token subset; broader meaning is only a candidate.",
            False,
        )
    if (
        left_tokens
        and right_tokens
        and right_tokens < left_tokens
        and intent_compatibility != "different"
        and scope_compatibility == "compatible"
    ):
        return (
            "narrower_concept",
            "low",
            "The right phrase is a strict token subset; narrower meaning is only a candidate.",
            False,
        )
    if (
        shared_page
        and intent_compatibility != "different"
        and scope_compatibility == "compatible"
    ):
        return (
            "related_entity_or_topic",
            "low",
            "Both first-party keyword observations are associated with the same authorized page; co-occurrence is not equivalence.",
            False,
        )
    if overlap - _GENERIC_TOKENS and intent_compatibility != "different":
        return (
            "potentially_related",
            "low",
            "Terms share non-generic lexical tokens; this is a lexical clue, not semantic evidence.",
            False,
        )
    if intent_compatibility == "unknown" or scope_compatibility == "unknown":
        return (
            "unknown",
            "insufficient",
            "Intent or market/language scope is ambiguous or unsegmented.",
            False,
        )
    if intent_compatibility == "different":
        return (
            "unrelated",
            "medium",
            "Supplied intent labels differ; no verified equivalence is asserted.",
            False,
        )
    return (
        "unrelated",
        "low",
        "No supported lexical, alias, or shared-page relationship was found in supplied evidence.",
        False,
    )


def _clusters(source_response, relationships, intent_assessments):
    return _clusters_with_metrics(
        source_response,
        relationships,
        intent_assessments,
    )["clusters"]


def _clusters_with_metrics(source_response, relationships, intent_assessments):
    candidates = source_response.keyword_topic_candidates
    candidates_by_id = {item.candidate_id: item for item in candidates}
    intents_by_id = {item.candidate_id: item for item in intent_assessments}
    relation_by_pair = {
        frozenset((item.source_candidate_id, item.target_candidate_id)): item
        for item in relationships
    }
    clusters: list[list[str]] = []
    admission_checks = 0
    member_checks = 0
    cluster_size_membership_checks_omitted = 0
    cluster_size_limit_reached = False
    candidates_omitted = 0
    truncated = False
    ordered_candidates = sorted(candidates, key=lambda item: item.candidate_id)
    for candidate_index, candidate in enumerate(ordered_candidates):
        if not candidate.normalized_term.strip():
            continue
        placed = False
        for cluster in clusters:
            if len(cluster) >= MAX_CLUSTER_SIZE:
                cluster_size_limit_reached = True
                cluster_size_membership_checks_omitted += 1
                continue
            if admission_checks >= MAX_CLUSTER_ADMISSION_CHECKS:
                truncated = True
                break
            admission_checks += 1
            compatible = True
            for member_id in cluster:
                if member_checks >= MAX_CLUSTER_MEMBER_CHECKS:
                    truncated = True
                    compatible = False
                    break
                member_checks += 1
                if not _can_cluster(
                    candidate,
                    candidates_by_id[member_id],
                    intents_by_id,
                    relation_by_pair,
                ):
                    compatible = False
                    break
            if truncated:
                break
            if compatible:
                cluster.append(candidate.candidate_id)
                placed = True
                break
        if truncated:
            candidates_omitted = len(ordered_candidates) - candidate_index
            break
        if not placed:
            clusters.append([candidate.candidate_id])
    output = []
    for members in clusters:
        if len(members) < 2:
            continue
        members = sorted(members)
        member_candidates = [candidates_by_id[item] for item in members]
        first = member_candidates[0]
        relationship_ids = sorted(
            relation_by_pair[frozenset((left, right))].relationship_id
            for left, right in itertools.combinations(members, 2)
        )
        intent_labels = {intents_by_id[item].normalized_label for item in members}
        intent = next(iter(intent_labels)) if len(intent_labels) == 1 else "unknown"
        output.append(
            KeywordClusterV21(
                cluster_id=_stable_id("CLUSTER-", *members),
                candidate_ids=members,
                normalized_terms=sorted(
                    {item.normalized_term for item in member_candidates}
                ),
                intent=intent,
                scope_market_id=first.market_id,
                scope_language_code=first.language_code,
                relationship_ids=relationship_ids,
                rationale=(
                    "Every member is pairwise linked by trusted exact-duplicate or verified-alias evidence with compatible intent and scope."
                ),
            )
        )
    return {
        "clusters": sorted(output, key=lambda item: item.cluster_id),
        "admission_checks": admission_checks,
        "member_checks": member_checks,
        "candidates_omitted": candidates_omitted,
        "cluster_size_limit_reached": cluster_size_limit_reached,
        "cluster_size_membership_checks_omitted": (
            cluster_size_membership_checks_omitted
        ),
        "truncated": truncated,
    }


def _can_cluster(candidate, member, intents_by_id, relation_by_pair):
    if (
        candidate.market_id != member.market_id
        or candidate.language_code != member.language_code
    ):
        return False
    left_intent = intents_by_id[candidate.candidate_id]
    right_intent = intents_by_id[member.candidate_id]
    if (
        left_intent.normalized_label in {"mixed", "unknown"}
        or right_intent.normalized_label in {"mixed", "unknown"}
        or left_intent.normalized_label != right_intent.normalized_label
        or left_intent.status == "conflicting_evidence"
        or right_intent.status == "conflicting_evidence"
    ):
        return False
    relation = relation_by_pair.get(
        frozenset((candidate.candidate_id, member.candidate_id))
    )
    return bool(
        relation
        and relation.equivalent_for_clustering
        and relation.relationship in _EQUIVALENT_RELATIONSHIPS
        and relation.intent_compatible == "compatible"
        and relation.scope_compatible == "compatible"
    )


def _page_mappings(source_response, records_by_id):
    return _page_mappings_with_metrics(source_response, records_by_id)["mappings"]


def _page_mappings_with_metrics(source_response, records_by_id):
    mappings = []
    reference_checks = 0
    records_by_page: dict[str, list] = defaultdict(list)
    for record in source_response.evidence_records:
        if record.ownership == "first_party" and record.canonical_page_url is not None:
            records_by_page[record.canonical_page_url].append(record)
    evidence_by_page = {}
    for page, page_records in records_by_page.items():
        page_purpose, page_purpose_truncated = _bounded_references(
            record.evidence_id
            for record in page_records
            if record.source_type in {"m6_content_finding", "m6_integrated_evidence"}
        )
        content, content_truncated = _bounded_references(
            record.evidence_id
            for record in page_records
            if record.source_type
            in {
                "m5_keyword_candidate",
                "m6_content_finding",
                "m6_integrated_evidence",
            }
        )
        reference_checks += len(page_records) * 3
        anchor_evidence_ids = []
        for record in page_records:
            for item in record.field_provenance:
                reference_checks += 1
                if "anchor" in item.field_name.casefold():
                    anchor_evidence_ids.append(record.evidence_id)
                    break
        anchor_refs, anchor_truncated = _bounded_references(anchor_evidence_ids)
        evidence_by_page[page] = (
            page_purpose,
            page_purpose_truncated,
            content,
            content_truncated,
            anchor_refs,
            anchor_truncated,
        )
    opportunities = []
    for candidate in source_response.keyword_topic_candidates:
        source_record = records_by_id.get(candidate.evidence_ids[0])
        if source_record is None or source_record.ownership != "first_party":
            continue
        existing = {item.page_url: item for item in candidate.m5_page_mappings}
        for page in sorted(set(candidate.associated_page_urls) | set(existing)):
            opportunities.append((candidate, page, existing.get(page)))

    for candidate, page, prior in opportunities[:MAX_PAGE_MAPPINGS]:
        (
            page_purpose,
            page_purpose_truncated,
            content,
            content_truncated,
            anchor_refs,
            anchor_truncated,
        ) = evidence_by_page.get(
            page,
            ([], False, [], False, [], False),
        )
        if (source_response.market_scopes and candidate.market_id is None) or (
            source_response.requested_language_scopes
            and candidate.language_code is None
        ):
            market_language = "unknown"
        elif candidate.market_id is not None and candidate.language_code is not None:
            market_language = "compatible"
        elif candidate.market_id is not None or candidate.language_code is not None:
            market_language = "unknown"
        else:
            market_language = "unsegmented"
        if prior is None:
            role = "unassigned"
            mapping_status = "unavailable"
            score = None
            m5_intent = "not_assessed"
            confidence = "low" if page_purpose or content else "insufficient"
        else:
            role = (
                "primary"
                if prior.candidate_role == "primary"
                else "supporting"
                if prior.mapping_status == "candidate"
                else "unassigned"
            )
            mapping_status = prior.mapping_status
            score = prior.relevance_score
            m5_intent = prior.intent_compatibility
            confidence = _mapping_confidence(prior.evidence_sufficiency)
        limitations = [
            "The legacy M5 mapping is preserved as a candidate, not replaced.",
            "No ranking, cannibalization, geographic targeting, or market performance is asserted.",
        ]
        if page_purpose_truncated or content_truncated or anchor_truncated:
            limitations.append(
                f"Page evidence references are limited to {MAX_EVIDENCE_REFERENCES} deterministic entries per field."
            )
        if market_language == "unknown":
            limitations.append(
                "Market/language compatibility is unknown because legacy evidence is unsegmented."
            )
        mappings.append(
            PageMappingIntelligenceV21(
                mapping_id=_stable_id("MAP-", candidate.candidate_id, page),
                candidate_id=candidate.candidate_id,
                term=candidate.term,
                canonical_target_page=page,
                role=role,
                existing_m5_mapping_status=mapping_status,
                existing_m5_relevance_score=score,
                existing_m5_intent_compatibility=m5_intent,
                page_purpose_evidence=page_purpose,
                content_evidence=content,
                anchor_evidence=anchor_refs,
                market_language_compatibility=market_language,
                confidence=confidence,
                recommendation=(
                    "Human review: confirm that this page's documented purpose and content support the keyword."
                ),
                limitations=limitations,
            )
        )
    return {
        "mappings": sorted(
            mappings,
            key=lambda item: (item.candidate_id, item.canonical_target_page),
        ),
        "possible": len(opportunities),
        "completed": len(mappings),
        "reference_checks": reference_checks,
        "truncated": len(opportunities) > MAX_PAGE_MAPPINGS,
    }


def _verified_alias_references(left_terms, right_terms, alias_index):
    term_pairs = {
        tuple(sorted((left_term, right_term)))
        for left_term in left_terms
        for right_term in right_terms
    }
    references = set()
    reference_candidates_inspected = 0
    references_truncated = False
    for term_pair in term_pairs:
        pair_references, total_references = alias_index.get(term_pair, ((), 0))
        references.update(pair_references)
        reference_candidates_inspected += len(pair_references)
        references_truncated = references_truncated or (
            total_references > len(pair_references)
        )
    return (
        sorted(references),
        len(term_pairs),
        reference_candidates_inspected,
        references_truncated,
    )


def _alias_statement_matches(text, left_terms, right_terms):
    statement = _alias_statement_terms(text)
    if statement is None:
        return False
    left_statement, right_statement = statement
    return (left_statement in left_terms and right_statement in right_terms) or (
        left_statement in right_terms and right_statement in left_terms
    )


def _alias_statement_terms(text):
    cue = _ALIAS_CUE_RE.search(text)
    if cue is None:
        return None
    left_statement = _normalize_term(text[: cue.start()]).strip(
        " \t\r\n.,;:!?()[]{}\"'"
    )
    left_statement = re.sub(r"\s+(?:is|are|means)$", "", left_statement)
    right_statement = _normalize_term(text[cue.end() :]).strip(" \t\r\n.,;:!?()[]{}\"'")
    if not left_statement or not right_statement:
        return None
    return left_statement, right_statement


def _alias_text_values(record):
    yield record.observation
    for item in record.field_provenance:
        if item.verification_status not in {
            "verified_crawl",
            "independently_verified",
        }:
            continue
        yield (
            item.observed_value.partition(": ")[2]
            if item.source_module == "M5" and item.field_name == "keyword"
            else item.observed_value
        )


def _page_context_references(pages, page_context_by_url):
    return sorted(
        {
            evidence_id
            for page in pages
            for evidence_id in page_context_by_url.get(page, [])
        }
    )


def _scope_compatibility(source_response, left, right):
    if left.market_id is not None and right.market_id is not None:
        if left.market_id != right.market_id:
            return "different"
    elif source_response.market_scopes:
        return "unknown"
    if left.language_code is not None and right.language_code is not None:
        if left.language_code != right.language_code:
            return "different"
    elif source_response.requested_language_scopes:
        return "unknown"
    if (
        left.market_id is not None
        and right.market_id is not None
        and left.language_code is not None
        and right.language_code is not None
    ):
        return "compatible"
    if (
        not source_response.market_scopes
        and not source_response.requested_language_scopes
    ):
        return "compatible"
    return "unknown"


def _intent_compatibility(left, right):
    if left in {"mixed", "unknown"} or right in {"mixed", "unknown"}:
        return "unknown"
    return "compatible" if left == right else "different"


def _mapping_confidence(value: IntentConfidence) -> MappingConfidence:
    mapping: dict[IntentConfidence, MappingConfidence] = {
        "high": "high",
        "medium": "medium",
        "low": "low",
        "insufficient": "insufficient",
    }
    return mapping[value]


def _tokens(value):
    return _tokens_from_normalized(_normalize_term(value))


def _tokens_from_normalized(value):
    return frozenset(
        token
        for token in _TOKEN_RE.findall(value)
        if token not in _GENERIC_TOKENS and len(token) > 1
    )


def _normalize_term(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _contains_term(text, term):
    if not term:
        return False
    pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
    return re.search(pattern, _normalize_term(text), re.UNICODE) is not None


def _stable_id(prefix, *values):
    payload = "\x1f".join(values).encode("utf-8")
    return f"{prefix}{hashlib.sha256(payload).hexdigest()[:16]}"


def _bounded_references(values):
    references = sorted(set(values))
    return (
        references[:MAX_EVIDENCE_REFERENCES],
        len(references) > MAX_EVIDENCE_REFERENCES,
    )


def labeled_evaluation_metrics():
    """Return fixed-fixture precision and recall for safe cluster admissions."""
    examples = [
        ("tree care", "tree care", False, "compatible", "compatible", True),
        ("arborist care", "tree care", True, "compatible", "compatible", True),
        ("tree pruning", "tree pruning cost", False, "compatible", "compatible", False),
        ("tree service", "service tree", False, "compatible", "compatible", False),
        ("jaguar", "jaguar car repair", False, "compatible", "compatible", False),
        ("oak pruning", "oak disease", False, "compatible", "compatible", False),
        ("tree removal", "tree planting", False, "compatible", "compatible", False),
        ("plant", "plant", False, "compatible", "compatible", True),
        ("tree care", "tree care", False, "different", "compatible", False),
        ("arborist care", "tree care", True, "different", "compatible", False),
        ("tree care", "tree care", False, "compatible", "unknown", False),
        ("tree removal", "home pruning", False, "unknown", "compatible", False),
    ]
    true_positive = false_positive = false_negative = correct = 0
    for left, right, alias, intent, scope, expected_clusterable in examples:
        _, _, _, predicted_clusterable = _classify_pair(
            _normalize_term(left),
            _normalize_term(right),
            _tokens(left),
            _tokens(right),
            False,
            alias,
            intent,
            scope,
        )
        correct += int(predicted_clusterable == expected_clusterable)
        true_positive += int(predicted_clusterable and expected_clusterable)
        false_positive += int(predicted_clusterable and not expected_clusterable)
        false_negative += int(not predicted_clusterable and expected_clusterable)
    precision = (
        true_positive / (true_positive + false_positive)
        if true_positive + false_positive
        else 0.0
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if true_positive + false_negative
        else 0.0
    )
    return {
        "fixture_count": len(examples),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": precision,
        "recall": recall,
        "accuracy": correct / len(examples),
        "dataset": [
            {
                "left": left,
                "right": right,
                "alias_evidence_present": alias,
                "intent_compatibility": intent,
                "scope_compatibility": scope,
                "expected_clusterable": expected,
                "predicted_relationship": _classify_pair(
                    _normalize_term(left),
                    _normalize_term(right),
                    _tokens(left),
                    _tokens(right),
                    False,
                    alias,
                    intent,
                    scope,
                )[0],
                "predicted_clusterable": _classify_pair(
                    _normalize_term(left),
                    _normalize_term(right),
                    _tokens(left),
                    _tokens(right),
                    False,
                    alias,
                    intent,
                    scope,
                )[3],
            }
            for left, right, alias, intent, scope, expected in examples
        ],
    }
