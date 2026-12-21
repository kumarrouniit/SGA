import hashlib
import itertools
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.intelligence import analyze_keyword_research_v22
from sga.keyword_research_v2.intelligence_schemas import (
    KeywordResearchV22Response,
    PageMappingIntelligenceV21,
)
from sga.keyword_research_v2.schemas import (
    KeywordEvidenceRecord,
    KeywordResearchV2Request,
)
from sga.keyword_research_v2.topic_intelligence_schemas import (
    MAX_COMPETITOR_SOURCE_RECORDS,
    MAX_M103_AGGREGATE_EVIDENCE_ITEMS,
    MAX_M103_AGGREGATE_EVIDENCE_REFERENCES,
    MAX_M103_FINDINGS,
    MAX_M103_RESPONSE_BYTES,
    MAX_PAGE_KEYWORD_COMPARISONS,
    MAX_TOPIC_MATCH_CHECKS,
    MAX_TOPIC_SOURCE_RECORDS,
    Confidence,
    HumanReviewRecommendationV23,
    KeywordPageEvidenceV23,
    KeywordResearchResourceLimitError,
    KeywordResearchV23Response,
    PageOverlapFindingV23,
    RecommendationKindV23,
    ResourceAssessmentV23,
    ResourceLimitErrorV23,
    TopicGapFindingV23,
    _count_evidence_reference_strings,
)

IntentCompatibilityV23 = Literal["compatible", "different", "unknown"]
ScopeCompatibilityV23 = Literal[
    "compatible",
    "different",
    "unknown",
    "unsegmented",
]

_V23_ANALYSIS_LOCK = threading.Lock()


def _resource_limit_error(
    resource: Literal[
        "serialized_response_bytes",
        "aggregate_evidence_items",
        "aggregate_evidence_references",
        "concurrent_jobs",
    ],
    *,
    limit: int,
    observed: int,
) -> KeywordResearchResourceLimitError:
    details = ResourceLimitErrorV23(
        resource=resource,
        limit=limit,
        observed=observed,
    )
    return KeywordResearchResourceLimitError(details)


def _enforce_serialized_response_size(value: str | bytes) -> int:
    encoded = value if isinstance(value, bytes) else value.encode("utf-8")
    byte_count = len(encoded)
    if byte_count > MAX_M103_RESPONSE_BYTES:
        raise _resource_limit_error(
            "serialized_response_bytes",
            limit=MAX_M103_RESPONSE_BYTES,
            observed=byte_count,
        )
    return byte_count


_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "for",
        "in",
        "near",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
    }
)
_KNOWN_INTENTS = frozenset(
    {
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "local",
        "transactional",
    }
)


@dataclass(frozen=True)
class _TopicInput:
    topic: str
    topic_kind: Literal[
        "service_topic",
        "supporting_concept",
        "entity_relationship",
        "competitor_topic",
    ]
    status: Literal[
        "candidate_gap",
        "insufficient_evidence",
        "observed_coverage",
        "not_assessed",
    ]
    affected_pages: list[str]
    source_modules: list[Literal["M5", "M6", "M7"]]
    source_audit_ids: list[str]
    first_party_evidence_references: list[str]
    competitor_evidence_references: list[str]
    confidence: Confidence
    rationale: str
    scope_statement: str


@dataclass(frozen=True)
class _PageOverlapAssessment:
    findings: list[PageOverlapFindingV23]
    page_pairs_possible: int
    page_pairs_eligible: int
    page_pairs_completed: int
    page_pairs_partially_assessed: int
    page_pairs_untouched: int
    comparisons_possible: int
    comparisons_completed: int


