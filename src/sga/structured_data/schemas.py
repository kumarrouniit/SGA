from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.schemas import StrictModel


class StructuredDataAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None

    @model_validator(mode="after")
    def require_one_source(self) -> "StructuredDataAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        return self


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


class StructuredDataAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^SDAUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_audited: int = Field(ge=0, le=10)
    evidence_sufficiency: StructuredDataEvidenceSufficiency
    entities: list[StructuredDataEntity] = Field(max_length=1000)
    findings: list[StructuredDataFinding] = Field(max_length=5000)
    unavailable_checks: list[StructuredDataUnavailableCheck] = Field(max_length=100)
    summary: str = Field(min_length=1, max_length=2000)
