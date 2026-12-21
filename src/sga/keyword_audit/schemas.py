from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.crawler.urls import parse_public_url
from sga.link_audit.schemas import PageTopicMapping
from sga.schemas import StrictModel

SearchIntent = Literal[
    "informational",
    "navigational",
    "commercial_investigation",
    "local",
    "transactional",
    "mixed",
    "unknown",
]
KeywordEvidenceKind = Literal[
    "analyst_supplied",
    "search_query_evidence",
]
KeywordEvidenceStatus = Literal[
    "provider_reported",
    "independently_verified",
    "unverified",
]
KeywordSourceKind = Literal[
    "page_title",
    "h1",
    "heading",
    "page_text",
    "internal_anchor",
    "analyst_supplied",
    "search_query_evidence",
]
KeywordEvidenceOrigin = Literal[
    "extracted_phrase",
    "analyst_supplied",
    "provider_reported_search_query",
    "independently_verified_search_query",
    "unverified_search_query",
]
IntentEvidenceSufficiency = Literal["high", "medium", "low", "insufficient"]
IntentCompatibility = Literal["compatible", "different", "not_assessed"]
EntityCategory = Literal["service", "technology", "industry", "concept"]
GapStatus = Literal[
    "observed_insufficient_topic_coverage",
    "candidate_related_subtopic",
    "potential_missing_supporting_page",
    "requires_further_research",
    "not_assessed",
]

MAX_PAGES = 10
MAX_KEYWORDS = 500
MAX_TOTAL_INPUT_RECORDS = 1_200
MAX_TOPIC_TEXT = 200
MAX_TEXT = 2_000


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value


class KeywordEvidence(StrictModel):
    keyword: str = Field(min_length=1, max_length=100)
    evidence_kind: KeywordEvidenceKind
    source_name: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    evidence_status: KeywordEvidenceStatus = "unverified"
    page_urls: list[AnyHttpUrl] = Field(default_factory=list, max_length=MAX_PAGES)

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @model_validator(mode="after")
    def validate_evidence_kind(self) -> "KeywordEvidence":
        if (
            self.evidence_kind == "analyst_supplied"
            and self.evidence_status != "unverified"
        ):
            raise ValueError("analyst-supplied keywords cannot be marked verified")
        return self


class TargetTopic(StrictModel):
    topic: str = Field(min_length=1, max_length=MAX_TOPIC_TEXT)
    related_topics: list[
        Annotated[str, Field(min_length=1, max_length=MAX_TOPIC_TEXT)]
    ] = Field(
        default_factory=list,
        max_length=20,
    )
    intended_intent: SearchIntent | None = None
    business_relevance: Literal["high", "medium", "low", "not_assessed"] = (
        "not_assessed"
    )
    rationale: str | None = Field(default=None, max_length=500)


class PagePurposeEvidence(StrictModel):
    url: AnyHttpUrl = Field(max_length=2048)
    purpose: str = Field(min_length=1, max_length=500)
    intended_intent: SearchIntent | None = None
    evidence_summary: str = Field(min_length=1, max_length=500)

    @field_validator("url")
    @classmethod
    def reject_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("page-purpose URLs must not contain credentials")
        return value


class SearchQueryPageEvidence(StrictModel):
    query: str = Field(min_length=1, max_length=100)
    page_url: AnyHttpUrl = Field(max_length=2048)
    provider_name: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    evidence_status: Literal["provider_reported", "independently_verified"]
    clicks: int | None = Field(default=None, ge=0)
    impressions: int | None = Field(default=None, ge=0)
    average_position: float | None = Field(default=None, ge=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_search_metrics(self):
        if (
            self.clicks is not None
            and self.impressions is not None
            and self.clicks > self.impressions
        ):
            raise ValueError("clicks cannot exceed impressions")
        return self

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @field_validator("page_url")
    @classmethod
    def reject_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError(
                "search-console evidence URLs must not contain credentials"
            )
        return value


class EntityTaxonomyEntry(StrictModel):
    label: str = Field(min_length=1, max_length=100)
    category: EntityCategory
    aliases: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=10,
    )


