from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, ConfigDict, Field, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.schemas import StrictModel

AnchorClass = Literal[
    "branded",
    "exact_match",
    "partial_match",
    "generic",
    "naked_url",
    "image_alt_text",
    "empty",
    "other_descriptive",
]
AnchorRelevance = Literal[
    "aligned",
    "weak_alignment",
    "potentially_misleading",
    "not_assessed",
]
DestinationStatus = Literal[
    "verified_success",
    "confirmed_failure",
    "redirect_observed",
    "unverified",
]
VerificationStatus = Literal["verified", "source_unverified"]
EvidenceSufficiency = Literal["high", "medium", "low", "insufficient"]
Priority = Literal["critical", "high", "medium", "low", "info"]


class PageTopicMapping(StrictModel):
    url: AnyHttpUrl = Field(max_length=2048)
    keywords: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        min_length=1,
        max_length=20,
    )


class LinkAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    target_topic_mappings: list[PageTopicMapping] = Field(
        default_factory=list,
        max_length=10,
    )
    brand_names: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
    )

    @model_validator(mode="after")
    def validate_request(self) -> "LinkAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        if self.crawl_evidence is not None:
            urls = [
                self.crawl_evidence.requested_url,
                *(str(item) for item in self.crawl_evidence.sitemap_urls),
                *(str(item) for item in self.crawl_evidence.site_discovery_urls),
            ]
            for page in self.crawl_evidence.pages:
                urls.extend(
                    [
                        str(page.final_url),
                        str(page.requested_url) if page.requested_url else "",
                        str(page.canonical_url) if page.canonical_url else "",
                        *page.canonical_declarations,
                    ]
                )
                for redirect in page.redirects:
                    urls.extend(
                        [str(redirect.source_url), str(redirect.destination_url)]
                    )
                for link in (*page.internal_links, *page.outbound_links):
                    urls.append(str(link.url))
                    if link.raw_destination:
                        urls.append(link.raw_destination)
                urls.extend(str(item.url) for item in page.images)
                urls.extend(
                    str(item.source_page_url) for item in page.structured_data_markup
                )
            urls.extend(item.url for item in self.crawl_evidence.failures)
            urls.extend(
                str(item.final_url)
                for item in self.crawl_evidence.failures
                if item.final_url
            )
            for url in urls:
                if not url:
                    continue
                parsed = urlsplit(url)
                if parsed.username is not None or parsed.password is not None:
                    raise ValueError("crawl evidence URLs must not contain credentials")
        for mapping in self.target_topic_mappings:
            if mapping.url.username is not None or mapping.url.password is not None:
                raise ValueError("topic mapping URLs must not contain credentials")
        return self


class EvidenceProvenance(StrictModel):
    source: Literal["m2_crawler_link_evidence"] = "m2_crawler_link_evidence"
    source_page_url: str = Field(min_length=1, max_length=2048)
    page_fetched_at: datetime
    crawl_timestamp: datetime
    link_index: int = Field(ge=0, le=199)


class AnchorClassification(StrictModel):
    classification: AnchorClass
    label_source: Literal[
        "visible_text",
        "image_alt_text",
        "aria_label",
        "title_attribute",
        "none",
    ]
    label: str = Field(max_length=1000)
    accessible_label_status: Literal["present", "title_only", "missing"]
    relevance: AnchorRelevance
    relevance_basis: list[str] = Field(max_length=10)
    ambiguous: bool
    potentially_misleading: bool


