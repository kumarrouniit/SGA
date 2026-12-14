from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.crawler.urls import canonical_public_url
from sga.onpage_audit.schemas import OnPageAuditResponse
from sga.schemas import StrictModel

ClaimType = Literal[
    "identity",
    "url",
    "text",
    "contact",
    "address",
    "date",
    "image",
    "social_profile",
    "navigation",
    "question",
    "answer",
    "instruction",
    "rating",
    "review",
    "relationship",
    "other",
]
SemanticLimitation = Literal[
    "This advisory is interpretive, is not independent factual verification, and requires human review."
]


class StructuredDataAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    onpage_evidence: OnPageAuditResponse | None = None
    advanced_content_evidence: AdvancedContentAuditResponse | None = None
    use_claude_semantics: bool = False

    @model_validator(mode="after")
    def require_one_source(self) -> "StructuredDataAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        if (
            self.onpage_evidence is not None
            or self.advanced_content_evidence is not None
        ):
            if self.crawl_evidence is None:
                raise ValueError(
                    "M4A/M6 evidence requires the exact saved crawl_evidence input"
                )
            validate_related_audit_scope(
                self.crawl_evidence,
                self.onpage_evidence,
                self.advanced_content_evidence,
            )
        return self


def validate_related_audit_scope(
    crawl: CrawlResponse,
    onpage: OnPageAuditResponse | None,
    advanced: AdvancedContentAuditResponse | None,
) -> None:
    try:
        requested = canonical_public_url(crawl.requested_url)
        page_urls = {canonical_public_url(str(page.final_url)) for page in crawl.pages}
        latest_source = max(
            (page.fetched_at for page in crawl.pages),
            default=crawl.completed_at,
        )
        if latest_source is not None and (
            latest_source.tzinfo is None or latest_source.utcoffset() is None
        ):
            raise ValueError("crawl evidence timestamps must be timezone-aware")

        def validate_urls(audit_requested_url: str, urls: list[str]) -> None:
            if canonical_public_url(audit_requested_url) != requested:
                raise ValueError(
                    "related audit requested_url does not match crawl scope"
                )
            if any(canonical_public_url(url) not in page_urls for url in urls):
                raise ValueError("related audit contains a URL outside crawl evidence")

        if onpage is not None:
            validate_urls(
                onpage.requested_url,
                [
                    *(str(item.url) for item in onpage.page_statistics),
                    *(item.affected_url for item in onpage.findings),
                    *(item.url for item in onpage.keyword_assessments),
                    *(item.url for item in onpage.intent_assessments),
                ],
            )
            if (
                onpage.audited_at.tzinfo is None
                or onpage.audited_at.utcoffset() is None
                or latest_source is not None
                and onpage.audited_at < latest_source
            ):
                raise ValueError(
                    "M4A audit timestamp predates or lacks crawl provenance"
                )
            page_times = {
                canonical_public_url(str(page.final_url)): page.fetched_at
                for page in crawl.pages
            }
            for finding in onpage.findings:
                finding_time = finding.timestamp
                page_time = page_times[canonical_public_url(finding.affected_url)]
                if (
                    finding_time.tzinfo is None
                    or finding_time.utcoffset() is None
                    or finding_time < page_time
                    or finding_time > onpage.audited_at
                ):
                    raise ValueError(
                        "M4A finding timestamp is outside crawl provenance"
                    )

        if advanced is not None:
            validate_urls(
                advanced.requested_url,
                [
                    *(item.url for item in advanced.profiles),
                    *(item.affected_url for item in advanced.findings),
                    *(item.affected_url for item in advanced.interview_briefs),
                    *(item.url for item in advanced.engagement_observations),
                    *(item.url for item in advanced.snippet_assessments),
                    *(item.url for item in advanced.trust_assessments),
                    *(item.url for item in advanced.integrated_evidence),
                    *(item.affected_url for item in advanced.semantic_advisories),
                ],
            )
            if (
                advanced.audited_at.tzinfo is None
                or advanced.audited_at.utcoffset() is None
                or latest_source is not None
                and advanced.audited_at < latest_source
            ):
                raise ValueError(
                    "M6 audit timestamp predates or lacks crawl provenance"
                )
    except (UrlRejected, ValueError) as exc:
        raise ValueError(f"related audit evidence is invalid: {exc}") from exc


