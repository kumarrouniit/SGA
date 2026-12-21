from typing import Literal

from pydantic import Field, model_validator

from sga.keyword_research_v2.schemas import (
    MAX_EVIDENCE_RECORDS,
    MAX_KEYWORD_CANDIDATES,
    KeywordResearchV2Response,
)
from sga.schemas import StrictModel

INTELLIGENCE_CONTRACT_VERSION = "2.1"
MAX_RELATIONSHIP_COMPARISONS = 20_000
MAX_CLUSTER_SIZE = 50
MAX_PAGE_MAPPINGS = MAX_KEYWORD_CANDIDATES * 10
MAX_TOTAL_OUTPUT_ITEMS = (
    MAX_KEYWORD_CANDIDATES
    + MAX_RELATIONSHIP_COMPARISONS
    + MAX_KEYWORD_CANDIDATES // 2
    + MAX_PAGE_MAPPINGS
)

IntentConfidence = Literal["high", "medium", "low", "insufficient"]
RelationshipKind = Literal[
    "exact_duplicate",
    "lexical_variant",
    "verified_alias",
    "related_entity_or_topic",
    "broader_concept",
    "narrower_concept",
    "potentially_related",
    "unrelated",
    "unknown",
]
MappingConfidence = Literal["high", "medium", "low", "insufficient"]


class IntentAssessmentV21(StrictModel):
    candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    original_labels: list[str] = Field(max_length=20)
    normalized_label: Literal[
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "local",
        "transactional",
        "mixed",
        "unknown",
    ]
    evidence_references: list[str] = Field(max_length=100)
    confidence: IntentConfidence
    status: Literal[
        "supplied_label",
        "conflicting_evidence",
        "ambiguous",
        "unavailable",
    ]
    limitations: list[str] = Field(min_length=1, max_length=10)
    model_advisory: str | None = Field(default=None, max_length=300)


class SemanticRelationshipV21(StrictModel):
    relationship_id: str = Field(pattern=r"^REL-[a-f0-9]{16}$")
    source_candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    target_candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    relationship: RelationshipKind
    evidence_references: list[str] = Field(max_length=100)
    rationale: str = Field(min_length=1, max_length=500)
    confidence: MappingConfidence
    equivalent_for_clustering: bool
    intent_compatible: Literal["compatible", "different", "unknown"]
    scope_compatible: Literal["compatible", "different", "unknown"]
    limitations: list[str] = Field(min_length=1, max_length=10)


class KeywordClusterV21(StrictModel):
    cluster_id: str = Field(pattern=r"^CLUSTER-[a-f0-9]{16}$")
    candidate_ids: list[str] = Field(min_length=2, max_length=MAX_CLUSTER_SIZE)
    normalized_terms: list[str] = Field(min_length=2, max_length=MAX_CLUSTER_SIZE)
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
    scope_market_id: str | None = None
    scope_language_code: str | None = None
    relationship_ids: list[str] = Field(min_length=1, max_length=MAX_CLUSTER_SIZE**2)
    rationale: str = Field(min_length=1, max_length=500)
    human_review_required: bool = True


class PageMappingIntelligenceV21(StrictModel):
    mapping_id: str = Field(pattern=r"^MAP-[a-f0-9]{16}$")
    candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    term: str = Field(min_length=1, max_length=200)
    canonical_target_page: str = Field(min_length=1, max_length=2048)
    role: Literal["primary", "supporting", "unassigned"]
    existing_m5_mapping_status: Literal["candidate", "not_assessed", "unavailable"]
    existing_m5_relevance_score: float | None = Field(default=None, ge=0, le=1)
    existing_m5_intent_compatibility: Literal["compatible", "different", "not_assessed"]
    page_purpose_evidence: list[str] = Field(max_length=100)
    content_evidence: list[str] = Field(max_length=100)
    anchor_evidence: list[str] = Field(max_length=100)
    market_language_compatibility: Literal[
        "compatible", "different", "unknown", "unsegmented"
    ]
    confidence: MappingConfidence
    recommendation: str = Field(min_length=1, max_length=300)
    limitations: list[str] = Field(min_length=1, max_length=10)