def analyze_keyword_research_v23(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV23Response:
    """Build offline page-overlap and topic-gap intelligence from trusted audits."""
    if not _V23_ANALYSIS_LOCK.acquire(blocking=False):
        raise _resource_limit_error("concurrent_jobs", limit=1, observed=2)
    try:
        response = _analyze_keyword_research_v23(
            request,
            m5=m5,
            m6=m6,
            m7=m7,
            m7_request=m7_request,
        )
        _enforce_serialized_response_size(response.model_dump_json())
        return response
    finally:
        _V23_ANALYSIS_LOCK.release()


def _analyze_keyword_research_v23(
    request: KeywordResearchV2Request,
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7: CompetitorAuditResponse | None,
    m7_request: CompetitorAuditRequest | None,
) -> KeywordResearchV23Response:
    foundation = analyze_keyword_research_v22(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    return _build_v23(
        request,
        foundation,
        m5=m5,
        m6=m6,
        m7=m7,
    )


def validate_keyword_research_v23_response(
    value: KeywordResearchV23Response | dict[str, object] | str | bytes,
    *,
    request: KeywordResearchV2Request,
    m5: KeywordAuditResponse | None = None,
    m6: AdvancedContentAuditResponse | None = None,
    m7: CompetitorAuditResponse | None = None,
    m7_request: CompetitorAuditRequest | None = None,
) -> KeywordResearchV23Response:
    """Recompute a serialized v2.3 result against separately supplied sources."""
    if isinstance(value, (str, bytes)):
        _enforce_serialized_response_size(value)
        response = KeywordResearchV23Response.model_validate_json(value)
    elif isinstance(value, KeywordResearchV23Response):
        response = KeywordResearchV23Response.model_validate(
            value.model_dump(mode="python")
        )
    else:
        response = KeywordResearchV23Response.model_validate(value)
    _enforce_serialized_response_size(response.model_dump_json())
    expected = analyze_keyword_research_v23(
        request,
        m5=m5,
        m6=m6,
        m7=m7,
        m7_request=m7_request,
    )
    if response.model_dump(mode="python") != expected.model_dump(mode="python"):
        raise ValueError("keyword v2.3 response does not match trusted source inputs")
    return response


def _build_v23(
    request: KeywordResearchV2Request,
    foundation: KeywordResearchV22Response,
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7: CompetitorAuditResponse | None,
) -> KeywordResearchV23Response:
    records = {
        item.evidence_id: item for item in foundation.source_response.evidence_records
    }
    mappings = {
        (item.candidate_id, item.canonical_target_page): item
        for item in foundation.page_mappings
    }
    cluster_by_candidate = {
        candidate_id: cluster.cluster_id
        for cluster in foundation.keyword_clusters
        for candidate_id in cluster.candidate_ids
    }
    assignments_by_page = _page_assignments(
        foundation,
        mappings,
        cluster_by_candidate,
    )
    page_overlap = _page_overlap_findings(
        request,
        assignments_by_page,
        records,
    )
    page_findings = page_overlap.findings
    (
        gap_findings,
        topic_source_records_possible,
        topic_source_records_inspected,
        (
            topic_match_checks_possible,
            topic_match_checks_completed,
        ),
        competitor_records_possible,
        competitor_records_inspected,
    ) = _topic_gap_findings(
        request,
        foundation,
        records,
        m5=m5,
        m6=m6,
        m7=m7,
    )

    all_findings = sorted(
        [*page_findings, *gap_findings],
        key=lambda item: item.finding_id,
    )
    findings_possible = len(all_findings)
    budget_candidates = all_findings[:MAX_M103_FINDINGS]
    candidate_page_findings = [
        item for item in budget_candidates if isinstance(item, PageOverlapFindingV23)
    ]
    candidate_gap_findings = [
        item for item in budget_candidates if isinstance(item, TopicGapFindingV23)
    ]
    candidate_recommendations = _recommendations(
        candidate_page_findings,
        candidate_gap_findings,
    )
    recommendations_by_id = {
        item.recommendation_id: item for item in candidate_recommendations
    }
    foundation_evidence_items = len(foundation.source_response.evidence_records)
    foundation_evidence_references = _count_evidence_reference_strings(foundation)
    if foundation_evidence_items > MAX_M103_AGGREGATE_EVIDENCE_ITEMS:
        raise _resource_limit_error(
            "aggregate_evidence_items",
            limit=MAX_M103_AGGREGATE_EVIDENCE_ITEMS,
            observed=foundation_evidence_items,
        )
    if foundation_evidence_references > MAX_M103_AGGREGATE_EVIDENCE_REFERENCES:
        raise _resource_limit_error(
            "aggregate_evidence_references",
            limit=MAX_M103_AGGREGATE_EVIDENCE_REFERENCES,
            observed=foundation_evidence_references,
        )

    aggregate_evidence_items_possible = foundation_evidence_items + sum(
        item.keyword_evidence_items_observed for item in candidate_page_findings
    )
    aggregate_evidence_references_possible = foundation_evidence_references + sum(
        _count_evidence_reference_strings(finding)
        + _count_evidence_reference_strings(
            recommendations_by_id[finding.recommendation_id]
        )
        for finding in budget_candidates
    )
    selected_findings = []
    recommendations = []
    aggregate_evidence_items_emitted = foundation_evidence_items
    aggregate_evidence_references_emitted = foundation_evidence_references
    for finding in budget_candidates:
        recommendation = recommendations_by_id[finding.recommendation_id]
        evidence_item_count = (
            len(finding.keyword_evidence)
            if isinstance(finding, PageOverlapFindingV23)
            else 0
        )
        evidence_reference_count = _count_evidence_reference_strings(
            finding
        ) + _count_evidence_reference_strings(recommendation)
        if (
            aggregate_evidence_items_emitted + evidence_item_count
            > MAX_M103_AGGREGATE_EVIDENCE_ITEMS
            or aggregate_evidence_references_emitted + evidence_reference_count
            > MAX_M103_AGGREGATE_EVIDENCE_REFERENCES
        ):
            continue
        selected_findings.append(finding)
        recommendations.append(recommendation)
        aggregate_evidence_items_emitted += evidence_item_count
        aggregate_evidence_references_emitted += evidence_reference_count

    findings_omitted = findings_possible - len(selected_findings)
    aggregate_evidence_items_omitted = (
        aggregate_evidence_items_possible - aggregate_evidence_items_emitted
    )
    aggregate_evidence_references_omitted = (
        aggregate_evidence_references_possible - aggregate_evidence_references_emitted
    )
    selected_page_ids = {
        item.finding_id
        for item in selected_findings
        if isinstance(item, PageOverlapFindingV23)
    }
    selected_gap_ids = {
        item.finding_id
        for item in selected_findings
        if isinstance(item, TopicGapFindingV23)
    }

    selected_page_findings = [
        item for item in page_findings if item.finding_id in selected_page_ids
    ]
    selected_gap_findings = [
        item for item in gap_findings if item.finding_id in selected_gap_ids
    ]

    page_pairs_unevaluated = (
        page_overlap.page_pairs_partially_assessed + page_overlap.page_pairs_untouched
    )
    page_keyword_comparisons_unevaluated = (
        page_overlap.comparisons_possible - page_overlap.comparisons_completed
    )
    topic_source_records_omitted = (
        topic_source_records_possible - topic_source_records_inspected
    )
    topic_match_checks_unevaluated = (
        topic_match_checks_possible - topic_match_checks_completed
    )
    competitor_records_omitted = (
        competitor_records_possible - competitor_records_inspected
    )
    topic_evidence_truncated = topic_source_records_omitted > 0
    competitor_evidence_truncated = competitor_records_omitted > 0
    page_pair_truncated = page_pairs_unevaluated > 0
    page_keyword_truncated = page_keyword_comparisons_unevaluated > 0
    finding_output_truncated = findings_omitted > 0
    recommendation_omitted = max(0, findings_possible - len(recommendations))
    keyword_evidence_items_observed = sum(
        item.keyword_evidence_items_observed for item in selected_page_findings
    )
    keyword_evidence_items_emitted = sum(
        len(item.keyword_evidence) for item in selected_page_findings
    )
    keyword_evidence_items_omitted = sum(
        item.keyword_evidence_items_omitted for item in selected_page_findings
    )
    keyword_evidence_truncated = keyword_evidence_items_omitted > 0
    m10_relationship_truncated = (
        foundation.resource_assessment.relationship_comparisons_unevaluated > 0
        or foundation.resource_assessment.alias_analysis_truncated
    )
    truncated = any(
        (
            page_pair_truncated,
            page_keyword_truncated,
            keyword_evidence_truncated,
            topic_evidence_truncated,
            topic_match_checks_unevaluated > 0,
            competitor_evidence_truncated,
            finding_output_truncated,
            recommendation_omitted > 0,
            m10_relationship_truncated,
            aggregate_evidence_items_omitted > 0,
            aggregate_evidence_references_omitted > 0,
        )
    )
    evidence_limited = (
        foundation.resource_assessment.assessment_completeness
        in {"evidence_limited", "evidence_limited_and_truncated"}
        or bool(foundation.source_response.abstentions)
        or any(
            summary.status in {"partial", "unavailable", "not_supplied"}
            for summary in foundation.source_response.existing_audit_summaries
        )
    )
    completeness = _assessment_completeness(truncated, evidence_limited)
    aggregate_limitations = (
        [
            "Complete findings and their recommendations were omitted together when an aggregate evidence budget was reached; retained findings keep their supporting evidence."
        ]
        if aggregate_evidence_items_omitted > 0
        or aggregate_evidence_references_omitted > 0
        else []
    )
    resource = ResourceAssessmentV23(
        page_pairs_possible=page_overlap.page_pairs_possible,
        page_pairs_eligible=page_overlap.page_pairs_eligible,
        page_pairs_completed=page_overlap.page_pairs_completed,
        page_pairs_partially_assessed=page_overlap.page_pairs_partially_assessed,
        page_pairs_untouched=page_overlap.page_pairs_untouched,
        page_pairs_unevaluated=page_pairs_unevaluated,
        page_keyword_comparisons_possible=page_overlap.comparisons_possible,
        page_keyword_comparisons_completed=page_overlap.comparisons_completed,
        page_keyword_comparisons_unevaluated=page_keyword_comparisons_unevaluated,
        keyword_evidence_items_observed=keyword_evidence_items_observed,
        keyword_evidence_items_emitted=keyword_evidence_items_emitted,
        keyword_evidence_items_omitted=keyword_evidence_items_omitted,
        aggregate_evidence_items_possible=aggregate_evidence_items_possible,
        aggregate_evidence_items_emitted=aggregate_evidence_items_emitted,
        aggregate_evidence_items_omitted=aggregate_evidence_items_omitted,
        aggregate_evidence_references_possible=(aggregate_evidence_references_possible),
        aggregate_evidence_references_emitted=(aggregate_evidence_references_emitted),
        aggregate_evidence_references_omitted=(aggregate_evidence_references_omitted),
        topic_source_records_possible=topic_source_records_possible,
        topic_source_records_inspected=topic_source_records_inspected,
        topic_source_records_omitted=topic_source_records_omitted,
        topic_match_checks_possible=topic_match_checks_possible,
        topic_match_checks_completed=topic_match_checks_completed,
        topic_match_checks_unevaluated=topic_match_checks_unevaluated,
        competitor_records_possible=competitor_records_possible,
        competitor_records_inspected=competitor_records_inspected,
        competitor_records_omitted=competitor_records_omitted,
        findings_omitted=findings_omitted,
        findings_possible=findings_possible,
        recommendations_omitted=recommendation_omitted,
        generated_output_items=(
            len(selected_page_findings)
            + len(selected_gap_findings)
            + len(recommendations)
        ),
        page_pair_truncated=page_pair_truncated,
        page_keyword_comparisons_truncated=page_keyword_truncated,
        keyword_evidence_truncated=keyword_evidence_truncated,
        topic_evidence_truncated=topic_evidence_truncated,
        competitor_evidence_truncated=competitor_evidence_truncated,
        finding_output_truncated=finding_output_truncated,
        m10_relationship_evidence_truncated=m10_relationship_truncated,
        assessment_completeness=completeness,
    )
    return KeywordResearchV23Response(
        foundation=foundation,
        page_overlap_findings=selected_page_findings,
        topic_gap_findings=selected_gap_findings,
        recommendations=recommendations,
        resource_assessment=resource,
        limitations=[
            "Shared keyword and page-mapping evidence is not proof of Google ranking cannibalization.",
            "M10.1 does not ingest validated query/page ranking-performance evidence; ranking conflicts remain unavailable.",
            "M5 intent labels are supplied classifications and are not verified SERP intent.",
            "Page-purpose similarity is not inferred from shared keywords, headings, or content token overlap.",
            "M5/M6 topic assessments are candidates limited to their supplied page and audit scope.",
            "Competitor evidence remains competitor-owned and is not a first-party or ranking opportunity claim.",
            "Absence from incomplete, unregistered, or unevaluated evidence is not treated as absence from the website.",
            "Recommendations are deterministic review candidates; no pages, reports, or site settings are changed.",
            "Deterministic count limits bound work; no universal wall-clock or process-memory guarantee is claimed.",
        ]
        + aggregate_limitations,
    )


def _page_assignments(
    foundation: KeywordResearchV22Response,
    mappings: dict[tuple[str, str], PageMappingIntelligenceV21],
    cluster_by_candidate: dict[str, str],
) -> dict[str, list[KeywordPageEvidenceV23]]:
    assignments: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
    for candidate in foundation.source_response.keyword_topic_candidates:
        pages = sorted(
            set(candidate.associated_page_urls)
            | {item.page_url for item in candidate.m5_page_mappings}
        )
        for page in pages:
            mapping = mappings.get((candidate.candidate_id, page))
            if mapping is None:
                continue
            assignments[page].append(
                KeywordPageEvidenceV23(
                    candidate_id=candidate.candidate_id,
                    page_url=page,
                    term=candidate.term,
                    normalized_term=candidate.normalized_term,
                    intent=candidate.source_intent.normalized_label,
                    page_role=mapping.role,
                    market_id=candidate.market_id,
                    language_code=candidate.language_code,
                    mapping_id=mapping.mapping_id,
                    cluster_id=cluster_by_candidate.get(candidate.candidate_id),
                    evidence_references=candidate.evidence_ids,
                )
            )
    return {
        page: sorted(
            {
                (
                    item.candidate_id,
                    item.mapping_id,
                    item.page_url,
                ): item
                for item in items
            }.values(),
            key=lambda item: (
                item.normalized_term,
                item.candidate_id,
                item.page_role,
            ),
        )
        for page, items in assignments.items()
    }


def _page_overlap_findings(
    request: KeywordResearchV2Request,
    assignments_by_page: dict[str, list[KeywordPageEvidenceV23]],
    records: dict[str, KeywordEvidenceRecord],
) -> _PageOverlapAssessment:
    pages = sorted(request.authorized_target_pages)
    pairs = list(itertools.combinations(pages, 2))
    term_indexes: dict[str, dict[str, list[KeywordPageEvidenceV23]]] = {}
    cluster_indexes: dict[str, dict[str, list[KeywordPageEvidenceV23]]] = {}
    for page in pages:
        term_index: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
        cluster_index: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
        for item in assignments_by_page.get(page, []):
            term_index[item.normalized_term].append(item)
            if item.cluster_id is not None:
                cluster_index[item.cluster_id].append(item)
        term_indexes[page] = term_index
        cluster_indexes[page] = cluster_index

    comparisons_by_pair = {
        pair: _indexed_pair_comparison_count(
            term_indexes[pair[0]],
            term_indexes[pair[1]],
            cluster_indexes[pair[0]],
            cluster_indexes[pair[1]],
        )
        for pair in pairs
    }
    eligible_pairs = [pair for pair in pairs if comparisons_by_pair[pair] > 0]
    comparisons_possible = sum(comparisons_by_pair.values())
    matched_by_pair: dict[
        tuple[str, str],
        dict[tuple[str, str], list[KeywordPageEvidenceV23]],
    ] = {pair: defaultdict(list) for pair in eligible_pairs}
    comparisons_completed_by_pair = dict.fromkeys(eligible_pairs, 0)
    iterators = {
        pair: _iter_indexed_pair_matches(
            term_indexes[pair[0]],
            term_indexes[pair[1]],
            cluster_indexes[pair[0]],
            cluster_indexes[pair[1]],
        )
        for pair in eligible_pairs
    }
    comparisons_completed = 0
    active_pairs = set(eligible_pairs)
    fair_pair_order = sorted(
        eligible_pairs,
        key=lambda pair: hashlib.sha256(
            f"{request.audit_id}\x1f{pair[0]}\x1f{pair[1]}".encode()
        ).digest(),
    )
    while comparisons_completed < MAX_PAGE_KEYWORD_COMPARISONS and active_pairs:
        for pair in fair_pair_order:
            if pair not in active_pairs:
                continue
            try:
                relation_key, left_item, right_item = next(iterators[pair])
            except StopIteration:
                active_pairs.remove(pair)
                continue
            matched_by_pair[pair][relation_key].extend((left_item, right_item))
            comparisons_completed_by_pair[pair] += 1
            comparisons_completed += 1
            if comparisons_completed >= MAX_PAGE_KEYWORD_COMPARISONS:
                break

    findings: list[PageOverlapFindingV23] = []
    for left_page, right_page in pairs:
        pair = (left_page, right_page)
        matched = matched_by_pair.get(pair)
        if not matched:
            continue
        evidence = _dedupe_keyword_evidence(
            item for group in matched.values() for item in group
        )
        intent = _intent_compatibility(item.intent for item in evidence)
        scope = _combined_scope_compatibility(
            evidence,
            request,
        )
        classification = _classify_page_overlap(evidence, intent, scope)
        supporting_relationship_observed = _has_role_pair(
            evidence,
            "primary",
            "supporting",
        )
        bounded_evidence = _bounded_pair_evidence(
            evidence,
            100,
            classification=classification,
            supporting_relationship_observed=supporting_relationship_observed,
        )
        pair_comparisons_possible = comparisons_by_pair[pair]
        pair_comparisons_completed = comparisons_completed_by_pair[pair]
        analysis_status = (
            "complete"
            if pair_comparisons_completed == pair_comparisons_possible
            else "partial"
        )
        references = sorted(
            {
                evidence_id
                for item in evidence
                for evidence_id in item.evidence_references
            }
        )
        period = _observation_period(references, records)
        recommendation_kind = (
            "obtain_search_performance_evidence"
            if classification == "potential_cannibalization_candidate"
            else "keep_pages_separate"
            if classification == "legitimate_supporting_relationship"
            else "clarify_page_purpose"
            if classification == "shared_keyword_overlap"
            else "no_action_insufficient_evidence"
        )
        finding_id = _stable_id(
            "M103-PAGE-",
            left_page,
            right_page,
            *[f"{kind}:{term}" for kind, term in sorted(matched)],
        )
        recommendation_id = _stable_id("M103-REC-", finding_id, recommendation_kind)
        rationale = _page_overlap_rationale(classification, intent, scope)
        findings.append(
            PageOverlapFindingV23(
                finding_id=finding_id,
                page_urls=[left_page, right_page],
                classification=classification,
                keyword_evidence=bounded_evidence,
                supporting_relationship_observed=supporting_relationship_observed,
                keyword_comparisons_completed=pair_comparisons_completed,
                keyword_comparisons_possible=pair_comparisons_possible,
                keyword_evidence_items_observed=len(evidence),
                keyword_evidence_items_omitted=len(evidence) - len(bounded_evidence),
                analysis_status=analysis_status,
                intent_compatibility=intent,
                scope_compatibility=scope,
                market_id=_shared_scope_value(evidence, "market_id", scope),
                language_code=_shared_scope_value(evidence, "language_code", scope),
                page_purpose_similarity="not_assessed",
                page_purpose_evidence_references=[],
                performance_conflict_status="unavailable",
                observation_start=period[0],
                observation_end=period[1],
                evidence_references=references[:200],
                confidence=(
                    "low"
                    if classification
                    in {
                        "potential_cannibalization_candidate",
                        "legitimate_supporting_relationship",
                        "shared_keyword_overlap",
                    }
                    else "insufficient"
                ),
                rationale=rationale,
                limitations=[
                    "M5 keyword/page associations and mapping roles are candidate evidence, not observed Google rankings.",
                    "No query-to-page performance series, positions, clicks, or traffic were validated by M10.1.",
                    "Identical or overlapping headings and content were not treated as proof of cannibalization.",
                    "Page-purpose similarity remains unassessed without page-purpose evidence in the adapted registry.",
                    "Intent is supplied M5 intent, not independently verified search-result intent.",
                ]
                + (
                    [
                        "This page pair was only partially assessed under the shared comparison budget; unexamined assignments may change the overall assessment."
                    ]
                    if analysis_status == "partial"
                    else []
                ),
                recommendation_id=recommendation_id,
            )
        )
    return _PageOverlapAssessment(
        findings=sorted(findings, key=lambda item: item.finding_id),
        page_pairs_possible=len(pairs),
        page_pairs_eligible=len(eligible_pairs),
        page_pairs_completed=(
            len(pairs)
            - len(eligible_pairs)
            + sum(
                comparisons_completed_by_pair[pair] == comparisons_by_pair[pair]
                for pair in eligible_pairs
            )
        ),
        page_pairs_partially_assessed=sum(
            0 < comparisons_completed_by_pair[pair] < comparisons_by_pair[pair]
            for pair in eligible_pairs
        ),
        page_pairs_untouched=sum(
            comparisons_completed_by_pair[pair] == 0 for pair in eligible_pairs
        ),
        comparisons_possible=comparisons_possible,
        comparisons_completed=comparisons_completed,
    )


def _indexed_pair_comparison_count(
    left_terms: dict[str, list[KeywordPageEvidenceV23]],
    right_terms: dict[str, list[KeywordPageEvidenceV23]],
    left_clusters: dict[str, list[KeywordPageEvidenceV23]],
    right_clusters: dict[str, list[KeywordPageEvidenceV23]],
) -> int:
    exact_term_comparisons = sum(
        len(left_terms[term]) * len(right_terms[term])
        for term in left_terms.keys() & right_terms.keys()
    )
    cluster_comparisons = 0
    for cluster_id in left_clusters.keys() & right_clusters.keys():
        left_items = left_clusters[cluster_id]
        right_items = right_clusters[cluster_id]
        left_counts = Counter(item.normalized_term for item in left_items)
        right_counts = Counter(item.normalized_term for item in right_items)
        same_term_comparisons = sum(
            left_counts[term] * right_counts[term]
            for term in left_counts.keys() & right_counts.keys()
        )
        cluster_comparisons += (
            len(left_items) * len(right_items) - same_term_comparisons
        )
    return exact_term_comparisons + cluster_comparisons


def _iter_indexed_pair_matches(
    left_terms: dict[str, list[KeywordPageEvidenceV23]],
    right_terms: dict[str, list[KeywordPageEvidenceV23]],
    left_clusters: dict[str, list[KeywordPageEvidenceV23]],
    right_clusters: dict[str, list[KeywordPageEvidenceV23]],
) -> Iterator[tuple[tuple[str, str], KeywordPageEvidenceV23, KeywordPageEvidenceV23]]:
    for term in sorted(left_terms.keys() & right_terms.keys()):
        for left_item in left_terms[term]:
            for right_item in right_terms[term]:
                yield ("term", term), left_item, right_item
    for cluster_id in sorted(left_clusters.keys() & right_clusters.keys()):
        for left_item in left_clusters[cluster_id]:
            for right_item in right_clusters[cluster_id]:
                if left_item.normalized_term != right_item.normalized_term:
                    yield ("cluster", cluster_id), left_item, right_item


def _topic_gap_findings(
    request: KeywordResearchV2Request,
    foundation: KeywordResearchV22Response,
    records: dict[str, KeywordEvidenceRecord],
    *,
    m5: KeywordAuditResponse | None,
    m6: AdvancedContentAuditResponse | None,
    m7: CompetitorAuditResponse | None,
) -> tuple[
    list[TopicGapFindingV23],
    int,
    int,
    tuple[int, int],
    int,
    int,
]:
    source_response = foundation.source_response
    record_values = sorted(
        source_response.evidence_records,
        key=lambda item: item.evidence_id,
    )
    inspected_records = record_values[:MAX_TOPIC_SOURCE_RECORDS]
    records_by_page: dict[str, list[str]] = defaultdict(list)
    for record in inspected_records:
        if record.ownership == "first_party" and record.canonical_page_url:
            records_by_page[record.canonical_page_url].append(record.evidence_id)
    m5_candidates_by_term = {
        _normalize(candidate.normalized_term): candidate
        for candidate in source_response.keyword_topic_candidates
    }
    topic_inputs: list[_TopicInput] = []
    topic_match_checks_possible = 0

    if m5 is not None:
        for gap in sorted(
            m5.topic_gaps, key=lambda item: (_normalize(item.topic), item.topic)
        ):
            topic_match_checks_possible += 1
            pages = sorted({str(page) for page in gap.page_urls})
            if not set(pages).issubset(request.authorized_target_pages):
                raise ValueError("M5 topic gap references an unauthorized page")
            candidate = m5_candidates_by_term.get(_normalize(gap.topic))
            first_party_refs = (
                sorted(candidate.evidence_ids)
                if candidate is not None
                and set(candidate.associated_page_urls).intersection(pages)
                else []
            )
            status = (
                "not_assessed"
                if gap.status == "not_assessed"
                else "candidate_gap"
                if first_party_refs
                else "insufficient_evidence"
            )
            topic_inputs.append(
                _TopicInput(
                    topic=gap.topic,
                    topic_kind="service_topic",
                    status=status,
                    affected_pages=pages,
                    source_modules=["M5"],
                    source_audit_ids=[m5.audit_id],
                    first_party_evidence_references=first_party_refs,
                    competitor_evidence_references=[],
                    confidence="low" if first_party_refs else "insufficient",
                    rationale="M5 reported a page-scoped topic coverage concern; M10.3 retains it as a candidate and does not assert site-wide omission.",
                    scope_statement="Review whether the supplied M5 topic remains relevant to the page and the verified business offering.",
                )
            )

    if m6 is not None:
        for profile in sorted(m6.profiles, key=lambda item: item.url):
            page = profile.url
            if page not in request.authorized_target_pages:
                raise ValueError("M6 content profile references an unauthorized page")
            profile_topics = [
                *profile.missing_required_topics,
                *profile.covered_required_topics,
            ]
            if any(len(topic) > 200 for topic in profile_topics):
                raise ValueError("M6 topic exceeds the M10.3 topic-size limit")
            for topic in sorted(set(profile.missing_required_topics)):
                topic_match_checks_possible += 1
                first_party_refs = records_by_page.get(page, [])[:100]
                status = (
                    "candidate_gap"
                    if profile.topic_coverage_status == "candidate_gaps"
                    else "insufficient_evidence"
                )
                topic_inputs.append(
                    _TopicInput(
                        topic=topic,
                        topic_kind="supporting_concept",
                        status=status,
                        affected_pages=[page],
                        source_modules=["M6"],
                        source_audit_ids=[m6.audit_id],
                        first_party_evidence_references=first_party_refs,
                        competitor_evidence_references=[],
                        confidence="low"
                        if status == "candidate_gap"
                        else "insufficient",
                        rationale="The M6 profile lists this topic as missing within its supplied page/request scope; this is not proof of website-wide absence.",
                        scope_statement="Have an editor verify the page, intended audience, source evidence, and whether the topic belongs on this page.",
                    )
                )
            if profile.topic_coverage_status == "supported_for_supplied_scope":
                for topic in sorted(set(profile.covered_required_topics)):
                    topic_match_checks_possible += 1
                    refs = records_by_page.get(page, [])[:100]
                    topic_inputs.append(
                        _TopicInput(
                            topic=topic,
                            topic_kind="supporting_concept",
                            status="observed_coverage"
                            if refs
                            else "insufficient_evidence",
                            affected_pages=[page],
                            source_modules=["M6"],
                            source_audit_ids=[m6.audit_id],
                            first_party_evidence_references=refs,
                            competitor_evidence_references=[],
                            confidence="low" if refs else "insufficient",
                            rationale="M6 reports coverage only for this page and its supplied audit scope; the source evidence is not a website-wide inventory.",
                            scope_statement="Verify the cited page content still addresses the required topic.",
                        )
                    )

    competitor_records = sorted(
        (
            record
            for record in source_response.evidence_records
            if record.ownership == "competitor"
            and record.source_type == "m7_competitor_page"
        ),
        key=lambda item: item.evidence_id,
    )
    inspected_competitors = competitor_records[:MAX_COMPETITOR_SOURCE_RECORDS]
    competitor_by_id = {item.evidence_id: item for item in inspected_competitors}
    if m7 is not None:
        if any(len(gap.topic) > 200 for gap in m7.gaps):
            raise ValueError("M7 topic exceeds the M10.3 topic-size limit")
        for gap in sorted(m7.gaps, key=lambda item: (item.finding_id, item.topic)):
            topic_match_checks_possible += 1
            competitor_refs = sorted(set(gap.competitor_evidence_refs))
            first_party_refs = sorted(set(gap.guava_evidence_refs))
            if not {str(page) for page in gap.guava_page_urls}.issubset(
                request.authorized_target_pages
            ):
                raise ValueError("M7 topic gap references an unauthorized page")
            if not set(competitor_refs).issubset(competitor_by_id):
                continue
            if any(
                not competitor_by_id[item].source_identity.startswith(
                    f"M7 {gap.candidate_id}:"
                )
                for item in competitor_refs
            ):
                raise ValueError(
                    "M7 topic gap mixes competitor evidence from another candidate"
                )
            if not set(first_party_refs).issubset(records):
                continue
            if any(
                records[item].ownership != "first_party" for item in first_party_refs
            ):
                raise ValueError(
                    "M7 topic gap first-party evidence has competitor ownership"
                )
            affected_pages = sorted({str(page) for page in gap.guava_page_urls})
            if any(
                records[item].canonical_page_url is not None
                and records[item].canonical_page_url not in affected_pages
                for item in first_party_refs
            ):
                raise ValueError(
                    "M7 topic gap first-party evidence is scoped to another page"
                )
            first_party_scope_valid = bool(first_party_refs) and all(
                records[item].canonical_page_url in affected_pages
                for item in first_party_refs
            )
            status = (
                "not_assessed"
                if gap.status == "NOT_ASSESSED"
                else "candidate_gap"
                if first_party_scope_valid
                else "insufficient_evidence"
            )
            topic_inputs.append(
                _TopicInput(
                    topic=gap.topic,
                    topic_kind="competitor_topic",
                    status=status,
                    affected_pages=affected_pages,
                    source_modules=["M7"],
                    source_audit_ids=[],
                    first_party_evidence_references=first_party_refs,
                    competitor_evidence_references=competitor_refs,
                    confidence="low" if status == "candidate_gap" else "insufficient",
                    rationale="M7 supplies a competitor-page comparison candidate; competitor coverage is not first-party coverage or ranking evidence.",
                    scope_statement="Have an editor compare the cited first-party and competitor evidence and verify business relevance before preparing a brief.",
                )
            )

    topic_match_checks_completed = min(
        topic_match_checks_possible,
        MAX_TOPIC_MATCH_CHECKS,
    )
    if topic_match_checks_completed < topic_match_checks_possible:
        topic_inputs = topic_inputs[:topic_match_checks_completed]

    unique_topics: dict[tuple[object, ...], _TopicInput] = {}
    for item in topic_inputs:
        key = (
            _normalize(item.topic),
            item.topic_kind,
            item.status,
            tuple(item.affected_pages),
            tuple(item.source_modules),
            tuple(item.source_audit_ids),
            tuple(item.first_party_evidence_references),
            tuple(item.competitor_evidence_references),
        )
        unique_topics[key] = item
    findings: list[TopicGapFindingV23] = []
    for item in unique_topics.values():
        topic = item.topic
        topic_kind = item.topic_kind
        status = item.status
        pages = item.affected_pages
        source_modules = item.source_modules
        audit_ids = item.source_audit_ids
        first_party_refs = item.first_party_evidence_references
        competitor_refs = item.competitor_evidence_references
        confidence = item.confidence
        rationale = item.rationale
        scope_statement = item.scope_statement
        evidence_refs = sorted(set(first_party_refs) | set(competitor_refs))
        recommendation_kind: RecommendationKindV23 = (
            "create_supporting_content_brief"
            if status == "candidate_gap"
            else "no_action_insufficient_evidence"
        )
        finding_id = _stable_id(
            "M103-GAP-",
            _normalize(topic),
            topic_kind,
            status,
            *pages,
            *source_modules,
            *audit_ids,
            *evidence_refs,
        )
        recommendation_id = _stable_id(
            "M103-REC-",
            finding_id,
            recommendation_kind,
        )
        findings.append(
            TopicGapFindingV23(
                finding_id=finding_id,
                topic=topic,
                topic_kind=topic_kind,
                status=status,
                affected_pages=pages,
                source_modules=source_modules,
                source_audit_ids=audit_ids,
                first_party_evidence_references=first_party_refs,
                competitor_evidence_references=competitor_refs,
                scope_statement=scope_statement,
                business_offering_alignment="unknown",
                search_opportunity_status=(
                    "not_a_ranking_claim" if competitor_refs else "not_assessed"
                ),
                confidence=confidence,
                rationale=rationale,
                limitations=[
                    "M10.1 has no independently validated exhaustive inventory of all page topics.",
                    "Competitor content does not prove search demand, rankings, or a first-party business offering.",
                    "An absent M5/M6 record is not evidence of website-wide absence.",
                    "No search volume, position, traffic, CPC, difficulty, or conversion potential is inferred.",
                ],
                recommendation_id=recommendation_id,
            )
        )
    return (
        sorted(findings, key=lambda item: item.finding_id),
        len(record_values),
        len(inspected_records),
        (
            topic_match_checks_possible,
            topic_match_checks_completed,
        ),
        len(competitor_records),
        len(inspected_competitors),
    )


def _recommendations(
    page_findings: list[PageOverlapFindingV23],
    gap_findings: list[TopicGapFindingV23],
) -> list[HumanReviewRecommendationV23]:
    output: list[HumanReviewRecommendationV23] = []
    for finding in page_findings:
        kind: RecommendationKindV23 = (
            "obtain_search_performance_evidence"
            if finding.classification == "potential_cannibalization_candidate"
            else "keep_pages_separate"
            if finding.classification == "legitimate_supporting_relationship"
            else "clarify_page_purpose"
            if finding.classification == "shared_keyword_overlap"
            else "no_action_insufficient_evidence"
        )
        output.append(
            HumanReviewRecommendationV23(
                recommendation_id=finding.recommendation_id,
                kind=kind,
                affected_pages=finding.page_urls,
                finding_references=[finding.finding_id],
                evidence_references=finding.evidence_references,
                rationale=finding.rationale,
                uncertainty=(
                    "This page pair was partially assessed; unexamined assignments may change the overlap assessment. No validated query/page performance series is available, so ranking conflict is not established."
                    if finding.analysis_status == "partial"
                    else "No validated query/page performance series is available; content or keyword overlap alone is not a ranking conflict."
                ),
                editorial_or_technical_action=(
                    "Have an editor verify each page's distinct purpose and audience. Obtain authorized query-to-page performance evidence before considering consolidation; do not delete, redirect, canonicalize, or merge automatically."
                ),
                acceptance_criteria=[
                    "A reviewer confirms both canonical URLs and the cited M5 keyword mappings.",
                    "The content owner records whether the pages serve distinct users, services, markets, or intents.",
                    "Any ranking-conflict conclusion is withheld until independently validated query/page performance evidence is supplied.",
                ],
                confidence=finding.confidence,
            )
        )
    for finding in gap_findings:
        kind: RecommendationKindV23 = (
            "create_supporting_content_brief"
            if finding.status == "candidate_gap"
            else "no_action_insufficient_evidence"
        )
        output.append(
            HumanReviewRecommendationV23(
                recommendation_id=finding.recommendation_id,
                kind=kind,
                affected_pages=finding.affected_pages,
                finding_references=[finding.finding_id],
                evidence_references=sorted(
                    set(finding.first_party_evidence_references)
                    | set(finding.competitor_evidence_references)
                ),
                rationale=finding.rationale,
                uncertainty=(
                    "Coverage is limited to the cited audit and authorized pages; no website-wide omission, business alignment, or search opportunity is established."
                ),
                editorial_or_technical_action=(
                    "Ask an editor or subject-matter expert to verify the topic against approved services and the cited page evidence before drafting or changing content."
                ),
                acceptance_criteria=[
                    "A reviewer validates the topic, first-party page scope, and source provenance.",
                    "The content owner confirms the topic is within an approved business offering.",
                    "No search-demand or ranking claim is added without a separately authorized performance source.",
                ],
                confidence=finding.confidence,
            )
        )
    return sorted(output, key=lambda item: item.recommendation_id)


def _combined_scope_compatibility(
    evidence: list[KeywordPageEvidenceV23],
    request: KeywordResearchV2Request,
) -> Literal["compatible", "different", "unknown", "unsegmented"]:
    if not evidence:
        return "unknown"
    by_page: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
    for item in evidence:
        by_page[item.page_url].append(item)
    page_groups = list(by_page.values())
    if len(page_groups) != 2:
        return "unknown"
    left_markets = {
        item.market_id for item in page_groups[0] if item.market_id is not None
    }
    right_markets = {
        item.market_id for item in page_groups[1] if item.market_id is not None
    }
    left_languages = {
        item.language_code for item in page_groups[0] if item.language_code is not None
    }
    right_languages = {
        item.language_code for item in page_groups[1] if item.language_code is not None
    }
    if (left_markets and right_markets and len(left_markets | right_markets) > 1) or (
        left_languages and right_languages and len(left_languages | right_languages) > 1
    ):
        return "different"
    left_complete = all(
        item.market_id is not None and item.language_code is not None
        for item in page_groups[0]
    )
    right_complete = all(
        item.market_id is not None and item.language_code is not None
        for item in page_groups[1]
    )
    has_complete_pair = any(
        item.market_id is not None and item.language_code is not None
        for item in page_groups[0]
    ) and any(
        item.market_id is not None and item.language_code is not None
        for item in page_groups[1]
    )
    has_incomplete_pair = not (left_complete and right_complete)
    if has_incomplete_pair and (
        request.market_scopes or request.requested_language_scopes
    ):
        return "unknown"
    if has_complete_pair:
        return "compatible"
    return "unsegmented"


def _intent_compatibility(
    labels,
) -> Literal["compatible", "different", "unknown"]:
    known = {item for item in labels if item in _KNOWN_INTENTS}
    if len(known) > 1:
        return "different"
    if len(known) == 1 and all(item in _KNOWN_INTENTS for item in labels):
        return "compatible"
    return "unknown"


def _classify_page_overlap(
    evidence: list[KeywordPageEvidenceV23],
    intent: IntentCompatibilityV23,
    scope: ScopeCompatibilityV23,
) -> Literal[
    "potential_cannibalization_candidate",
    "legitimate_supporting_relationship",
    "shared_keyword_overlap",
    "unknown",
]:
    if intent == "different" or scope in {"different", "unknown"}:
        return "shared_keyword_overlap"
    if intent == "compatible" and scope in {"compatible", "unsegmented"}:
        if _has_role_pair(evidence, "primary", "primary"):
            return "potential_cannibalization_candidate"
        if _has_role_pair(evidence, "primary", "supporting"):
            return "legitimate_supporting_relationship"
    if intent == "unknown" and scope == "unsegmented":
        return "unknown"
    return "shared_keyword_overlap"


def _page_overlap_rationale(classification, intent, scope) -> str:
    if classification == "potential_cannibalization_candidate":
        return "Both authorized pages have primary M5 mappings for an identical keyword or a complete-link verified-alias cluster, with compatible supplied intent. Market/language scope is either explicitly compatible or unsegmented; this is only a human-review candidate and no ranking conflict is established."
    if classification == "legitimate_supporting_relationship":
        return "The supplied M5 mappings identify primary/supporting page roles for an overlapping keyword. Preserve both pages pending purpose review; this relationship is not a ranking conclusion."
    if intent == "different":
        return "The pages share a mapped keyword or verified M10.2 cluster, but supplied intent labels differ; no cannibalization conclusion is supported."
    if scope != "compatible":
        return "A mapped keyword overlaps, but market/language evidence is missing, unsegmented, or incompatible; cross-scope conclusions are withheld."
    return "The pages share a trusted M5 keyword mapping, but the available evidence does not establish a ranking conflict or a need to consolidate."


def _dedupe_keyword_evidence(
    values,
) -> list[KeywordPageEvidenceV23]:
    by_key = {
        (
            item.candidate_id,
            item.page_url,
            item.normalized_term,
            item.page_role,
        ): item
        for item in values
    }
    return sorted(
        by_key.values(),
        key=lambda item: (
            item.normalized_term,
            item.page_url,
            item.candidate_id,
        ),
    )


def _has_role_pair(
    evidence: list[KeywordPageEvidenceV23],
    left_role: str,
    right_role: str,
) -> bool:
    if not evidence:
        return False
    pages = sorted({item.page_url for item in evidence})
    if len(pages) != 2:
        return False
    for left_page, right_page in (pages, pages[::-1]):
        left_items = [
            item
            for item in evidence
            if item.page_url == left_page and item.page_role == left_role
        ]
        right_items = [
            item
            for item in evidence
            if item.page_url == right_page and item.page_role == right_role
        ]
        right_by_term = {item.normalized_term for item in right_items}
        right_by_cluster = {
            item.cluster_id for item in right_items if item.cluster_id is not None
        }
        if any(
            item.normalized_term in right_by_term
            or (item.cluster_id is not None and item.cluster_id in right_by_cluster)
            for item in left_items
        ):
            return True
        if left_role == right_role:
            break
    return False


def _first_role_pair(
    evidence: list[KeywordPageEvidenceV23],
    left_role: str | None,
    right_role: str | None,
) -> tuple[KeywordPageEvidenceV23, KeywordPageEvidenceV23] | None:
    if not evidence:
        return None
    pages = sorted({item.page_url for item in evidence})
    if len(pages) != 2:
        return None
    for left_page, right_page in (pages, pages[::-1]):
        left_items = sorted(
            (
                item
                for item in evidence
                if item.page_url == left_page
                and (left_role is None or item.page_role == left_role)
            ),
            key=lambda item: (item.normalized_term, item.candidate_id),
        )
        right_items = sorted(
            (
                item
                for item in evidence
                if item.page_url == right_page
                and (right_role is None or item.page_role == right_role)
            ),
            key=lambda item: (item.normalized_term, item.candidate_id),
        )
        right_by_term: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
        right_by_cluster: dict[str, list[KeywordPageEvidenceV23]] = defaultdict(list)
        for item in right_items:
            right_by_term[item.normalized_term].append(item)
            if item.cluster_id is not None:
                right_by_cluster[item.cluster_id].append(item)
        for item in left_items:
            matches = right_by_term.get(item.normalized_term, [])
            if not matches and item.cluster_id is not None:
                matches = right_by_cluster.get(item.cluster_id, [])
            if matches:
                return item, matches[0]
    return None


def _bounded_pair_evidence(
    evidence: list[KeywordPageEvidenceV23],
    limit: int,
    *,
    classification: str,
    supporting_relationship_observed: bool,
) -> list[KeywordPageEvidenceV23]:
    if len(evidence) <= limit:
        return evidence
    selected: list[KeywordPageEvidenceV23] = []

    def reserve(
        pair: tuple[KeywordPageEvidenceV23, KeywordPageEvidenceV23] | None,
    ) -> None:
        if pair is not None:
            selected.extend(pair)

    if classification == "potential_cannibalization_candidate":
        reserve(_first_role_pair(evidence, "primary", "primary"))
    elif classification == "legitimate_supporting_relationship":
        reserve(_first_role_pair(evidence, "primary", "supporting"))
    else:
        reserve(_first_role_pair(evidence, None, None))
    if supporting_relationship_observed:
        reserve(_first_role_pair(evidence, "primary", "supporting"))
    selected = list(
        {
            (
                item.candidate_id,
                item.page_url,
                item.normalized_term,
                item.page_role,
            ): item
            for item in selected
        }.values()
    )
    selected_keys = {
        (item.candidate_id, item.page_url, item.normalized_term, item.page_role)
        for item in selected
    }
    for item in evidence:
        key = (item.candidate_id, item.page_url, item.normalized_term, item.page_role)
        if key not in selected_keys and len(selected) < limit:
            selected.append(item)
            selected_keys.add(key)
    return sorted(
        selected,
        key=lambda item: (
            item.normalized_term,
            item.page_url,
            item.candidate_id,
        ),
    )


def _shared_scope_value(
    evidence: list[KeywordPageEvidenceV23],
    field: Literal["market_id", "language_code"],
    scope: str,
) -> str | None:
    values = {getattr(item, field) for item in evidence}
    if scope == "compatible" and len(values) == 1:
        return next(iter(values))
    return None


def _observation_period(
    evidence_ids: list[str],
    records: dict[str, KeywordEvidenceRecord],
) -> tuple[datetime | None, datetime | None]:
    timestamps: list[datetime] = []
    for evidence_id in evidence_ids:
        record = records.get(evidence_id)
        if record is None:
            continue
        timestamps.extend(record.observation_timestamps)
        if record.observed_at is not None:
            timestamps.append(record.observed_at)
    return (min(timestamps), max(timestamps)) if timestamps else (None, None)


def _assessment_completeness(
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


def _normalize(value: str) -> str:
    return " ".join(
        token
        for token in _TOKEN_RE.findall(unicodedata.normalize("NFKC", value).casefold())
        if token not in _STOP_WORDS
    )


def _stable_id(prefix: str, *values: str) -> str:
    payload = "\x1f".join(values).encode("utf-8")
    return f"{prefix}{hashlib.sha256(payload).hexdigest()[:16]}"


def labeled_candidate_metrics_v23() -> dict[str, int | float | list[str]]:
    """Return metrics for a small independently labeled offline page-pair fixture."""
    examples = [
        (
            "exact_primary_overlap",
            "tree care",
            "tree care",
            False,
            "compatible",
            "unsegmented",
            "primary",
            "primary",
            True,
        ),
        (
            "verified_alias_cluster",
            "arborist care",
            "tree care",
            True,
            "compatible",
            "compatible",
            "primary",
            "primary",
            True,
        ),
        (
            "related_topics_without_cluster",
            "oak pruning",
            "oak health",
            False,
            "compatible",
            "compatible",
            "primary",
            "primary",
            False,
        ),
        (
            "generic_term_intent_conflict",
            "tree service",
            "tree service",
            False,
            "different",
            "compatible",
            "primary",
            "primary",
            False,
        ),
        (
            "supporting_page",
            "tree pruning",
            "tree pruning",
            False,
            "compatible",
            "compatible",
            "primary",
            "supporting",
            False,
        ),
        (
            "unknown_intent",
            "tree pruning",
            "tree pruning",
            False,
            "unknown",
            "unsegmented",
            "primary",
            "primary",
            False,
        ),
        (
            "cross_market",
            "tree pruning",
            "tree pruning",
            False,
            "compatible",
            "different",
            "primary",
            "primary",
            False,
        ),
        (
            "unknown_scope",
            "tree pruning",
            "tree pruning",
            False,
            "compatible",
            "unknown",
            "primary",
            "primary",
            False,
        ),
        (
            "unassigned_roles",
            "tree pruning",
            "tree pruning",
            False,
            "compatible",
            "compatible",
            "unassigned",
            "unassigned",
            False,
        ),
    ]
    false_positive_examples: list[str] = []
    true_positive = false_positive = false_negative = 0
    for (
        index,
        (
            name,
            left_term,
            right_term,
            shared_cluster,
            intent,
            scope,
            left_role,
            right_role,
            expected,
        ),
    ) in enumerate(examples):
        cluster_id = _stable_id("CLUSTER-", "fixture") if shared_cluster else None
        evidence = [
            _fixture_assignment(
                f"a-{index}",
                "https://guavatrees.com/a",
                _fixture_page_role(left_role),
                term=left_term,
                cluster_id=cluster_id,
                intent="informational",
            ),
            _fixture_assignment(
                f"b-{index}",
                "https://guavatrees.com/b",
                _fixture_page_role(right_role),
                term=right_term,
                cluster_id=cluster_id,
                intent="transactional" if intent == "different" else "informational",
            ),
        ]
        term_or_cluster_match = evidence[0].normalized_term == evidence[
            1
        ].normalized_term or (
            evidence[0].cluster_id is not None
            and evidence[0].cluster_id == evidence[1].cluster_id
        )
        predicted = (
            term_or_cluster_match
            and _classify_page_overlap(
                evidence,
                _fixture_intent_compatibility(intent),
                _fixture_scope_compatibility(scope),
            )
            == "potential_cannibalization_candidate"
        )
        true_positive += int(predicted and expected)
        false_positive += int(predicted and not expected)
        false_negative += int(not predicted and expected)
        if predicted and not expected:
            false_positive_examples.append(name)
    return {
        "fixture_count": len(examples),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        ),
        "recall": (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        ),
        "false_positive_examples": false_positive_examples,
    }


def _fixture_assignment(
    candidate_id: str,
    page_url: str,
    page_role: Literal["primary", "supporting", "unassigned"],
    *,
    term: str = "tree pruning",
    cluster_id: str | None = None,
    intent: Literal[
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "local",
        "transactional",
        "mixed",
        "unknown",
    ] = "informational",
):
    return KeywordPageEvidenceV23(
        candidate_id=f"KEYWORD-{hashlib.sha256(candidate_id.encode()).hexdigest()[:16]}",
        page_url=page_url,
        term=term,
        normalized_term=_normalize(term),
        intent=intent,
        page_role=page_role,
        mapping_id=_stable_id("MAP-", candidate_id, page_url),
        cluster_id=cluster_id,
        evidence_references=[candidate_id],
    )


def _fixture_intent_compatibility(value: str) -> IntentCompatibilityV23:
    if value == "compatible":
        return "compatible"
    if value == "different":
        return "different"
    return "unknown"


def _fixture_scope_compatibility(value: str) -> ScopeCompatibilityV23:
    if value == "compatible":
        return "compatible"
    if value == "different":
        return "different"
    if value == "unknown":
        return "unknown"
    return "unsegmented"


def _fixture_page_role(
    value: str,
) -> Literal["primary", "supporting", "unassigned"]:
    if value == "primary":
        return "primary"
    if value == "supporting":
        return "supporting"
    return "unassigned"
