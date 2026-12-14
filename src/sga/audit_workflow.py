"""Bounded, deterministic audit workflow contracts."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AnyHttpUrl, AwareDatetime, Field, field_validator

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.answer_readiness import AnswerReadiness
from sga.backlink_audit.schemas import BacklinkAuditResponse
from sga.competitor_intelligence.schemas import CompetitorAuditResponse
from sga.keyword_audit.schemas import KeywordAuditResponse, SearchQueryPageEvidence
from sga.keyword_research_v2.topic_intelligence_schemas import (
    KeywordResearchV23Response,
)
from sga.link_audit.schemas import LinkAuditResponse
from sga.onpage_audit.schemas import OnPageAuditResponse
from sga.performance.schemas import PerformanceAuditResponse
from sga.schemas import StrictModel
from sga.structured_data.schemas import StructuredDataAuditResponse
from sga.technical_audit.schemas import TechnicalAuditRequest, TechnicalAuditResponse

CrawlModule = Literal[
    "technical", "onpage", "links", "keywords", "content", "structured"
]


class IndexabilityIntent(StrictModel):
    page_url: AnyHttpUrl
    canonical_target: AnyHttpUrl | None = None
    indexable: bool | None = None
    evidence_reference: str = Field(min_length=1, max_length=500)

    @field_validator("page_url", "canonical_target")
    @classmethod
    def require_public_url_shape(cls, url):
        if url is not None and (
            url.username is not None or url.password is not None or url.fragment
        ):
            raise ValueError("Use a URL without credentials or a fragment")
        return url


class URLInspectionObservation(StrictModel):
    page_url: AnyHttpUrl
    inspected_at: AwareDatetime
    verdict: str = Field(min_length=1, max_length=100)
    coverage_state: str = Field(min_length=1, max_length=200)
    evidence_reference: str = Field(min_length=1, max_length=500)

    @field_validator("page_url")
    @classmethod
    def validate_page_url(cls, url):
        return IndexabilityIntent.require_public_url_shape(url)


KeywordText = Annotated[str, Field(min_length=1, max_length=160)]


class OrganicResult(StrictModel):
    content_excerpt: str | None = Field(None, max_length=1000)
    content_reference: KeywordText | None = None
    redirect_destination: AnyHttpUrl | None = None
    description: str | None = Field(default=None, max_length=1500)
    url: AnyHttpUrl
    title: str | None = Field(default=None, max_length=500)
    rank: int | None = Field(default=None, ge=1)

    @field_validator("url", "redirect_destination")
    @classmethod
    def public_result(cls, value):
        if value is None:
            return None
        return IndexabilityIntent.require_public_url_shape(value)


class KeywordSnapshot(StrictModel):
    device: Literal["desktop", "mobile", "unknown"] = "unknown"
    features: list[KeywordText] = Field(default_factory=list, max_length=100)
    cost_usd: float | None = Field(None, ge=0, allow_inf_nan=False)
    query: KeywordText
    source: KeywordText
    market: KeywordText
    language: KeywordText
    date: AwareDatetime
    results: list[OrganicResult] = Field(max_length=20)
    estimated_monthly_volume: int | None = Field(default=None, ge=0)
    estimated_difficulty: float | None = Field(
        default=None, ge=0, le=100, allow_inf_nan=False
    )


class SelectionScope(StrictModel):
    min_impressions: int = Field(default=5, ge=1)
    market: int = Field(gt=0)
    country: str = Field(pattern=r"^[A-Za-z]{3}$")
    language: str = Field(pattern=r"^[a-zA-Z-]{2,16}$")
    device: Literal["mobile", "desktop"]
    limit: int = Field(default=20, ge=1, le=20)
    language_by_query: dict[KeywordText, KeywordText] = Field(
        default_factory=dict, max_length=500
    )


class SeoBusinessContext(StrictModel):
    category: KeywordText | None = None
    business_model: KeywordText | None = None
    products: KeywordText | None = None
    services: KeywordText | None = None
    audience: KeywordText | None = None
    geography: KeywordText | None = None
    conversion_goal: KeywordText | None = None


class KeywordBrief(StrictModel):
    business_context: SeoBusinessContext | None = None
    selection: SelectionScope | None = None
    history_days: Literal[28, 90, 180] = 28
    language: KeywordText | None = None
    entities: list[KeywordText] = Field(default_factory=list, max_length=100)
    effort: dict[KeywordText, Literal["low", "medium", "high"]] = Field(
        default_factory=dict, max_length=100
    )
    brands: list[KeywordText] = Field(default_factory=list, max_length=20)
    priority_topics: list[KeywordText] = Field(default_factory=list, max_length=30)
    aliases: dict[KeywordText, KeywordText] = Field(default_factory=dict, max_length=50)
    snapshots: list[KeywordSnapshot] = Field(default_factory=list, max_length=50)


class AuditWorkflowRequest(TechnicalAuditRequest):
    """Exactly one saved-evidence source or explicitly requested crawl."""

    automatic_specialists: bool = False
    keyword_brief: KeywordBrief | None = None
    search_query_page_evidence: list[SearchQueryPageEvidence] = Field(
        default_factory=list, max_length=100
    )
    indexability_intent: list[IndexabilityIntent] = Field(
        default_factory=list, max_length=500
    )
    url_inspection_evidence: list[URLInspectionObservation] = Field(
        default_factory=list, max_length=500
    )

    @field_validator("indexability_intent")
    @classmethod
    def unique_intent(cls, items):
        if len({str(item.page_url) for item in items}) != len(items):
            raise ValueError("Provide one indexability policy per URL")
        return items

    modules: list[CrawlModule] = Field(
        default_factory=lambda: [
            "technical",
            "onpage",
            "links",
            "keywords",
            "content",
            "structured",
        ],
        min_length=1,
        max_length=6,
    )

    @field_validator("modules")
    @classmethod
    def unique_modules(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Choose each module only once")
        return value


class ModuleFailure(StrictModel):
    module: Literal[
        "technical",
        "onpage",
        "links",
        "keywords",
        "content",
        "structured",
        "competitors",
        "backlinks",
        "performance",
        "research",
    ]
    status_code: int
    reason: str


class AuditWorkflowResponse(StrictModel):
    status: Literal["completed", "partial", "failed"]
    source_run_id: UUID | None = None
    site_profile: dict | None = None
    keyword_strategy: dict | None = None
    search_console_history: dict | None = None
    coverage: dict = Field(default_factory=dict)
    answer_readiness: AnswerReadiness | None = None
    search_query_page_evidence: list[SearchQueryPageEvidence] = Field(
        default_factory=list
    )
    pages_collected: int
    crawl_failures: int
    technical: TechnicalAuditResponse | None = None
    onpage: OnPageAuditResponse | None = None
    links: LinkAuditResponse | None = None
    keywords: KeywordAuditResponse | None = None
    content: AdvancedContentAuditResponse | None = None
    structured: StructuredDataAuditResponse | None = None
    competitors: CompetitorAuditResponse | None = None
    backlinks: BacklinkAuditResponse | None = None
    performance: PerformanceAuditResponse | None = None
    research: KeywordResearchV23Response | None = None
    failures: list[ModuleFailure] = Field(default_factory=list)
    limitations: list[str] = Field(
        default_factory=lambda: [
            "Run history is saved only when started through the dashboard or audit-runs API. Interrupted runs require a new audit.",
            "Crawl coverage is bounded; missing evidence is not proof of absence.",
            "Competitor, backlink, performance and advanced keyword research require separate supplied evidence.",
            "No Claude inference is used by this workflow.",
        ]
    )