class _KeywordResearchIntelligenceBase(StrictModel):
    source_response: KeywordResearchV2Response
    intent_assessments: list[IntentAssessmentV21] = Field(
        max_length=MAX_KEYWORD_CANDIDATES
    )
    semantic_relationships: list[SemanticRelationshipV21] = Field(
        max_length=MAX_RELATIONSHIP_COMPARISONS
    )
    keyword_clusters: list[KeywordClusterV21] = Field(
        max_length=MAX_KEYWORD_CANDIDATES // 2
    )
    page_mappings: list[PageMappingIntelligenceV21] = Field(
        max_length=MAX_PAGE_MAPPINGS
    )
    relationship_comparisons_performed: int = Field(
        ge=0, le=MAX_RELATIONSHIP_COMPARISONS
    )
    relationship_comparisons_truncated: bool
    unavailable_evidence_references: list[str] = Field(max_length=MAX_EVIDENCE_RECORDS)
    warnings: list[str] = Field(max_length=100)
    limitations: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_reference_graph(self) -> "_KeywordResearchIntelligenceBase":
        evidence_ids = {
            item.evidence_id for item in self.source_response.evidence_records
        }
        candidate_ids = {
            item.candidate_id for item in self.source_response.keyword_topic_candidates
        }
        relationship_ids = {
            item.relationship_id for item in self.semantic_relationships
        }
        if len(relationship_ids) != len(self.semantic_relationships):
            raise ValueError("semantic relationship identifiers must be unique")
        if any(
            not set(item.evidence_references).issubset(evidence_ids)
            for item in self.semantic_relationships
        ):
            raise ValueError("relationships must cite source response evidence")
        if any(
            item.source_candidate_id not in candidate_ids
            or item.target_candidate_id not in candidate_ids
            or item.source_candidate_id == item.target_candidate_id
            for item in self.semantic_relationships
        ):
            raise ValueError("relationships must reference distinct source candidates")
        if any(
            not set(item.evidence_references).issubset(evidence_ids)
            for item in self.intent_assessments
        ):
            raise ValueError("intent assessments must cite source response evidence")
        if any(
            item.candidate_id not in candidate_ids for item in self.intent_assessments
        ):
            raise ValueError("intent assessments must reference source candidates")
        if any(
            item.candidate_id not in candidate_ids
            or item.canonical_target_page
            not in self.source_response.authorized_target_pages
            or not (
                set(item.page_purpose_evidence)
                | set(item.content_evidence)
                | set(item.anchor_evidence)
            ).issubset(evidence_ids)
            for item in self.page_mappings
        ):
            raise ValueError(
                "page mappings must reference authorized evidence and pages"
            )
        if any(
            not set(item.candidate_ids).issubset(candidate_ids)
            or not set(item.relationship_ids).issubset(relationship_ids)
            for item in self.keyword_clusters
        ):
            raise ValueError(
                "clusters must reference source candidates and relationships"
            )
        return self


class KeywordResearchV21Response(_KeywordResearchIntelligenceBase):
    contract_version: Literal["2.1"] = INTELLIGENCE_CONTRACT_VERSION


class ResourceAssessmentV22(StrictModel):
    relationship_comparisons_possible: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * (MAX_KEYWORD_CANDIDATES - 1) // 2,
    )
    relationship_comparisons_completed: int = Field(
        ge=0,
        le=MAX_RELATIONSHIP_COMPARISONS,
    )
    relationship_comparisons_unevaluated: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * (MAX_KEYWORD_CANDIDATES - 1) // 2,
    )
    alias_source_records_inspected: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    alias_source_records_uninspected: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    alias_evidence_records_accepted: int = Field(ge=0, le=500)
    alias_evidence_records_omitted: int | None = Field(
        default=None,
        ge=0,
        le=MAX_EVIDENCE_RECORDS,
    )
    alias_text_values_examined: int = Field(ge=0, le=50_000)
    alias_text_values_omitted: int | None = Field(
        default=None,
        ge=0,
        le=MAX_EVIDENCE_RECORDS * 101,
    )
    alias_lookup_operations: int = Field(ge=0, le=80_000)
    alias_reference_candidates_inspected: int = Field(ge=0, le=8_000_000)
    alias_analysis_truncated: bool
    cluster_admission_checks: int = Field(ge=0, le=125_000)
    cluster_member_checks: int = Field(ge=0, le=1_000_000)
    cluster_candidates_omitted: int = Field(ge=0, le=MAX_KEYWORD_CANDIDATES)
    cluster_work_limit_reached: bool
    cluster_size_limit_reached: bool
    cluster_size_membership_checks_omitted: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * (MAX_KEYWORD_CANDIDATES // 2),
    )
    mapping_opportunities_possible: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * 20,
    )
    mapping_opportunities_completed: int = Field(ge=0, le=MAX_PAGE_MAPPINGS)
    mapping_opportunities_omitted: int = Field(
        ge=0,
        le=MAX_KEYWORD_CANDIDATES * 20,
    )
    mapping_evidence_reference_checks: int = Field(ge=0, le=520_000)
    mapping_limits_reached: bool
    evidence_references_processed: int = Field(ge=0, le=4_000_000)
    generated_output_items: int = Field(ge=0, le=MAX_TOTAL_OUTPUT_ITEMS)
    assessment_completeness: Literal[
        "complete",
        "evidence_limited",
        "truncated",
        "evidence_limited_and_truncated",
    ]