class StructuredDataEntity(StrictModel):
    entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    source_page_url: str = Field(min_length=1, max_length=2048)
    observed_at: datetime
    syntax_format: Literal["json_ld", "microdata", "rdfa"]
    source_refs: list[str] = Field(min_length=1, max_length=40)
    types: list[str] = Field(min_length=1, max_length=20)
    schema_context_supported: bool = True
    identifier: str | None = Field(default=None, max_length=2048)
    properties: dict[str, JsonValue] = Field(max_length=100)
    property_evidence_refs: dict[str, list[str]] = Field(max_length=100)

    @model_validator(mode="after")
    def property_provenance_matches_properties(self) -> "StructuredDataEntity":
        if set(self.properties) != set(self.property_evidence_refs):
            raise ValueError(
                "Every normalized property must have matching source evidence"
            )
        if any(
            not refs or any(reference not in self.source_refs for reference in refs)
            for refs in self.property_evidence_refs.values()
        ):
            raise ValueError(
                "Property evidence must reference the entity source blocks"
            )
        return self


class StructuredDataEvidenceSufficiency(StrictModel):
    complete_for_captured_formats: bool
    pages_with_extraction: int = Field(ge=0, le=10)
    pages_with_markup: int = Field(ge=0, le=10)
    pages_with_truncated_markup: int = Field(ge=0, le=10)
    pages_without_markup_source: int = Field(ge=0, le=10)
    explanation: str = Field(min_length=1, max_length=1000)


class StructuredDataClaimObservation(StrictModel):
    source: str = Field(min_length=1, max_length=80)
    source_ref: str = Field(min_length=1, max_length=200)
    observed_value: str = Field(max_length=1000)
    observed_at: datetime


