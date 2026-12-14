"""Canonical specialist inventory and validated dashboard evidence submissions."""

import sys
from typing import Literal
from uuid import UUID

from pydantic import Field, PrivateAttr, model_validator

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.auth.property_access import crawl_property_urls
from sga.backlink_audit.schemas import BacklinkAuditRequest
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.performance.schemas import PerformanceAuditRequest
from sga.schemas import StrictModel


class KeywordResearchV23RequestEnvelope(StrictModel):
    request: KeywordResearchV2Request
    m5: KeywordAuditResponse | None = None
    m6: AdvancedContentAuditResponse | None = None
    m7: CompetitorAuditResponse | None = None
    m7_request: CompetitorAuditRequest | None = None

    @model_validator(mode="after")
    def m7_requires_source_request(self) -> "KeywordResearchV23RequestEnvelope":
        if self.m7 is not None and self.m7_request is None:
            raise ValueError("M7 response requires its source request")
        return self


CONTRACTS = {
    "competitors": CompetitorAuditRequest,
    "backlinks": BacklinkAuditRequest,
    "performance": PerformanceAuditRequest,
    "research": KeywordResearchV23RequestEnvelope,
}
CRAWL_MODULES = {
    "technical": "Technical SEO",
    "onpage": "On-page",
    "links": "Internal links",
    "keywords": "Keywords",
    "content": "Advanced content",
    "structured": "Structured data",
}
EVIDENCE_MODULES = {
    "competitors": (
        "Competitor intelligence",
        "Supply first-party crawl evidence, target services, audiences, markets and competitor page evidence.",
    ),
    "backlinks": (
        "Backlink intelligence",
        "Supply dated backlink observations or provider snapshots with destination URLs for this property.",
    ),
    "performance": (
        "Performance",
        "Supply saved Lighthouse, PageSpeed or field evidence using the request schema. Missing measurements remain unavailable.",
    ),
    "research": (
        "Advanced keyword research",
        "Supply authorized target pages and referenced keyword, content and competitor evidence. Requires a protected Linux systemd worker.",
    ),
}


def catalog(research_available: bool | None = None):
    return [
        {
            "id": key,
            "label": label,
            "input": "crawl",
            "available": True,
            "requirement": "Uses shared crawl evidence; unavailable checks are reported.",
        }
        for key, label in CRAWL_MODULES.items()
    ] + [
        {
            "id": key,
            "label": label,
            "input": "evidence",
            "available": key != "research"
            or (
                sys.platform == "linux"
                if research_available is None
                else research_available
            ),
            "requirement": requirement,
        }
        for key, (label, requirement) in EVIDENCE_MODULES.items()
    ]


class SpecialistRunRequest(StrictModel):
    module: Literal["competitors", "backlinks", "performance", "research"]
    requested_url: str = Field(min_length=1, max_length=2048)
    evidence: dict
    _source_run_id: UUID | None = PrivateAttr(default=None)
    _coverage_note: str | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def validate_evidence(self):
        value = CONTRACTS[self.module].model_validate(self.evidence)
        if getattr(value, "use_claude_semantics", False):
            raise ValueError("Dashboard audits do not enable paid Claude inference")
        if getattr(value, "write_reports", False):
            raise ValueError(
                "Dashboard reports are saved in audit history; write_reports must be false"
            )
        self.evidence = value.model_dump(mode="json")
        return self

    def contract(self):
        return CONTRACTS[self.module].model_validate(self.evidence)


def submission_urls(payload):
    """Authorize all first-party evidence together, under one assigned property."""
    if not isinstance(payload, SpecialistRunRequest):
        return (
            crawl_property_urls(payload.crawl_evidence)
            if payload.crawl_evidence
            else [payload.crawl_request.url]
        ) + [
            str(row.page_url)
            for row in (
                *payload.search_query_page_evidence,
                *payload.indexability_intent,
                *payload.url_inspection_evidence,
            )
        ]
    value = payload.contract()
    urls = [payload.requested_url]
    if payload.module == "competitors":
        urls += crawl_property_urls(value.guava_crawl_evidence)
        urls += [str(url) for url in value.guava_service_page_urls]
    elif payload.module == "performance":
        urls += [value.requested_url]
        urls += [
            source.audited_url
            for source in value.evidence_sources
            if source.audited_url
        ]
    elif payload.module == "research":
        urls += [
            value.request.canonical_property_url,
            *value.request.authorized_target_pages,
        ]
        if value.m7_request:
            urls += crawl_property_urls(value.m7_request.guava_crawl_evidence)
    else:
        observations = list(value.observations or [])
        for snapshot in (value.current_snapshot, value.previous_snapshot):
            if snapshot:
                observations += list(snapshot.observations) + list(
                    snapshot.confirmed_removals
                )
        urls += [str(item.destination_url) for item in observations]
        urls += [str(item.url) for item in value.target_topic_mappings]
    return urls
