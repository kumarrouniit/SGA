from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.schemas import StrictModel


class TechnicalAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None

    @model_validator(mode="after")
    def require_one_evidence_source(self) -> "TechnicalAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        return self


class FindingEvidence(StrictModel):
    source: str = Field(min_length=1, max_length=100)
    observed: str = Field(max_length=2000)


class TechnicalFinding(StrictModel):
    issue_id: str = Field(pattern=r"^SEO-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    affected_url: str = Field(min_length=1, max_length=2048)
    status: Literal["verified", "advisory", "unverified"]
    priority: Literal["critical", "high", "medium", "low", "info"]
    priority_justification: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=160)
    evidence: list[FindingEvidence] = Field(min_length=1, max_length=20)
    recommendation: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(ge=0, le=1)
    timestamp: datetime
    limitations: list[str] = Field(max_length=10)
    suggested_acceptance_test: str = Field(min_length=1, max_length=1000)


class UnavailableCheck(StrictModel):
    check_id: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,79}$")
    reason: str = Field(min_length=1, max_length=500)


class TechnicalAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_audited: int = Field(ge=0, le=10)
    findings: list[TechnicalFinding] = Field(max_length=7000)
    unavailable_checks: list[UnavailableCheck] = Field(max_length=20)
    summary: str = Field(min_length=1, max_length=2000)