class LinkObservation(StrictModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    observation_id: str = Field(pattern=r"^LINK-[a-f0-9]{16}$")
    source_url: str = Field(min_length=1, max_length=2048)
    destination_url: str = Field(min_length=1, max_length=2048)
    raw_destination: str = Field(max_length=2048)
    normalized_destination: str = Field(min_length=1, max_length=2048)
    anchor_text: str = Field(max_length=1000)
    link_attributes: list[str] = Field(max_length=20)
    target: str | None = Field(default=None, max_length=50)
    context: str | None = Field(default=None, max_length=1000)
    image_alt_text: str | None = Field(default=None, max_length=1000)
    aria_label: str | None = Field(default=None, max_length=1000)
    title_text: str | None = Field(default=None, max_length=1000)
    anchor: AnchorClassification
    destination_status: DestinationStatus
    destination_http_status: int | None = Field(default=None, ge=100, le=599)
    redirect_trace: list[str] = Field(max_length=5)
    duplicate_count: int = Field(ge=1, le=200)
    is_duplicate: bool
    is_self_referencing: bool
    verification_status: VerificationStatus
    related_m3_finding_ids: list[
        Annotated[str, Field(pattern=r"^SEO-[a-f0-9]{16}$")]
    ] = Field(max_length=20)
    provenance: EvidenceProvenance


class PageLinkStatistics(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    outgoing_internal_links: int = Field(ge=0, le=2000)
    source_unverified_outgoing_links: int = Field(ge=0, le=2000)
    observed_incoming_links: int = Field(ge=0, le=2000)
    unique_linking_source_pages: int = Field(ge=0, le=10)
    receives_no_observed_internal_links: bool
    orphan_assessment: Literal["not_candidate", "orphan_candidate", "confirmed_orphan"]


class LinkGraphSummary(StrictModel):
    pages_analyzed: int = Field(ge=0, le=10)
    verified_internal_links: int = Field(ge=0, le=2000)
    source_unverified_links: int = Field(ge=0, le=2000)
    duplicate_links: int = Field(ge=0, le=2000)
    self_referencing_links: int = Field(ge=0, le=2000)
    unverified_destinations: int = Field(ge=0, le=2000)
    confirmed_failure_destinations: int = Field(ge=0, le=2000)
    redirected_destinations: int = Field(ge=0, le=2000)
    ambiguous_anchors: int = Field(ge=0, le=2000)
    potentially_misleading_anchors: int = Field(ge=0, le=2000)
    anchors_not_assessed_for_relevance: int = Field(ge=0, le=2000)
    orphan_candidates: int = Field(ge=0, le=10)
    confirmed_orphans: int = Field(ge=0, le=10)
    page_statistics: list[PageLinkStatistics] = Field(max_length=10)
    anchor_class_counts: dict[AnchorClass, int]


class LinkEvidenceReference(StrictModel):
    observation_ids: list[Annotated[str, Field(pattern=r"^LINK-[a-f0-9]{16}$")]] = (
        Field(max_length=200)
    )
    page_statistics_urls: list[str] = Field(max_length=10)
    related_m3_finding_ids: list[
        Annotated[str, Field(pattern=r"^SEO-[a-f0-9]{16}$")]
    ] = Field(max_length=20)

    @model_validator(mode="after")
    def require_evidence_reference(self) -> "LinkEvidenceReference":
        if not self.observation_ids and not self.page_statistics_urls:
            raise ValueError(
                "at least one link or page-graph evidence reference is required"
            )
        return self


class LinkFinding(StrictModel):
    finding_id: str = Field(pattern=r"^LINK-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^LINK_[A-Z0-9_]{2,76}$")
    source_urls: list[str] = Field(min_length=1, max_length=10)
    affected_urls: list[str] = Field(min_length=1, max_length=2010)
    evidence_references: LinkEvidenceReference
    evidence_sufficiency: EvidenceSufficiency
    confidence: float = Field(ge=0, le=1)
    priority: Priority
    priority_justification: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=160)
    observed: str = Field(min_length=1, max_length=1000)
    recommended_action: str = Field(min_length=1, max_length=1000)
    limitations: list[str] = Field(max_length=10)
    acceptance_test: str = Field(min_length=1, max_length=1000)
    timestamp: datetime


class UnavailableLinkCheck(StrictModel):
    check_id: str = Field(pattern=r"^LINK_[A-Z0-9_]{2,76}$")
    reason: str = Field(min_length=1, max_length=500)


class LinkRecommendation(StrictModel):
    recommendation_id: str = Field(pattern=r"^LINKREC-[a-f0-9]{16}$")
    finding_id: str = Field(pattern=r"^LINK-[a-f0-9]{16}$")
    affected_urls: list[str] = Field(min_length=1, max_length=2010)
    action: str = Field(min_length=1, max_length=1000)
    priority_rationale: str = Field(min_length=1, max_length=500)
    coding_guidance: str = Field(min_length=1, max_length=1000)
    tests: list[str] = Field(min_length=1, max_length=10)
    human_approval_required: bool = True


class LinkAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^LINK-AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    graph: LinkGraphSummary
    observations: list[LinkObservation] = Field(max_length=2000)
    findings: list[LinkFinding] = Field(max_length=4000)
    unavailable_checks: list[UnavailableLinkCheck] = Field(max_length=100)
    recommendations: list[LinkRecommendation] = Field(max_length=4000)
    summary: str = Field(min_length=1, max_length=2000)