class KeywordResearchV22Response(_KeywordResearchIntelligenceBase):
    contract_version: Literal["2.2"] = "2.2"
    resource_assessment: ResourceAssessmentV22

    @model_validator(mode="after")
    def validate_resource_assessment(self) -> "KeywordResearchV22Response":
        resource = self.resource_assessment
        candidate_count = len(self.source_response.keyword_topic_candidates)
        possible_relationships = candidate_count * (candidate_count - 1) // 2
        if (
            resource.relationship_comparisons_possible != possible_relationships
            or resource.relationship_comparisons_completed
            != len(self.semantic_relationships)
            or resource.relationship_comparisons_completed
            + resource.relationship_comparisons_unevaluated
            != possible_relationships
            or self.relationship_comparisons_truncated
            != (resource.relationship_comparisons_unevaluated > 0)
        ):
            raise ValueError("resource relationship counts are inconsistent")
        evidence_by_id = {
            item.evidence_id: item for item in self.source_response.evidence_records
        }
        possible_mappings = 0
        for candidate in self.source_response.keyword_topic_candidates:
            source_record = evidence_by_id.get(candidate.evidence_ids[0])
            if source_record is None or source_record.ownership != "first_party":
                continue
            possible_mappings += len(
                set(candidate.associated_page_urls)
                | {mapping.page_url for mapping in candidate.m5_page_mappings}
            )
        if (
            resource.mapping_opportunities_possible != possible_mappings
            or resource.mapping_opportunities_completed != len(self.page_mappings)
            or resource.mapping_opportunities_completed
            + resource.mapping_opportunities_omitted
            != possible_mappings
        ):
            raise ValueError("resource mapping counts are inconsistent")
        expected_output_count = (
            len(self.intent_assessments)
            + len(self.semantic_relationships)
            + len(self.keyword_clusters)
            + len(self.page_mappings)
        )
        if resource.generated_output_items != expected_output_count:
            raise ValueError("resource output count is inconsistent")
        work_truncated = (
            resource.relationship_comparisons_unevaluated > 0
            or resource.alias_analysis_truncated
            or resource.cluster_work_limit_reached
            or resource.cluster_size_limit_reached
            or resource.mapping_limits_reached
        )
        evidence_limited = (
            bool(self.unavailable_evidence_references)
            or self.source_response.evidence_completeness
            != "complete_for_declared_inputs"
        )
        expected_completeness = (
            "evidence_limited_and_truncated"
            if work_truncated and evidence_limited
            else "truncated"
            if work_truncated
            else "evidence_limited"
            if evidence_limited
            else "complete"
        )
        if resource.assessment_completeness != expected_completeness:
            raise ValueError("resource completeness does not match observed limits")
        if resource.cluster_work_limit_reached != (
            resource.cluster_candidates_omitted > 0
        ):
            raise ValueError("resource cluster work counts are inconsistent")
        if resource.cluster_size_limit_reached != (
            resource.cluster_size_membership_checks_omitted > 0
        ):
            raise ValueError("resource cluster size counts are inconsistent")
        if resource.mapping_limits_reached != (
            resource.mapping_opportunities_omitted > 0
        ):
            raise ValueError("resource mapping limit flag is inconsistent")
        return self
