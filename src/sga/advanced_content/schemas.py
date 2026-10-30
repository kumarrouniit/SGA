from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.link_audit.schemas import LinkAuditResponse
from sga.onpage_audit.schemas import OnPageAuditResponse
from sga.schemas import StrictModel
from sga.technical_audit.schemas import TechnicalAuditResponse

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
    landing_expectation: str | None = Field(default=None, max_length=300)
    required_topics: list[str] = Field(default_factory=list, max_length=20)


class SnippetFormatObservation(StrictModel):
    format: Literal[
        "definition",
        "direct_answer",
        "question_answer",
        "numbered_steps",
        "list",
        "comparison_table",
    ]
    observed_text: str = Field(min_length=1, max_length=500)
    heading: str | None = Field(default=None, max_length=200)
    source: str = Field(min_length=1, max_length=100)


class SnippetEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    source: str = Field(min_length=1, max_length=100)
    target_queries: list[str] = Field(default_factory=list, max_length=20)
    formats: list[SnippetFormatObservation] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def timestamp_is_aware(self) -> "SnippetEvidence":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("snippet observed_at must include a timezone")
        return self


class ViewportEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    viewport_width: int = Field(ge=200, le=10000)
    viewport_height: int = Field(ge=200, le=10000)
    visible_text: str = Field(min_length=1, max_length=3000)
    source: str = Field(min_length=1, max_length=100)
    hero_message: str | None = Field(default=None, max_length=500)
    visible_heading: str | None = Field(default=None, max_length=300)
    primary_cta_text: str | None = Field(default=None, max_length=200)
    primary_cta_visible: bool | None = None
    below_fold_headings: list[str] = Field(default_factory=list, max_length=50)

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


