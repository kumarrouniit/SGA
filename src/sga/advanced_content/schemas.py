from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.onpage_audit.schemas import OnPageAuditResponse
from sga.schemas import StrictModel

ContentDecision = Literal[
    "KEEP",
    "EXPAND",
    "SHORTEN",
    "UPDATE",
    "RESTRUCTURE",
    "CONSOLIDATE",
    "NEEDS_HUMAN_REVIEW",
]
ReviewStatus = Literal["pending_human_review", "not_applicable"]
EvidenceStatus = Literal["observed", "inferred", "human_supplied"]
SearchIntent = Literal[
    "informational",
    "navigational",
    "commercial",
    "transactional",
    "mixed",
    "unknown",
]


class PagePurpose(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    purpose: str = Field(min_length=1, max_length=300)
    target_intent: SearchIntent | None = None
    supplied_by: str = Field(min_length=1, max_length=100)


class ViewportEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    viewport_width: int = Field(ge=200, le=10000)
    viewport_height: int = Field(ge=200, le=10000)
    visible_text: str = Field(min_length=1, max_length=3000)
    source: str = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def timestamp_is_aware(self) -> "ViewportEvidence":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("viewport observed_at must include a timezone")
        return self


class EngagementEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    source: str = Field(min_length=1, max_length=100)
    metric_name: Literal["engagement_rate", "time_on_page_seconds", "bounce_rate"]
    value: float = Field(ge=0, le=1_000_000)
    unit: str = Field(min_length=1, max_length=40)
    comparison_context: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def timestamp_is_aware(self) -> "EngagementEvidence":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("engagement observed_at must include a timezone")
        return self


class SubjectMatterEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    evidence_id: str = Field(min_length=1, max_length=100)
    statement: str = Field(min_length=1, max_length=2000)
    source_name: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    approval_status: Literal["draft", "human_approved"]

    @model_validator(mode="after")
    def timestamp_is_aware(self) -> "SubjectMatterEvidence":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("subject-matter observed_at must include a timezone")
        return self


class AdvancedContentAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    onpage_evidence: OnPageAuditResponse | None = None
    keyword_evidence: KeywordAuditResponse | None = None
    page_purposes: list[PagePurpose] = Field(default_factory=list, max_length=10)
    viewport_evidence: list[ViewportEvidence] = Field(default_factory=list, max_length=10)
    engagement_evidence: list[EngagementEvidence] = Field(
        default_factory=list,
        max_length=100,
    )
    subject_matter_evidence: list[SubjectMatterEvidence] = Field(
        default_factory=list,
        max_length=100,
    )
    use_claude_semantics: bool = False

    @model_validator(mode="after")
    def validate_sources_and_consistency(self) -> "AdvancedContentAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        if self.crawl_evidence is None:
            return self

        page_urls = {str(page.final_url) for page in self.crawl_evidence.pages}
        for item in (
            *self.page_purposes,
            *self.viewport_evidence,
            *self.engagement_evidence,
            *self.subject_matter_evidence,
        ):
            if item.url not in page_urls:
                raise ValueError("optional evidence must reference a supplied crawl page")
        if (
            self.onpage_evidence is not None
            and self.onpage_evidence.requested_url != self.crawl_evidence.requested_url
        ):
            raise ValueError("on-page context must match the primary crawl request")
        if (
            self.keyword_evidence is not None
            and self.keyword_evidence.requested_url != self.crawl_evidence.requested_url
        ):
            raise ValueError("keyword context must match the primary crawl request")
        return self


class ContentEvidence(StrictModel):
    reference: str = Field(min_length=1, max_length=200)
    observed: str = Field(max_length=1000)
    provenance: str = Field(min_length=1, max_length=200)


class AdvancedContentFinding(StrictModel):
    finding_id: str = Field(pattern=r"^M6-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^M6_[A-Z0-9_]{2,70}$")
    affected_url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=160)
    status: EvidenceStatus
    priority: Literal["high", "medium", "low", "info"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[ContentEvidence] = Field(min_length=1, max_length=10)
    decision: ContentDecision
    rationale: str = Field(min_length=1, max_length=500)
    recommendation: str = Field(min_length=1, max_length=1000)
    limitations: list[str] = Field(max_length=10)
    missing_information: list[str] = Field(max_length=10)
    acceptance_tests: list[str] = Field(min_length=1, max_length=10)
    human_review_required: bool = True
    review_status: ReviewStatus = "pending_human_review"


class PageContentProfile(StrictModel):
    url: str = Field(max_length=2048)
    evidence_status: Literal["available", "partial", "unavailable"]
    main_content_source: str = Field(max_length=40)
    word_count: int = Field(ge=0)
    heading_count: int = Field(ge=0, le=100)
    h1_count: int = Field(ge=0, le=100)
    section_count: int = Field(ge=0, le=100)
    paragraph_count: int = Field(ge=0, le=10000)
    sentence_count: int = Field(ge=0)
    average_sentence_words: float = Field(ge=0)
    repeated_passage_groups: int = Field(ge=0, le=1000)
    inferred_page_type: str = Field(min_length=1, max_length=100)
    inferred_intent: SearchIntent
    intent_confidence: float = Field(ge=0, le=1)
    provisional_decision: ContentDecision
    decision_rationale: str = Field(min_length=1, max_length=500)


class UnavailableContentCheck(StrictModel):
    check_id: str = Field(pattern=r"^M6_[A-Z0-9_]{2,70}$")
    status: Literal["not_assessed", "unavailable"]
    reason: str = Field(min_length=1, max_length=500)


class ExpertQuestion(StrictModel):
    question: str = Field(min_length=1, max_length=500)
    evidence_gap: str = Field(min_length=1, max_length=300)
    draft_only: Literal[True] = True


class ExpertInterviewBrief(StrictModel):
    affected_url: str = Field(max_length=2048)
    questions: list[ExpertQuestion] = Field(max_length=20)
    requested_proof_points: list[str] = Field(max_length=20)
    source_material_to_request: list[str] = Field(max_length=20)
    human_approval_required: Literal[True] = True


class EngagementObservation(StrictModel):
    url: str = Field(max_length=2048)
    observed_at: datetime
    source: str = Field(min_length=1, max_length=100)
    metric_name: Literal["engagement_rate", "time_on_page_seconds", "bounce_rate"]
    value: float = Field(ge=0, le=1_000_000)
    unit: str = Field(min_length=1, max_length=40)


class SemanticContentAdvisory(StrictModel):
    affected_url: str = Field(max_length=2048)
    advisory: str = Field(min_length=1, max_length=500)
    evidence_references: list[str] = Field(min_length=1, max_length=5)
    draft_only: Literal[True] = True
    human_review_required: Literal[True] = True


class AdvancedContentAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^M6-AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_analyzed: int = Field(ge=0, le=10)
    profiles: list[PageContentProfile] = Field(max_length=10)
    findings: list[AdvancedContentFinding] = Field(max_length=5000)
    unavailable_checks: list[UnavailableContentCheck] = Field(max_length=100)
    interview_briefs: list[ExpertInterviewBrief] = Field(max_length=10)
    engagement_observations: list[EngagementObservation] = Field(max_length=100)
    semantic_advisories: list[SemanticContentAdvisory] = Field(max_length=20)
    semantic_analysis_status: Literal[
        "not_requested",
        "completed",
        "unavailable",
        "not_assessed",
    ]
    summary: str = Field(min_length=1, max_length=2000)
