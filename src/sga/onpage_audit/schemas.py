import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from sga.crawler.schemas import CrawlRequest, CrawlResponse, MainContentSource
from sga.schemas import StrictModel

SearchIntent = Literal[
    "informational",
    "navigational",
    "commercial",
    "transactional",
]
PageGoal = Literal["informational", "navigation", "lead_generation", "purchase"]
MatchPlacement = Literal[
    "title",
    "h1",
    "headings",
    "introduction",
    "body",
    "internal_link_anchors",
]
IntentStatus = Literal[
    "not_assessed",
    "insufficient_evidence",
    "indicators_consistent",
    "review_candidate",
]


class OnPageAuditRequest(StrictModel):
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    target_keywords: list[Annotated[str, Field(max_length=100)]] = Field(
        default_factory=list, max_length=20
    )
    target_intent: SearchIntent | None = None
    page_goal: PageGoal | None = None
    minimum_word_count: int = Field(default=100, ge=1, le=10_000)
    maximum_average_sentence_words: float = Field(default=35, ge=5, le=100)
    keyword_repetition_review_ratio: float = Field(default=0.08, ge=0.01, le=0.5)

    @field_validator("target_keywords")
    @classmethod
    def validate_keywords(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for value in values:
            keyword = " ".join(value.split())
            if not keyword or len(keyword) > 100:
                raise ValueError("target keywords must contain 1 to 100 characters")
            normalized = unicodedata.normalize("NFKC", keyword).casefold()
            if normalized in seen:
                raise ValueError("target keywords must be unique ignoring case")
            seen.add(normalized)
            cleaned.append(keyword)
        return cleaned

    @model_validator(mode="after")
    def require_one_evidence_source(self) -> "OnPageAuditRequest":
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
                for link in (*page.internal_links, *page.outbound_links):
                    urls.append(str(link.url))
                    if link.raw_destination:
                        urls.append(link.raw_destination)
                urls.extend(str(item.url) for item in page.images)
                for redirect in page.redirects:
                    urls.extend(
                        [str(redirect.source_url), str(redirect.destination_url)]
                    )
            urls.extend(item.url for item in self.crawl_evidence.failures)
            for url in urls:
                if not url:
                    continue
                parsed = urlsplit(url)
                if parsed.username is not None or parsed.password is not None:
                    raise ValueError("crawl evidence URLs must not contain credentials")
        return self


class OnPageEvidence(StrictModel):
    source: str = Field(min_length=1, max_length=100)
    observed: str = Field(max_length=1000)


class OnPageFinding(StrictModel):
    finding_id: str = Field(pattern=r"^ONPAGE-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^ONPAGE_[A-Z0-9_]{2,76}$")
    affected_url: str = Field(min_length=1, max_length=2048)
    status: Literal["verified", "advisory", "unverified"]
    priority: Literal["high", "medium", "low", "info"]
    priority_justification: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=160)
    evidence: list[OnPageEvidence] = Field(min_length=1, max_length=20)
    recommendation: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=1, max_length=500)
    limitations: list[str] = Field(max_length=10)
    suggested_acceptance_test: str = Field(min_length=1, max_length=1000)
    timestamp: datetime


class OnPageUnavailableCheck(StrictModel):
    check_id: str = Field(pattern=r"^ONPAGE_[A-Z0-9_]{2,76}$")
    reason: str = Field(min_length=1, max_length=500)


class PageContentStats(StrictModel):
    url: str = Field(max_length=2048)
    evidence_status: Literal["available", "partial", "unavailable"]
    main_content_source: MainContentSource
    word_count: int = Field(ge=0)
    sentence_count: int = Field(ge=0)
    average_sentence_words: float = Field(ge=0)
    paragraph_count: int = Field(ge=0, le=30)
    heading_count: int = Field(ge=0, le=100)
    normalized_character_count: int = Field(ge=0, le=20_000)


class PlacementMatch(StrictModel):
    placement: MatchPlacement
    available: bool
    exact_match: bool
    normalized_match: bool
    normalized_occurrences: int = Field(ge=0)


class KeywordAssessment(StrictModel):
    url: str = Field(max_length=2048)
    keyword: str = Field(min_length=1, max_length=100)
    placements: list[PlacementMatch] = Field(max_length=6)
    normalized_body_occurrences: int = Field(ge=0)
    body_word_count: int = Field(ge=0)
    repetition_ratio: float = Field(ge=0, le=1)


class IntentAssessment(StrictModel):
    url: str = Field(max_length=2048)
    target_intent: SearchIntent | None
    status: IntentStatus
    indicator_counts: dict[SearchIntent, int]
    explanation: str = Field(min_length=1, max_length=500)


class OnPageAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^ONPAGE-AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_audited: int = Field(ge=0, le=10)
    findings: list[OnPageFinding] = Field(max_length=2000)
    unavailable_checks: list[OnPageUnavailableCheck] = Field(max_length=100)
    page_statistics: list[PageContentStats] = Field(max_length=10)
    keyword_assessments: list[KeywordAssessment] = Field(max_length=200)
    intent_assessments: list[IntentAssessment] = Field(max_length=10)
    summary: str = Field(min_length=1, max_length=2000)