class TrustEvidence(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    evidence_id: str = Field(min_length=1, max_length=100)
    category: Literal[
        "firsthand_experience",
        "expertise",
        "author_transparency",
        "company_transparency",
        "source_credibility",
        "claim_support",
        "credential",
    ]
    statement: str = Field(min_length=1, max_length=2000)
    source_name: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    approval_status: Literal["draft", "human_approved"]

    @model_validator(mode="after")
    def timestamp_is_aware(self) -> "TrustEvidence":
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("trust evidence observed_at must include a timezone")
        return self


class AdvancedContentAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    onpage_evidence: OnPageAuditResponse | None = None
    technical_evidence: TechnicalAuditResponse | None = None
    link_evidence: LinkAuditResponse | None = None
    keyword_evidence: KeywordAuditResponse | None = None
    page_purposes: list[PagePurpose] = Field(default_factory=list, max_length=10)
    viewport_evidence: list[ViewportEvidence] = Field(
        default_factory=list, max_length=10
    )
    snippet_evidence: list[SnippetEvidence] = Field(default_factory=list, max_length=10)
    engagement_evidence: list[EngagementEvidence] = Field(
        default_factory=list,
        max_length=100,
    )
    subject_matter_evidence: list[SubjectMatterEvidence] = Field(
        default_factory=list,
        max_length=100,
    )
    trust_evidence: list[TrustEvidence] = Field(default_factory=list, max_length=100)
    use_claude_semantics: bool = False

    @model_validator(mode="after")
    def validate_sources_and_consistency(self) -> "AdvancedContentAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        if self.crawl_evidence is None:
            return self

        crawl = self.crawl_evidence
        urls = [
            crawl.requested_url,
            *(str(item) for item in crawl.sitemap_urls),
            *(str(item) for item in crawl.site_discovery_urls),
        ]
        for page in crawl.pages:
            urls.extend(
                [
                    str(page.final_url),
                    str(page.requested_url) if page.requested_url else "",
                    str(page.canonical_url) if page.canonical_url else "",
                    *page.canonical_declarations,
                ]
            )
            for redirect in page.redirects:
                urls.extend([str(redirect.source_url), str(redirect.destination_url)])
            for link in (*page.internal_links, *page.outbound_links):
                urls.append(str(link.url))
                if link.raw_destination:
                    urls.append(link.raw_destination)
            urls.extend(str(image.url) for image in page.images)
            urls.extend(
                str(markup.source_page_url) for markup in page.structured_data_markup
            )
        urls.extend(failure.url for failure in crawl.failures)
        if any(
            (parsed := urlsplit(url)).username is not None
            or parsed.password is not None
            for url in urls
            if url
        ):
            raise ValueError("crawl evidence URLs must not contain credentials")

        page_urls = {str(page.final_url) for page in self.crawl_evidence.pages}
        for item in (
            *self.page_purposes,
            *self.viewport_evidence,
            *self.snippet_evidence,
            *self.engagement_evidence,
            *self.subject_matter_evidence,
            *self.trust_evidence,
        ):
            if item.url not in page_urls:
                raise ValueError(
                    "optional evidence must reference a supplied crawl page"
                )
        crawl_time = self.crawl_evidence.completed_at
        if self.onpage_evidence is not None:
            if self.onpage_evidence.requested_url != self.crawl_evidence.requested_url:
                raise ValueError("on-page context must match the primary crawl request")
            if crawl_time and self.onpage_evidence.audited_at < crawl_time:
                raise ValueError("on-page audit predates the primary crawl")
            if any(
                finding.affected_url not in page_urls
                for finding in self.onpage_evidence.findings
            ):
                raise ValueError("on-page findings must reference supplied crawl pages")
        if self.technical_evidence is not None:
            if (
                self.technical_evidence.requested_url
                != self.crawl_evidence.requested_url
            ):
                raise ValueError(
                    "technical context must match the primary crawl request"
                )
            if crawl_time and self.technical_evidence.audited_at < crawl_time:
                raise ValueError("technical audit predates the primary crawl")
            if any(
                finding.affected_url not in page_urls
                for finding in self.technical_evidence.findings
            ):
                raise ValueError(
                    "technical findings must reference supplied crawl pages"
                )
        if self.link_evidence is not None:
            if self.link_evidence.requested_url != self.crawl_evidence.requested_url:
                raise ValueError("link context must match the primary crawl request")
            if crawl_time and self.link_evidence.audited_at < crawl_time:
                raise ValueError("link audit predates the primary crawl")
            page_by_url = {
                str(page.final_url): page for page in self.crawl_evidence.pages
            }
            for observation in self.link_evidence.observations:
                source_page = page_by_url.get(observation.source_url)
                if source_page is None:
                    raise ValueError(
                        "link observations must originate on supplied crawl pages"
                    )
                if observation.provenance.page_fetched_at != source_page.fetched_at:
                    raise ValueError(
                        "link observation timestamp does not match the primary crawl"
                    )
                if crawl_time and observation.provenance.crawl_timestamp != crawl_time:
                    raise ValueError(
                        "link observation crawl timestamp does not match the primary crawl"
                    )
        if self.keyword_evidence is not None:
            if self.keyword_evidence.requested_url != self.crawl_evidence.requested_url:
                raise ValueError("keyword context must match the primary crawl request")
            if crawl_time and self.keyword_evidence.audited_at < crawl_time:
                raise ValueError("keyword audit predates the primary crawl")
            if any(
                url not in page_urls
                for item in self.keyword_evidence.page_mappings
                for url in (item.page_url,)
            ):
                raise ValueError(
                    "keyword page mappings must reference supplied crawl pages"
                )
            keyword_urls = [
                *(
                    url
                    for item in self.keyword_evidence.keywords
                    for url in item.page_urls
                ),
                *(
                    url
                    for item in self.keyword_evidence.keyword_clusters
                    for url in item.evidence_page_urls
                ),
                *(
                    url
                    for item in self.keyword_evidence.semantic_entities
                    for url in item.page_urls
                ),
                *(
                    url
                    for item in self.keyword_evidence.model_inferred_entity_candidates
                    for url in item.source_page_urls
                ),
                *(
                    url
                    for item in self.keyword_evidence.topic_gaps
                    for url in item.page_urls
                ),
                *(
                    url
                    for item in self.keyword_evidence.topic_cluster_plans
                    for url in item.relevant_existing_pages
                ),
                *(
                    url
                    for item in self.keyword_evidence.cannibalization_candidates
                    for url in item.page_urls
                ),
            ]
            if any(url not in page_urls for url in keyword_urls):
                raise ValueError("keyword evidence must reference supplied crawl pages")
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
    estimated_reading_ease: float | None = Field(default=None, ge=-100, le=120)
    long_sentence_count: int = Field(default=0, ge=0)
    repeated_passage_groups: int = Field(ge=0, le=1000)
    topic_coverage_status: Literal[
        "supported_for_supplied_scope",
        "candidate_gaps",
        "not_assessed",
    ] = "not_assessed"
    covered_required_topics: list[str] = Field(default_factory=list, max_length=20)
    missing_required_topics: list[str] = Field(default_factory=list, max_length=20)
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


class SnippetAssessment(StrictModel):
    url: str = Field(max_length=2048)
    target_query: str = Field(min_length=1, max_length=100)
    observed_formats: list[str] = Field(max_length=6)
    heading_query_alignment: Literal["aligned", "not_observed", "not_assessed"]
    status: Literal["observed", "candidate_gap", "unavailable"]
    limitation: str = Field(min_length=1, max_length=500)


class TrustAssessment(StrictModel):
    url: str = Field(max_length=2048)
    observed_categories: list[str] = Field(max_length=7)
    categories_not_assessed: list[str] = Field(max_length=7)
    evidence_ids: list[str] = Field(max_length=20)
    assessment_limit: Literal["qualitative_no_score"] = "qualitative_no_score"


class IntegratedEvidenceReference(StrictModel):
    module: Literal["M2", "M3", "M4A", "M4B", "M5"]
    reference: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    summary: str = Field(min_length=1, max_length=500)


class SemanticContentAdvisory(StrictModel):
    affected_url: str = Field(max_length=2048)
    dimension: Literal[
        "content_depth",
        "readability",
        "intent_alignment",
        "viewport",
        "snippet",
        "topic_coverage",
        "trust_evidence",
        "generic_language",
        "internal_links",
        "other",
    ] = "other"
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
    snippet_assessments: list[SnippetAssessment] = Field(max_length=100)
    trust_assessments: list[TrustAssessment] = Field(max_length=10)
    integrated_evidence: list[IntegratedEvidenceReference] = Field(max_length=3000)
    semantic_advisories: list[SemanticContentAdvisory] = Field(max_length=20)
    semantic_analysis_status: Literal[
        "not_requested",
        "completed",
        "unavailable",
        "not_assessed",
    ]
    summary: str = Field(min_length=1, max_length=2000)
