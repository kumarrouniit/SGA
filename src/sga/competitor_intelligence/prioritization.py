from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
    CompetitorOpportunity,
)
from sga.keyword_audit.schemas import KeywordAuditResponse


def prioritize_opportunities(
    response: CompetitorAuditResponse,
    request: CompetitorAuditRequest,
) -> CompetitorAuditResponse:
    keyword = request.keyword_evidence
    if keyword is None:
        return response
    priorities = [
        _prioritize(item, response, request, keyword)
        for item in response.opportunities
    ]
    return response.model_copy(update={"opportunities": priorities})


def _prioritize(
    opportunity: CompetitorOpportunity,
    response: CompetitorAuditResponse,
    request: CompetitorAuditRequest,
    keyword: KeywordAuditResponse,
) -> CompetitorOpportunity:
    comparison_text = _normalize(
        f"{opportunity.opportunity} {opportunity.observed_comparison}"
    )
    known_topics: dict[str, set[str]] = {}
    for target in keyword.topic_cluster_plans:
        main_topic = _normalize(target.main_topic)
        if main_topic and main_topic in comparison_text:
            known_topics.setdefault(main_topic, set()).add(target.business_relevance)
        for related in target.supporting_topics:
            normalized = _normalize(related)
            if normalized and normalized in comparison_text:
                known_topics.setdefault(normalized, set()).add(
                    target.business_relevance
                )

    if not known_topics:
        return _not_prioritized(
            opportunity,
            "Business relevance is not explicitly established by matching M5 target-topic evidence.",
        )
    relevance_values = {
        value
        for values in known_topics.values()
        for value in values
        if value != "not_assessed"
    }
    if len(relevance_values) != 1:
        return _not_prioritized(
            opportunity,
            "Matching M5 topic evidence is missing or conflicting on business relevance.",
            [f"M5:{keyword.audit_id}"],
        )
    relevance = next(iter(relevance_values))
    normalized_topics = set(known_topics)
    matching_effort = [
        item
        for item in request.opportunity_effort_evidence
        if _normalize(item.topic) in normalized_topics
    ]
    if len(matching_effort) != 1 or matching_effort[0].estimated_effort == "unknown":
        return _not_prioritized(
            opportunity,
            "A unique, explicit implementation-effort estimate is required for prioritization.",
            [f"M5:{keyword.audit_id}"],
        )
    effort = matching_effort[0]
    candidate = next(
        item
        for item in request.candidates
        if item.candidate_id == opportunity.candidate_id
    )
    source_pages = {
        page.evidence_id: page
        for page in candidate.pages
    }
    evidence_complete = (
        request.guava_crawl_evidence.crawl_coverage_complete
        and {str(page.final_url) for page in request.guava_crawl_evidence.pages}
        == {str(url) for url in request.guava_service_page_urls}
        and all(
            page.main_content_available
            for page in request.guava_crawl_evidence.pages
            if str(page.final_url) in {str(url) for url in request.guava_service_page_urls}
        )
        and all(page.extraction_complete for page in candidate.pages)
        and any(
            reference in source_pages
            for reference in opportunity.competitor_evidence_refs
        )
    )
    matching_gaps = [
        gap
        for gap in response.gaps
        if gap.candidate_id == opportunity.candidate_id
        and _normalize(gap.topic) in normalized_topics
    ]
    gap_statuses = {gap.status for gap in matching_gaps}
    if len(gap_statuses) > 1:
        return _not_prioritized(
            opportunity,
            "Conflicting gap classifications prevent reliable opportunity prioritization.",
            [f"M5:{keyword.audit_id}", effort.source_reference],
        )
    if not evidence_complete:
        return _not_prioritized(
            opportunity,
            "Crawl or competitor extraction coverage is incomplete for priority assessment.",
            [f"M5:{keyword.audit_id}", effort.source_reference],
        )
    if opportunity.confidence not in {"high", "medium"}:
        return _not_prioritized(
            opportunity,
            "Low or insufficient confidence is not promoted to an implementation priority.",
            [f"M5:{keyword.audit_id}", effort.source_reference],
        )

    priority = "not_prioritized"
    if relevance == "high" and effort.estimated_effort == "low":
        priority = "high" if opportunity.confidence == "high" else "medium"
    elif (
        relevance == "high"
        and effort.estimated_effort == "medium"
        or relevance == "medium"
        and effort.estimated_effort == "low"
    ):
        priority = "medium"
    elif relevance == "low" and effort.estimated_effort == "low":
        priority = "low"
    if priority == "not_prioritized":
        return _not_prioritized(
            opportunity,
            "The supplied relevance, effort, and confidence combination does not meet a priority threshold.",
            [f"M5:{keyword.audit_id}", effort.source_reference],
        )
    return opportunity.model_copy(
        update={
            "priority": priority,
            "priority_evidence_refs": [
                f"M5:{keyword.audit_id}",
                effort.source_reference,
            ],
            "priority_rationale": (
                f"{priority.title()} review priority: explicit M5 business relevance "
                f"is {relevance}, supplied effort is {effort.estimated_effort} "
                f"(source {effort.source_name}), confidence is {opportunity.confidence}, "
                "and the supplied crawl and competitor extraction are complete. "
                "Priority is review order, not predicted traffic, ranking, or business impact."
            ),
        }
    )


def _not_prioritized(
    opportunity: CompetitorOpportunity,
    rationale: str,
    evidence_refs: list[str] | None = None,
) -> CompetitorOpportunity:
    return opportunity.model_copy(
        update={
            "priority": "not_prioritized",
            "priority_evidence_refs": evidence_refs or [],
            "priority_rationale": rationale,
        }
    )


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())