class KeywordAuditRequest(StrictModel):
    audited_at: datetime
    crawl_evidence: CrawlResponse | None = None
    crawl_request: CrawlRequest | None = None
    keyword_evidence: list[KeywordEvidence] = Field(
        default_factory=list, max_length=MAX_KEYWORDS
    )
    target_topics: list[TargetTopic] = Field(default_factory=list, max_length=100)
    page_topic_mappings: list[PageTopicMapping] = Field(
        default_factory=list, max_length=MAX_PAGES
    )
    page_purposes: list[PagePurposeEvidence] = Field(
        default_factory=list, max_length=MAX_PAGES
    )
    search_query_page_evidence: list[SearchQueryPageEvidence] = Field(
        default_factory=list,
        max_length=MAX_KEYWORDS,
    )
    entity_taxonomy: list[EntityTaxonomyEntry] = Field(
        default_factory=list, max_length=100
    )
    brand_names: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
    )
    use_model_intent_advisory: bool = False

    @field_validator("audited_at")
    @classmethod
    def audited_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @model_validator(mode="after")
    def validate_sources_and_limits(self) -> "KeywordAuditRequest":
        if (self.crawl_evidence is None) == (self.crawl_request is None):
            raise ValueError("provide exactly one of crawl_evidence or crawl_request")
        pages = self.crawl_evidence.pages if self.crawl_evidence is not None else []
        if len(pages) > MAX_PAGES:
            raise ValueError(f"crawl evidence exceeds {MAX_PAGES} pages")
        total = (
            len(self.keyword_evidence)
            + len(self.search_query_page_evidence)
            + len(self.target_topics)
            + len(self.page_topic_mappings)
            + len(self.page_purposes)
            + len(self.entity_taxonomy)
        )
        if total > MAX_TOTAL_INPUT_RECORDS:
            raise ValueError(
                f"combined keyword inputs exceed {MAX_TOTAL_INPUT_RECORDS} records"
            )
        if self.crawl_evidence is not None:
            if (
                self.crawl_evidence.completed_at is not None
                and self.crawl_evidence.completed_at > self.audited_at
            ):
                raise ValueError("crawl completion must not follow audited_at")
            for page in pages:
                if page.fetched_at > self.audited_at:
                    raise ValueError("page fetch timestamps must not follow audited_at")
            for record in self.keyword_evidence:
                if record.observed_at > self.audited_at:
                    raise ValueError("keyword evidence must not follow audited_at")
            for record in self.search_query_page_evidence:
                if record.observed_at > self.audited_at:
                    raise ValueError("search-query evidence must not follow audited_at")
            for url in _crawl_urls(self.crawl_evidence):
                _require_approved_url(url)
        approved_pages = (
            {_canonical_url(str(page.final_url)) for page in pages} if pages else set()
        )
        for mapping in self.page_topic_mappings:
            _require_approved_url(str(mapping.url))
            if pages and _canonical_url(str(mapping.url)) not in approved_pages:
                raise ValueError("page-topic mappings must reference crawled pages")
        for purpose in self.page_purposes:
            _require_approved_url(str(purpose.url))
            if pages and _canonical_url(str(purpose.url)) not in approved_pages:
                raise ValueError("page purposes must reference crawled pages")
        for record in self.keyword_evidence:
            for url in record.page_urls:
                _require_approved_url(str(url))
                if pages and _canonical_url(str(url)) not in approved_pages:
                    raise ValueError(
                        "keyword evidence URLs must reference crawled pages"
                    )
        for record in self.search_query_page_evidence:
            _require_approved_url(str(record.page_url))
            if pages and _canonical_url(str(record.page_url)) not in approved_pages:
                raise ValueError("search-query evidence must reference crawled pages")
        return self


class KeywordProvenance(StrictModel):
    source_kind: KeywordSourceKind
    source_name: str = Field(min_length=1, max_length=100)
    page_url: str | None = Field(default=None, max_length=2048)
    observed_text: str = Field(min_length=1, max_length=300)
    observed_at: datetime
    evidence_status: Literal[
        "verified_crawl",
        "analyst_supplied",
        "provider_reported",
        "independently_verified",
        "unverified",
    ]


class ModelIntentAdvisory(StrictModel):
    intent: Literal[
        "informational",
        "navigational",
        "commercial_investigation",
        "local",
        "transactional",
        "mixed",
        "unknown",
    ]
    rationale: str = Field(min_length=1, max_length=300)
    status: Literal["advisory_only"] = "advisory_only"


class ModelIntentAdvisoryItem(StrictModel):
    keyword: str = Field(min_length=1, max_length=100)
    intent: SearchIntent
    rationale: str = Field(min_length=1, max_length=300)


