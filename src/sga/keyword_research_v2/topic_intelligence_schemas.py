from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from sga.keyword_research_v2.intelligence_schemas import KeywordResearchV22Response
from sga.keyword_research_v2.schemas import (
    MAX_EVIDENCE_RECORDS,
    MAX_KEYWORD_CANDIDATES,
)
from sga.schemas import StrictModel

TOPIC_INTELLIGENCE_CONTRACT_VERSION = "2.3"
MAX_PAGE_PAIR_COMPARISONS = 45
MAX_PAGE_KEYWORD_COMPARISONS = 20_000
MAX_TOPIC_SOURCE_RECORDS = 1_000
MAX_TOPIC_MATCH_CHECKS = 50_000
MAX_COMPETITOR_SOURCE_RECORDS = 500
MAX_M103_FINDINGS = 500
MAX_M103_RECOMMENDATIONS = 500
MAX_M103_RESPONSE_BYTES = 32 * 1024 * 1024
MAX_M103_AGGREGATE_EVIDENCE_ITEMS = 10_000
MAX_M103_AGGREGATE_EVIDENCE_REFERENCES = 110_000
MAX_M103_OUTPUT_ITEMS = (
    MAX_PAGE_PAIR_COMPARISONS + MAX_M103_FINDINGS + MAX_M103_RECOMMENDATIONS
)

Confidence = Literal["low", "insufficient"]


class ResourceLimitErrorV23(StrictModel):
    code: Literal["resource_limit_exceeded"] = "resource_limit_exceeded"
    resource: Literal[
        "serialized_response_bytes",
        "aggregate_evidence_items",
        "aggregate_evidence_references",
        "concurrent_jobs",
    ]
    limit: int = Field(ge=0)
    observed: int = Field(ge=0)


class KeywordResearchResourceLimitError(RuntimeError):
    def __init__(self, details: ResourceLimitErrorV23) -> None:
        self.details = details
        super().__init__(details.model_dump_json())


class KeywordPageEvidenceV23(StrictModel):
    candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    page_url: str = Field(min_length=1, max_length=2048)
    term: str = Field(min_length=1, max_length=200)
    normalized_term: str = Field(min_length=1, max_length=200)
    intent: Literal[
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "local",
        "transactional",
        "mixed",
        "unknown",
    ]
    page_role: Literal["primary", "supporting", "unassigned"]
    market_id: str | None = Field(default=None, max_length=80)
    language_code: str | None = Field(default=None, max_length=35)
    mapping_id: str = Field(pattern=r"^MAP-[a-f0-9]{16}$")
    cluster_id: str | None = Field(
        default=None,
        pattern=r"^CLUSTER-[a-f0-9]{16}$",
    )
    evidence_references: list[str] = Field(min_length=1, max_length=100)