class StructuredDataClaimAssessment(StrictModel):
    claim_id: str = Field(pattern=r"^SDCLAIM-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    rule_version: str = Field(min_length=1, max_length=80)
    source_page_url: str = Field(min_length=1, max_length=2048)
    entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    property_path: str = Field(min_length=1, max_length=500)
    claim_type: ClaimType
    claim_value: JsonValue
    status: Literal[
        "supported",
        "conflicting_evidence",
        "review_required",
        "not_assessed",
    ]
    evidence_sufficiency: Literal["sufficient", "partial", "unavailable"]
    evidence_refs: list[str] = Field(min_length=1, max_length=20)
    related_module_refs: list[str] = Field(default_factory=list, max_length=20)
    supporting_observations: list[StructuredDataClaimObservation] = Field(max_length=20)
    contradictory_observations: list[StructuredDataClaimObservation] = Field(
        max_length=20
    )
    limitations: list[str] = Field(max_length=10)
    human_review_required: Literal[True] = True
    recommendation: str = Field(min_length=1, max_length=1000)
    acceptance_test: str = Field(min_length=1, max_length=500)
    timestamp: datetime


class StructuredDataFinding(StrictModel):
    finding_id: str = Field(pattern=r"^SD-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    rule_version: str = Field(default="m8.1-local-1", min_length=1, max_length=80)
    rule_reference_url: str | None = Field(default=None, max_length=2048)
    category: Literal[
        "syntax_error",
        "vocabulary_warning",
        "vocabulary_error",
        "google_feature",
        "google_required_property_missing",
        "google_recommended_property_missing",
        "google_feature_not_supported",
        "content_inconsistency",
        "content_verification_required",
        "not_assessed",
        "unavailable",
    ]
    status: Literal["confirmed", "advisory", "unavailable"]
    affected_url: str = Field(min_length=1, max_length=2048)
    entity_id: str | None = Field(
        default=None,
        pattern=r"^ENTITY-[a-f0-9]{16}$",
    )
    source_location: str | None = Field(default=None, max_length=500)
    title: str = Field(min_length=1, max_length=160)
    observed: str = Field(min_length=1, max_length=2000)
    rationale: str = Field(default="", max_length=1000)
    evidence_refs: list[str] = Field(min_length=1, max_length=20)
    recommendation: str = Field(min_length=1, max_length=1000)
    severity: Literal["error", "warning", "info"] = "info"
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    acceptance_test: str = Field(
        default="Review the cited evidence and rule definition before acting.",
        min_length=1,
        max_length=500,
    )
    human_review_required: bool = True
    timestamp: datetime
    limitations: list[str] = Field(max_length=10)


class StructuredDataUnavailableCheck(StrictModel):
    check_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    affected_url: str = Field(min_length=1, max_length=2048)
    reason: str = Field(min_length=1, max_length=500)


class StructuredDataSemanticAdvisory(StrictModel):
    affected_url: str = Field(min_length=1, max_length=2048)
    entity_id: str | None = Field(
        default=None,
        pattern=r"^ENTITY-[a-f0-9]{16}$",
    )
    finding_type: Literal[
        "identity",
        "service_description",
        "article",
        "navigation",
        "faq",
        "rating",
        "relationship",
        "other",
    ] = "other"
    summary: str = Field(min_length=1, max_length=400)
    recommendation: Literal[
        "Have an editor compare the cited evidence.",
        "Have an editor verify the cited evidence.",
        "Ask a subject-matter expert to review the cited evidence.",
        "Research this question before taking action.",
    ] = "Have an editor compare the cited evidence."
    evidence_refs: list[str] = Field(min_length=1, max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    limitations: list[SemanticLimitation] = Field(min_length=1, max_length=1)
    human_review_required: Literal[True] = True


class StructuredDataSemanticOutput(StrictModel):
    findings: list[StructuredDataSemanticAdvisory] = Field(max_length=50)
    limitations: list[SemanticLimitation] = Field(min_length=1, max_length=1)


class StructuredDataSemanticFinding(StructuredDataSemanticAdvisory):
    finding_id: str = Field(pattern=r"^SD-[a-f0-9]{16}$")


class SemanticModelMetadata(StrictModel):
    task_category: Literal["content_evaluation", "complex_strategy"]
    tier: Literal["balanced", "advanced"]
    model_id: str = Field(min_length=1, max_length=120)
    effort: Literal["low", "medium", "high", "max"]
    estimated_cost_usd: float = Field(ge=0.0)
    reconciled_cost_usd: float | None = Field(default=None, ge=0.0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    retry_count: int = Field(default=0, ge=0)


class StructuredDataAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^SDAUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_audited: int = Field(ge=0, le=10)
    evidence_sufficiency: StructuredDataEvidenceSufficiency
    entities: list[StructuredDataEntity] = Field(max_length=1000)
    claim_assessments: list[StructuredDataClaimAssessment] = Field(
        default_factory=list,
        max_length=5000,
    )
    findings: list[StructuredDataFinding] = Field(max_length=5000)
    unavailable_checks: list[StructuredDataUnavailableCheck] = Field(max_length=100)
    semantic_analysis_status: Literal["not_requested", "completed", "unavailable"] = (
        "not_requested"
    )
    semantic_model: SemanticModelMetadata | None = None
    semantic_findings: list[StructuredDataSemanticFinding] = Field(
        default_factory=list,
        max_length=100,
    )
    limitations: list[str] = Field(default_factory=list, max_length=20)
    summary: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_semantic_response(self) -> "StructuredDataAuditResponse":
        if self.semantic_analysis_status == "completed" and self.semantic_model is None:
            raise ValueError("completed semantic analysis requires model metadata")
        if self.semantic_analysis_status != "completed" and self.semantic_findings:
            raise ValueError("semantic findings require completed semantic analysis")
        return self