class ModelIntentAdvisoryResponse(StrictModel):
    advisories: list[ModelIntentAdvisoryItem] = Field(max_length=8)


class KeywordCandidate(StrictModel):
    keyword_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    keyword: str = Field(min_length=1, max_length=100)
    normalized_keyword: str = Field(min_length=1, max_length=100)
    evidence_kinds: list[KeywordEvidenceOrigin] = Field(min_length=1, max_length=5)
    provenance: list[KeywordProvenance] = Field(min_length=1, max_length=100)
    intent: SearchIntent
    intent_evidence_sufficiency: IntentEvidenceSufficiency
    model_advisory: ModelIntentAdvisory | None = None
    page_urls: list[str] = Field(max_length=MAX_PAGES)


class KeywordCluster(StrictModel):
    cluster_id: str = Field(pattern=r"^TOPIC-[a-f0-9]{16}$")
    main_topic: str = Field(min_length=1, max_length=100)
    keyword_ids: list[str] = Field(min_length=1, max_length=MAX_KEYWORDS)
    keywords: list[str] = Field(min_length=1, max_length=MAX_KEYWORDS)
    intent: SearchIntent
    grouping_rationale: str = Field(min_length=1, max_length=500)
    evidence_page_urls: list[str] = Field(max_length=MAX_PAGES)


class KeywordPageMapping(StrictModel):
    keyword_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    keyword: str = Field(min_length=1, max_length=100)
    page_url: str = Field(min_length=1, max_length=2048)
    mapping_status: Literal["candidate", "not_assessed"]
    relevance_score: float = Field(ge=0, le=1)
    relevance_evidence: list[str] = Field(max_length=10)
    intent_compatibility: IntentCompatibility
    evidence_sufficiency: IntentEvidenceSufficiency
    candidate_role: Literal["primary", "secondary"]
    limitation: str = Field(min_length=1, max_length=500)


class SemanticEntity(StrictModel):
    entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    label: str = Field(min_length=1, max_length=100)
    category: EntityCategory
    aliases_observed: list[str] = Field(max_length=10)
    page_urls: list[str] = Field(min_length=1, max_length=MAX_PAGES)
    evidence: list[KeywordProvenance] = Field(min_length=1, max_length=100)
    extraction_status: Literal["observed_taxonomy_term"] = "observed_taxonomy_term"
    company_claim_status: Literal["not_inferred"] = "not_inferred"


class ModelInferredEntityCandidate(StrictModel):
    label: str = Field(min_length=1, max_length=100)
    category: EntityCategory
    source_page_urls: list[str] = Field(max_length=MAX_PAGES)
    advisory_only: Literal[True] = True
    independently_verified: Literal[False] = False


class EntityRelationship(StrictModel):
    source_entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    target_entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    relationship: Literal["co_observed_on_page"]
    evidence_page_urls: list[str] = Field(min_length=1, max_length=MAX_PAGES)
    rationale: str = Field(min_length=1, max_length=300)


class TopicGap(StrictModel):
    topic: str = Field(min_length=1, max_length=MAX_TOPIC_TEXT)
    status: GapStatus
    page_urls: list[str] = Field(max_length=MAX_PAGES)
    intended_intent: SearchIntent | None = None
    business_relevance: Literal["high", "medium", "low", "not_assessed"]
    observed_coverage: list[str] = Field(max_length=20)
    justification: str = Field(min_length=1, max_length=500)
    suggested_action: str = Field(min_length=1, max_length=500)
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]
    acceptance_test: str = Field(min_length=1, max_length=500)
    human_review_required: bool = True


class TopicClusterPlan(StrictModel):
    cluster_id: str = Field(pattern=r"^TOPIC-[a-f0-9]{16}$")
    main_topic: str = Field(min_length=1, max_length=200)
    potential_pillar_page: str | None = Field(default=None, max_length=2048)
    supporting_topics: list[str] = Field(max_length=100)
    relevant_existing_pages: list[str] = Field(max_length=MAX_PAGES)
    internal_link_opportunities: list[str] = Field(max_length=20)
    missing_or_insufficient_topics: list[str] = Field(max_length=100)
    business_relevance: Literal["high", "medium", "low", "not_assessed"]
    intended_intent: SearchIntent
    evidence_references: list[str] = Field(max_length=100)
    limitations: list[str] = Field(min_length=1, max_length=10)
    acceptance_tests: list[str] = Field(min_length=1, max_length=10)
    human_review_required: bool = True