class PageOverlapFindingV23(StrictModel):
    finding_id: str = Field(pattern=r"^M103-PAGE-[a-f0-9]{16}$")
    page_urls: list[str] = Field(min_length=2, max_length=2)
    classification: Literal[
        "potential_cannibalization_candidate",
        "legitimate_supporting_relationship",
        "shared_keyword_overlap",
        "unknown",
    ]
    keyword_evidence: list[KeywordPageEvidenceV23] = Field(
        min_length=1,
        max_length=100,
    )
    supporting_relationship_observed: bool
    keyword_comparisons_completed: int = Field(ge=1, le=MAX_PAGE_KEYWORD_COMPARISONS)
    keyword_comparisons_possible: int = Field(
        ge=1,
        le=MAX_KEYWORD_CANDIDATES * MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS,
    )
    keyword_evidence_items_observed: int = Field(
        ge=1,
        le=MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    keyword_evidence_items_omitted: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    analysis_status: Literal["complete", "partial"]
    intent_compatibility: Literal["compatible", "different", "unknown"]
    scope_compatibility: Literal["compatible", "different", "unknown", "unsegmented"]
    market_id: str | None = Field(default=None, max_length=80)
    language_code: str | None = Field(default=None, max_length=35)
    page_purpose_similarity: Literal["not_assessed"]
    page_purpose_evidence_references: list[str] = Field(max_length=100)
    performance_conflict_status: Literal[
        "not_assessed",
        "unavailable",
        "verified_conflict",
    ]
    observation_start: datetime | None = None
    observation_end: datetime | None = None
    evidence_references: list[str] = Field(min_length=1, max_length=200)
    confidence: Confidence
    rationale: str = Field(min_length=1, max_length=600)
    limitations: list[str] = Field(min_length=1, max_length=20)
    recommendation_id: str = Field(pattern=r"^M103-REC-[a-f0-9]{16}$")

    @field_validator("observation_start", "observation_end")
    @classmethod
    def timestamps_must_be_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("observation period timestamps must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_period_and_ranking_claim(self) -> "PageOverlapFindingV23":
        if self.page_urls != sorted(set(self.page_urls)):
            raise ValueError("page overlap URLs must be unique and sorted")
        if set(self.page_urls) != {item.page_url for item in self.keyword_evidence}:
            raise ValueError("page overlap evidence must cover both reported pages")
        evidence_keys = {
            (
                item.candidate_id,
                item.page_url,
                item.normalized_term,
                item.page_role,
            )
            for item in self.keyword_evidence
        }
        if len(evidence_keys) != len(self.keyword_evidence):
            raise ValueError("page overlap keyword evidence must be unique")
        if (
            self.keyword_evidence_items_observed
            != len(self.keyword_evidence) + self.keyword_evidence_items_omitted
            or self.keyword_comparisons_completed > self.keyword_comparisons_possible
            or (
                self.analysis_status == "complete"
                and self.keyword_comparisons_completed
                != self.keyword_comparisons_possible
            )
            or (
                self.analysis_status == "partial"
                and self.keyword_comparisons_completed
                >= self.keyword_comparisons_possible
            )
        ):
            raise ValueError(
                "page overlap evidence or comparison counts are inconsistent"
            )
        left_items = [
            item for item in self.keyword_evidence if item.page_url == self.page_urls[0]
        ]
        right_items = [
            item for item in self.keyword_evidence if item.page_url == self.page_urls[1]
        ]
        if not any(
            left.normalized_term == right.normalized_term
            or (left.cluster_id is not None and left.cluster_id == right.cluster_id)
            for left in left_items
            for right in right_items
        ):
            raise ValueError(
                "page overlap findings require shared keyword or cluster evidence"
            )
        if self.scope_compatibility == "compatible":
            if self.market_id is None or self.language_code is None:
                raise ValueError(
                    "compatible scope requires explicit market and language evidence"
                )
        elif self.market_id is not None or self.language_code is not None:
            raise ValueError(
                "non-compatible or unsegmented findings cannot claim a shared scope"
            )
        if (
            self.observation_start is not None
            and self.observation_end is not None
            and self.observation_start > self.observation_end
        ):
            raise ValueError("observation period start must not follow its end")
        if self.performance_conflict_status == "verified_conflict":
            raise ValueError(
                "verified ranking conflicts require an independently validated performance contract"
            )
        if self.classification == "potential_cannibalization_candidate" and (
            self.confidence != "low"
            or self.performance_conflict_status != "unavailable"
            or self.intent_compatibility != "compatible"
            or self.scope_compatibility not in {"compatible", "unsegmented"}
            or not self.keyword_evidence
        ):
            raise ValueError(
                "potential cannibalization requires compatible primary mappings and remains low confidence"
            )
        roles_by_page: dict[str, set[str]] = {}
        for item in self.keyword_evidence:
            roles_by_page.setdefault(item.page_url, set()).add(item.page_role)
        role_sets = list(roles_by_page.values())
        has_primary_pair = any(
            left.page_role == "primary"
            and right.page_role == "primary"
            and (
                left.normalized_term == right.normalized_term
                or (left.cluster_id is not None and left.cluster_id == right.cluster_id)
            )
            for left in left_items
            for right in right_items
        )
        has_supporting_pair = any(
            (
                (left.page_role == "primary" and right.page_role == "supporting")
                or (left.page_role == "supporting" and right.page_role == "primary")
            )
            and (
                left.normalized_term == right.normalized_term
                or (left.cluster_id is not None and left.cluster_id == right.cluster_id)
            )
            for left in left_items
            for right in right_items
        )
        if (
            self.classification == "potential_cannibalization_candidate"
            and not has_primary_pair
        ):
            raise ValueError(
                "potential overlap requires serialized primary mappings on both pages"
            )
        if self.supporting_relationship_observed != has_supporting_pair:
            raise ValueError(
                "supporting relationship status lacks serialized role evidence"
            )
        if self.classification == "legitimate_supporting_relationship" and (
            self.intent_compatibility != "compatible"
            or self.scope_compatibility not in {"compatible", "unsegmented"}
            or len(role_sets) != 2
            or not has_supporting_pair
            or has_primary_pair
        ):
            raise ValueError("supporting relationship roles are inconsistent")
        if self.classification == "unknown" and not (
            self.intent_compatibility == "unknown"
            and self.scope_compatibility == "unsegmented"
        ):
            raise ValueError("unknown overlap classification is inconsistent")
        return self


class TopicGapFindingV23(StrictModel):
    finding_id: str = Field(pattern=r"^M103-GAP-[a-f0-9]{16}$")
    topic: str = Field(min_length=1, max_length=200)
    topic_kind: Literal[
        "service_topic",
        "supporting_concept",
        "entity_relationship",
        "competitor_topic",
    ]
    status: Literal[
        "observed_omission_bounded",
        "candidate_gap",
        "insufficient_evidence",
        "observed_coverage",
        "not_assessed",
    ]
    affected_pages: list[str] = Field(max_length=10)
    source_modules: list[Literal["M5", "M6", "M7"]] = Field(
        min_length=1,
        max_length=3,
    )
    source_audit_ids: list[str] = Field(default_factory=list, max_length=2)
    first_party_evidence_references: list[str] = Field(max_length=100)
    competitor_evidence_references: list[str] = Field(max_length=100)
    scope_statement: str = Field(min_length=1, max_length=400)
    business_offering_alignment: Literal[
        "supported_by_first_party_evidence",
        "not_aligned_with_declared_offering",
        "unknown",
    ]
    search_opportunity_status: Literal[
        "not_assessed",
        "not_a_ranking_claim",
    ]
    confidence: Confidence
    rationale: str = Field(min_length=1, max_length=600)
    limitations: list[str] = Field(min_length=1, max_length=20)
    recommendation_id: str = Field(pattern=r"^M103-REC-[a-f0-9]{16}$")

    @model_validator(mode="after")
    def validate_gap_evidence(self) -> "TopicGapFindingV23":
        if self.status == "observed_omission_bounded":
            raise ValueError(
                "bounded omission requires a complete, explicit coverage contract not available in v2.3"
            )
        if (
            self.competitor_evidence_references
            and not self.first_party_evidence_references
            and self.status
            not in {"candidate_gap", "insufficient_evidence", "not_assessed"}
        ):
            raise ValueError(
                "competitor-only evidence cannot establish first-party coverage"
            )
        if self.business_offering_alignment == "not_aligned_with_declared_offering":
            raise ValueError(
                "M10.3 has no trusted declared-offerings registry to establish misalignment"
            )
        if (
            self.search_opportunity_status == "not_a_ranking_claim"
            and not self.competitor_evidence_references
        ):
            raise ValueError(
                "competitor comparison status requires competitor evidence"
            )
        if self.source_modules == ["M7"] and self.source_audit_ids:
            raise ValueError(
                "M7 source audit IDs are unavailable in the adapted contract"
            )
        if len(self.source_modules) != len(set(self.source_modules)):
            raise ValueError("topic gap source modules must be unique")
        if self.competitor_evidence_references and "M7" not in self.source_modules:
            raise ValueError("competitor evidence requires an M7 source module")
        return self


RecommendationKindV23 = Literal[
    "keep_pages_separate",
    "clarify_page_purpose",
    "improve_primary_keyword_targeting",
    "strengthen_internal_linking",
    "expand_existing_content",
    "create_supporting_content_brief",
    "investigate_consolidation",
    "obtain_search_performance_evidence",
    "no_action_insufficient_evidence",
]


class HumanReviewRecommendationV23(StrictModel):
    recommendation_id: str = Field(pattern=r"^M103-REC-[a-f0-9]{16}$")
    kind: RecommendationKindV23
    affected_pages: list[str] = Field(max_length=10)
    finding_references: list[str] = Field(min_length=1, max_length=100)
    evidence_references: list[str] = Field(max_length=200)
    rationale: str = Field(min_length=1, max_length=600)
    uncertainty: str = Field(min_length=1, max_length=400)
    editorial_or_technical_action: str = Field(min_length=1, max_length=600)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=10)
    confidence: Confidence
    human_review_required: Literal[True] = True


class ResourceAssessmentV23(StrictModel):
    page_pairs_possible: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_pairs_eligible: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_pairs_completed: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_pairs_partially_assessed: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_pairs_untouched: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_pairs_unevaluated: int = Field(ge=0, le=MAX_PAGE_PAIR_COMPARISONS)
    page_keyword_comparisons_possible: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS,
    )
    page_keyword_comparisons_completed: int = Field(
        ge=0,
        le=MAX_PAGE_KEYWORD_COMPARISONS,
    )
    page_keyword_comparisons_unevaluated: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS,
    )
    keyword_evidence_items_observed: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    keyword_evidence_items_emitted: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    keyword_evidence_items_omitted: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    aggregate_evidence_items_possible: int = Field(
        ge=0,
        le=MAX_EVIDENCE_RECORDS
        + MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    aggregate_evidence_items_emitted: int = Field(
        ge=0,
        le=MAX_M103_AGGREGATE_EVIDENCE_ITEMS,
    )
    aggregate_evidence_items_omitted: int = Field(
        ge=0,
        le=MAX_EVIDENCE_RECORDS
        + MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 2,
    )
    aggregate_evidence_references_possible: int = Field(
        ge=0,
        le=MAX_EVIDENCE_RECORDS * 101
        + MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 402,
    )
    aggregate_evidence_references_emitted: int = Field(
        ge=0,
        le=MAX_M103_AGGREGATE_EVIDENCE_REFERENCES,
    )
    aggregate_evidence_references_omitted: int = Field(
        ge=0,
        le=MAX_EVIDENCE_RECORDS * 101
        + MAX_KEYWORD_CANDIDATES * MAX_PAGE_PAIR_COMPARISONS * 402,
    )
    topic_source_records_possible: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    topic_source_records_inspected: int = Field(
        ge=0,
        le=MAX_TOPIC_SOURCE_RECORDS,
    )
    topic_source_records_omitted: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    topic_match_checks_possible: int = Field(
        ge=0,
        le=MAX_TOPIC_SOURCE_RECORDS * MAX_KEYWORD_CANDIDATES,
    )
    topic_match_checks_completed: int = Field(ge=0, le=MAX_TOPIC_MATCH_CHECKS)
    topic_match_checks_unevaluated: int = Field(
        ge=0,
        le=MAX_TOPIC_SOURCE_RECORDS * MAX_KEYWORD_CANDIDATES,
    )
    competitor_records_possible: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    competitor_records_inspected: int = Field(
        ge=0,
        le=MAX_COMPETITOR_SOURCE_RECORDS,
    )
    competitor_records_omitted: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    findings_omitted: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    findings_possible: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    recommendations_omitted: int = Field(
        ge=0,
        le=MAX_EVIDENCE_RECORDS,
    )
    generated_output_items: int = Field(ge=0, le=MAX_M103_OUTPUT_ITEMS)
    page_pair_truncated: bool
    page_keyword_comparisons_truncated: bool
    keyword_evidence_truncated: bool
    topic_evidence_truncated: bool
    competitor_evidence_truncated: bool
    finding_output_truncated: bool
    m10_relationship_evidence_truncated: bool
    assessment_completeness: Literal[
        "complete",
        "evidence_limited",
        "truncated",
        "evidence_limited_and_truncated",
    ]


class KeywordResearchV23Response(StrictModel):
    contract_version: Literal["2.3"] = TOPIC_INTELLIGENCE_CONTRACT_VERSION
    foundation: KeywordResearchV22Response
    page_overlap_findings: list[PageOverlapFindingV23] = Field(
        max_length=MAX_PAGE_PAIR_COMPARISONS
    )
    topic_gap_findings: list[TopicGapFindingV23] = Field(max_length=MAX_M103_FINDINGS)
    recommendations: list[HumanReviewRecommendationV23] = Field(
        max_length=MAX_M103_RECOMMENDATIONS
    )
    resource_assessment: ResourceAssessmentV23
    limitations: list[str] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def validate_reference_graph_and_counters(self) -> "KeywordResearchV23Response":
        records = {
            item.evidence_id: item
            for item in self.foundation.source_response.evidence_records
        }
        authorized_pages = set(self.foundation.source_response.authorized_target_pages)
        clusters = {
            item.cluster_id: set(item.candidate_ids)
            for item in self.foundation.keyword_clusters
        }
        candidates = {
            item.candidate_id: item
            for item in self.foundation.source_response.keyword_topic_candidates
        }
        mappings = {item.mapping_id: item for item in self.foundation.page_mappings}
        recommendations = {
            item.recommendation_id: item for item in self.recommendations
        }
        if len(recommendations) != len(self.recommendations):
            raise ValueError("M10.3 recommendation identifiers must be unique")
        if len(
            {
                item.finding_id
                for item in [
                    *self.page_overlap_findings,
                    *self.topic_gap_findings,
                ]
            }
        ) != len(self.page_overlap_findings) + len(self.topic_gap_findings):
            raise ValueError("M10.3 finding identifiers must be unique")

        for finding in self.page_overlap_findings:
            if not set(finding.page_urls).issubset(authorized_pages):
                raise ValueError("page overlap findings must use authorized pages")
            if finding.recommendation_id not in recommendations:
                raise ValueError("page overlap finding has no recommendation")
            if not set(finding.evidence_references).issubset(records):
                raise ValueError("page overlap finding cites unknown evidence")
            if not set(finding.page_purpose_evidence_references).issubset(records):
                raise ValueError("page purpose finding cites unknown evidence")
            if finding.performance_conflict_status == "verified_conflict":
                raise ValueError("v2.3 cannot assert a verified ranking conflict")
            for item in finding.keyword_evidence:
                candidate = candidates.get(item.candidate_id)
                if (
                    candidate is None
                    or item.page_url not in finding.page_urls
                    or item.term != candidate.term
                    or item.normalized_term != candidate.normalized_term
                    or item.intent != candidate.source_intent.normalized_label
                    or set(item.evidence_references) != set(candidate.evidence_ids)
                    or item.market_id != candidate.market_id
                    or item.language_code != candidate.language_code
                    or item.page_url
                    not in {
                        *candidate.associated_page_urls,
                        *(mapping.page_url for mapping in candidate.m5_page_mappings),
                    }
                ):
                    raise ValueError(
                        "page keyword evidence does not match trusted M10.2 candidates"
                    )
                mapping = mappings.get(item.mapping_id)
                if (
                    mapping is None
                    or mapping.candidate_id != item.candidate_id
                    or mapping.canonical_target_page != item.page_url
                    or mapping.role != item.page_role
                ):
                    raise ValueError("page mapping reference is inconsistent")
                if (
                    item.cluster_id is not None
                    and item.candidate_id not in clusters.get(item.cluster_id, set())
                ):
                    raise ValueError("keyword cluster reference is inconsistent")
                if not set(item.evidence_references).issubset(records):
                    raise ValueError("page keyword evidence cites unknown evidence")

        for finding in self.topic_gap_findings:
            if not set(finding.affected_pages).issubset(authorized_pages):
                raise ValueError("topic gap findings must use authorized pages")
            if finding.recommendation_id not in recommendations:
                raise ValueError("topic gap finding has no recommendation")
            if not set(finding.first_party_evidence_references).issubset(records):
                raise ValueError("topic gap cites unknown first-party evidence")
            if not set(finding.competitor_evidence_references).issubset(records):
                raise ValueError("topic gap cites unknown competitor evidence")
            if any(
                records[item].ownership != "first_party"
                for item in finding.first_party_evidence_references
            ):
                raise ValueError("first-party evidence ownership is inconsistent")
            if any(
                records[item].ownership != "competitor"
                for item in finding.competitor_evidence_references
            ):
                raise ValueError("competitor evidence ownership is inconsistent")
            if any(
                records[item].source_type != "m7_competitor_page"
                for item in finding.competitor_evidence_references
            ):
                raise ValueError("competitor topic must cite M7 competitor pages")
            summaries = {
                item.module: item.audit_id
                for item in self.foundation.source_response.existing_audit_summaries
            }
            expected_audits = sorted(
                audit_id
                for module in finding.source_modules
                if (audit_id := summaries.get(module)) is not None
            )
            if finding.source_audit_ids != expected_audits:
                raise ValueError("topic gap source audit IDs do not match M5/M6 inputs")

        finding_ids = {
            item.finding_id
            for item in [*self.page_overlap_findings, *self.topic_gap_findings]
        }
        for recommendation in self.recommendations:
            if not set(recommendation.affected_pages).issubset(authorized_pages):
                raise ValueError("recommendation uses an unauthorized page")
            if not set(recommendation.finding_references).issubset(finding_ids):
                raise ValueError("recommendation references an unknown finding")
            if not set(recommendation.evidence_references).issubset(records):
                raise ValueError("recommendation cites unknown evidence")

        resource = self.resource_assessment
        aggregate_evidence_items_emitted = len(
            self.foundation.source_response.evidence_records
        ) + sum(len(item.keyword_evidence) for item in self.page_overlap_findings)
        aggregate_evidence_references_emitted = _count_evidence_reference_strings(self)
        if (
            resource.page_pairs_completed
            + resource.page_pairs_partially_assessed
            + resource.page_pairs_untouched
            != resource.page_pairs_possible
            or resource.page_pairs_eligible > resource.page_pairs_possible
            or resource.page_pairs_partially_assessed + resource.page_pairs_untouched
            > resource.page_pairs_eligible
            or resource.page_pairs_unevaluated
            != resource.page_pairs_partially_assessed + resource.page_pairs_untouched
            or resource.page_keyword_comparisons_completed
            + resource.page_keyword_comparisons_unevaluated
            != resource.page_keyword_comparisons_possible
            or resource.keyword_evidence_items_emitted
            + resource.keyword_evidence_items_omitted
            != resource.keyword_evidence_items_observed
            or resource.keyword_evidence_items_emitted
            != sum(len(item.keyword_evidence) for item in self.page_overlap_findings)
            or resource.keyword_evidence_items_observed
            != sum(
                item.keyword_evidence_items_observed
                for item in self.page_overlap_findings
            )
            or resource.keyword_evidence_items_omitted
            != sum(
                item.keyword_evidence_items_omitted
                for item in self.page_overlap_findings
            )
            or resource.aggregate_evidence_items_emitted
            != aggregate_evidence_items_emitted
            or resource.aggregate_evidence_items_possible
            != resource.aggregate_evidence_items_emitted
            + resource.aggregate_evidence_items_omitted
            or resource.aggregate_evidence_references_emitted
            != aggregate_evidence_references_emitted
            or resource.aggregate_evidence_references_possible
            != resource.aggregate_evidence_references_emitted
            + resource.aggregate_evidence_references_omitted
            or resource.topic_source_records_inspected
            + resource.topic_source_records_omitted
            != resource.topic_source_records_possible
            or resource.topic_match_checks_completed
            + resource.topic_match_checks_unevaluated
            != resource.topic_match_checks_possible
            or resource.competitor_records_inspected
            + resource.competitor_records_omitted
            != resource.competitor_records_possible
            or resource.generated_output_items
            != len(self.page_overlap_findings)
            + len(self.topic_gap_findings)
            + len(self.recommendations)
            or len(self.page_overlap_findings)
            + len(self.topic_gap_findings)
            + resource.findings_omitted
            != resource.findings_possible
            or len(self.recommendations) + resource.recommendations_omitted
            != resource.findings_possible
            or resource.page_pair_truncated
            != (
                resource.page_pairs_partially_assessed > 0
                or resource.page_pairs_untouched > 0
            )
            or resource.page_keyword_comparisons_truncated
            != (resource.page_keyword_comparisons_unevaluated > 0)
            or resource.keyword_evidence_truncated
            != (resource.keyword_evidence_items_omitted > 0)
            or resource.topic_evidence_truncated
            != (resource.topic_source_records_omitted > 0)
            or resource.competitor_evidence_truncated
            != (resource.competitor_records_omitted > 0)
            or resource.finding_output_truncated != (resource.findings_omitted > 0)
        ):
            raise ValueError("M10.3 resource counts are inconsistent")
        truncated = any(
            (
                resource.page_pair_truncated,
                resource.page_keyword_comparisons_truncated,
                resource.keyword_evidence_truncated,
                resource.topic_evidence_truncated,
                resource.topic_match_checks_unevaluated > 0,
                resource.competitor_evidence_truncated,
                resource.finding_output_truncated,
                resource.recommendations_omitted > 0,
                resource.m10_relationship_evidence_truncated,
                resource.aggregate_evidence_items_omitted > 0,
                resource.aggregate_evidence_references_omitted > 0,
            )
        )
        evidence_limited = (
            self.foundation.resource_assessment.assessment_completeness
            in {"evidence_limited", "evidence_limited_and_truncated"}
            or bool(self.foundation.source_response.abstentions)
        )
        expected_completeness = (
            "evidence_limited_and_truncated"
            if truncated and evidence_limited
            else "truncated"
            if truncated
            else "evidence_limited"
            if evidence_limited
            else "complete"
        )
        if resource.assessment_completeness != expected_completeness:
            raise ValueError("M10.3 assessment completeness is inconsistent")
        if resource.m10_relationship_evidence_truncated != (
            self.foundation.resource_assessment.relationship_comparisons_unevaluated > 0
            or self.foundation.resource_assessment.alias_analysis_truncated
        ):
            raise ValueError("M10.2 relationship truncation reporting is inconsistent")
        return self


def _count_evidence_reference_strings(value: object, field_name: str = "") -> int:
    if isinstance(value, BaseModel):
        return sum(
            _count_evidence_reference_strings(getattr(value, name), name)
            for name in type(value).model_fields
        )
    if isinstance(value, dict):
        return sum(
            _count_evidence_reference_strings(item, str(name))
            for name, item in value.items()
        )
    if isinstance(value, list):
        normalized_name = field_name.lower()
        is_reference_list = "evidence" in normalized_name and (
            "reference" in normalized_name
            or normalized_name.endswith(("_refs", "_ids", "_evidence"))
        )
        if is_reference_list and all(isinstance(item, str) for item in value):
            return len(value)
        return sum(_count_evidence_reference_strings(item) for item in value)
    return 0