class CannibalizationCandidate(StrictModel):
    candidate_id: str = Field(pattern=r"^CANNIBAL-[a-f0-9]{16}$")
    page_urls: list[str] = Field(min_length=2, max_length=MAX_PAGES)
    shared_topics: list[str] = Field(min_length=1, max_length=20)
    content_overlap: float = Field(ge=0, le=1)
    matching_intent: SearchIntent
    search_query_evidence_present: bool
    search_performance_status: Literal[
        "unverified",
        "observed_query_page_overlap",
    ]
    evidence_sufficiency: Literal["medium", "high"]
    recommendation: str = Field(min_length=1, max_length=500)
    acceptance_test: str = Field(min_length=1, max_length=500)
    limitations: list[str] = Field(min_length=1, max_length=10)
    human_review_required: bool = True


class KeywordFinding(StrictModel):
    finding_id: str = Field(pattern=r"^KEYWORD-FINDING-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^M5_[A-Z0-9_]{2,76}$")
    title: str = Field(min_length=1, max_length=160)
    source_urls: list[str] = Field(max_length=MAX_PAGES)
    affected_urls: list[str] = Field(max_length=MAX_PAGES)
    keyword_or_topic: str = Field(min_length=1, max_length=200)
    search_intent: SearchIntent
    evidence_references: list[str] = Field(min_length=1, max_length=100)
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]
    confidence: float = Field(ge=0, le=1)
    priority: Literal["high", "medium", "low", "info"]
    priority_justification: str = Field(min_length=1, max_length=500)
    observed_evidence: list[str] = Field(min_length=1, max_length=20)
    recommendation: str = Field(min_length=1, max_length=1000)
    limitations: list[str] = Field(min_length=1, max_length=10)
    acceptance_test: str = Field(min_length=1, max_length=1000)
    human_review_required: bool = True
    timestamp: datetime


class UnavailableKeywordCheck(StrictModel):
    check_id: str = Field(pattern=r"^M5_[A-Z0-9_]{2,76}$")
    reason: str = Field(min_length=1, max_length=500)


class KeywordAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^KEYWORD-AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    requested_url: str = Field(max_length=2048)
    pages_analyzed: int = Field(ge=0, le=MAX_PAGES)
    keywords: list[KeywordCandidate] = Field(max_length=MAX_KEYWORDS)
    keyword_clusters: list[KeywordCluster] = Field(max_length=MAX_KEYWORDS)
    page_mappings: list[KeywordPageMapping] = Field(max_length=MAX_KEYWORDS * MAX_PAGES)
    semantic_entities: list[SemanticEntity] = Field(max_length=500)
    model_inferred_entity_candidates: list[ModelInferredEntityCandidate] = Field(
        max_length=100
    )
    entity_relationships: list[EntityRelationship] = Field(max_length=2000)
    topic_gaps: list[TopicGap] = Field(max_length=500)
    topic_cluster_plans: list[TopicClusterPlan] = Field(max_length=100)
    cannibalization_candidates: list[CannibalizationCandidate] = Field(max_length=45)
    findings: list[KeywordFinding] = Field(max_length=2000)
    unavailable_checks: list[UnavailableKeywordCheck] = Field(max_length=100)
    unavailable_metrics: list[str] = Field(min_length=1, max_length=10)
    summary: str = Field(min_length=1, max_length=2000)


def _crawl_urls(crawl: CrawlResponse) -> list[str]:
    urls = [crawl.requested_url]
    for page in crawl.pages:
        urls.extend([str(page.final_url), str(page.requested_url or "")])
        urls.extend(str(link.url) for link in page.internal_links)
        urls.extend(str(redirect.source_url) for redirect in page.redirects)
        urls.extend(str(redirect.destination_url) for redirect in page.redirects)
    urls.extend(failure.url for failure in crawl.failures)
    urls.extend(str(url) for url in crawl.site_discovery_urls)
    return [url for url in urls if url]


def _require_approved_url(value: str) -> None:
    try:
        parse_public_url(value)
    except (ValueError, UrlRejected) as exc:
        raise ValueError("evidence URL must use a public HTTPS hostname") from exc


def _canonical_url(value: str) -> str:
    parts = urlsplit(value)
    return parts._replace(
        scheme=parts.scheme.casefold(),
        netloc=(parts.hostname or "").casefold(),
        path=parts.path or "/",
        fragment="",
    ).geturl()
