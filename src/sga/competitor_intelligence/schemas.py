import ipaddress
import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlResponse
from sga.crawler.urls import ALLOWED_HOSTS, parse_public_url
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.link_audit.schemas import LinkAuditResponse
from sga.onpage_audit.schemas import OnPageAuditResponse
from sga.schemas import StrictModel

CompetitorClass = Literal[
    "direct_competitor",
    "adjacent_competitor",
    "informational_reference",
    "unrelated",
    "insufficient_evidence",
]
GapStatus = Literal["OBSERVED_GAP", "CANDIDATE_GAP", "NOT_ASSESSED"]
MAX_COMPETITOR_ANALYSIS_TOPICS = 50
MAX_COMPETITOR_SEMANTIC_ANNOTATIONS = 200
MAX_COMPETITOR_SNIPPET_ANNOTATIONS = 200
MAX_COMPETITOR_RELATION_OBSERVATIONS_PER_PAGE = 10
ComparisonDimension = Literal[
    "service_coverage",
    "search_intent",
    "page_purpose",
    "heading_organization",
    "technical_topics",
    "supporting_examples",
    "calls_to_action",
    "content_freshness",
    "content_extent",
    "content_quality",
    "trust_evidence",
    "navigation_context",
    "content_completeness",
    "intent_alignment",
    "firsthand_experience",
    "expertise_attribution",
    "company_transparency",
    "source_references",
    "claim_support",
    "trust_signals",
    "readability_cues",
    "repetition",
    "generic_language",
    "unsupported_claims",
    "topic_completeness",
    "semantic_topic_alignment",
    "entity_relationship",
    "featured_snippet_opportunity",
    "differentiation",
]
ComparisonStatus = Literal["observed", "candidate", "not_assessed"]
EvidenceReviewStatus = Literal[
    "supported_in_supplied_evidence",
    "requires_independent_review",
    "not_assessed",
]
SemanticAnalysisStatus = Literal["not_requested", "completed", "unavailable"]


class TargetQueryIntent(StrictModel):
    query: str = Field(min_length=1, max_length=200)
    intent: Literal[
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "transactional",
        "mixed",
        "unknown",
    ]
    source_name: str = Field(min_length=1, max_length=100)
    observed_at: datetime

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)


class CompetitorTrustEvidence(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=100)
    category: Literal[
        "firsthand_experience",
        "expertise",
        "author_transparency",
        "company_transparency",
        "source_credibility",
        "claim_support",
        "credential",
        "case_study",
    ]
    statement: str = Field(min_length=1, max_length=500)
    source_reference: str = Field(min_length=1, max_length=200)
    source_kind: Literal[
        "page_text",
        "author_block",
        "case_study",
        "external_reference",
        "credential_claim",
    ]
    independently_verified: Literal[False] = False


class CompetitorEntityEvidence(StrictModel):
    entity_id: str = Field(pattern=r"^ENTITY-[a-f0-9]{16}$")
    observed_text: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=100)


class CompetitorSnippetEvidence(StrictModel):
    target_query: str = Field(min_length=1, max_length=100)
    format: Literal[
        "definition",
        "direct_answer",
        "question_answer",
        "numbered_steps",
        "list",
        "comparison_table",
    ]
    heading: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=100)


class OpportunityEffortEvidence(StrictModel):
    topic: str = Field(min_length=1, max_length=100)
    estimated_effort: Literal["low", "medium", "high", "unknown"]
    source_name: str = Field(min_length=1, max_length=100)
    source_reference: str = Field(min_length=1, max_length=200)
    observed_at: datetime

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)


def _canonical_external_url(value: AnyHttpUrl) -> AnyHttpUrl:
    raw = str(value)
    parsed = urlsplit(raw)
    if (
        parsed.scheme != "https"
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or parsed.hostname.endswith(".")
    ):
        raise ValueError("competitor evidence URLs must be canonical HTTPS URLs")
    host = parsed.hostname.casefold()
    if host in ALLOWED_HOSTS or host.endswith(".guavatrees.com") or host == "localhost":
        raise ValueError(
            "competitor evidence must not use an authorized Guava Trees host"
        )
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError(
            "competitor evidence URLs must use a hostname, not an IP address"
        )
    path = parsed.path or "/"
    normalized = urlunsplit(("https", host, path, "", ""))
    if raw != normalized:
        raise ValueError("competitor evidence URLs must use normalized host and path")
    return value


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value


def _normalize_annotation(value: str) -> str:
    return " ".join(
        re.findall(r"[\w]+", unicodedata.normalize("NFKC", value).casefold())
    )


class CompetitorPageEvidence(StrictModel):
    evidence_id: str = Field(
        min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"
    )
    url: AnyHttpUrl = Field(max_length=2048)
    observed_at: datetime
    source_name: str = Field(min_length=1, max_length=100)
    page_type: Literal["service", "article", "other", "unknown"]
    title: str = Field(default="", max_length=500)
    headings: list[Annotated[str, Field(max_length=500)]] = Field(
        default_factory=list,
        max_length=100,
    )
    main_text: str = Field(default="", max_length=20_000)
    purpose: str | None = Field(default=None, max_length=500)
    intent: Literal[
        "informational",
        "navigational",
        "commercial",
        "transactional",
        "mixed",
        "unknown",
    ] = "unknown"
    technical_topics: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list,
        max_length=50,
    )
    examples: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list,
        max_length=20,
    )
    calls_to_action: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list,
        max_length=20,
    )
    published_at: datetime | None = None
    trust_evidence: list[CompetitorTrustEvidence] = Field(
        default_factory=list,
        max_length=20,
    )
    semantic_entities: list[CompetitorEntityEvidence] = Field(
        default_factory=list,
        max_length=50,
    )
    snippet_evidence: list[CompetitorSnippetEvidence] = Field(
        default_factory=list,
        max_length=50,
    )
    extraction_complete: bool = False

    @field_validator("url")
    @classmethod
    def require_canonical_external_url(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        return _canonical_external_url(value)

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @field_validator("published_at")
    @classmethod
    def published_at_must_be_aware(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        return _require_aware(value) if value is not None else None


class CompetitorProfileConflict(StrictModel):
    dimension: Literal["service", "audience", "market", "business_type"]
    claim_a: str = Field(min_length=1, max_length=200)
    claim_b: str = Field(min_length=1, max_length=200)
    evidence_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        min_length=2,
        max_length=10,
    )

    @field_validator("evidence_ids")
    @classmethod
    def evidence_ids_must_be_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("conflicting claim evidence IDs must be unique")
        return value


class CompetitorBusinessProfile(StrictModel):
    services: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=30,
    )
    audiences: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=30,
    )
    markets: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=30,
    )
    business_type: Literal["service_provider", "publisher", "reference", "unknown"] = (
        "unknown"
    )
    evidence_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
    )
    conflicting_claims: list[CompetitorProfileConflict] = Field(
        default_factory=list,
        max_length=10,
    )


class CompetitorCandidate(StrictModel):
    candidate_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=200)
    homepage_url: AnyHttpUrl = Field(max_length=2048)
    profile: CompetitorBusinessProfile
    pages: list[CompetitorPageEvidence] = Field(min_length=1, max_length=10)

    @field_validator("homepage_url")
    @classmethod
    def require_canonical_homepage_url(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        return _canonical_external_url(value)

    @model_validator(mode="after")
    def validate_candidate_evidence(self) -> "CompetitorCandidate":
        homepage_host = _normalized_host(str(self.homepage_url))
        page_hosts = {_normalized_host(str(page.url)) for page in self.pages}
        if page_hosts != {homepage_host}:
            raise ValueError(
                "competitor page URLs must match the candidate homepage host"
            )
        page_ids = [page.evidence_id for page in self.pages]
        if len(page_ids) != len(set(page_ids)):
            raise ValueError("competitor page evidence IDs must be unique")
        if len({str(page.url) for page in self.pages}) != len(self.pages):
            raise ValueError("competitor page URLs must be unique")
        trust_evidence_ids = [
            evidence.evidence_id
            for page in self.pages
            for evidence in page.trust_evidence
        ]
        if len(trust_evidence_ids) != len(set(trust_evidence_ids)):
            raise ValueError("competitor trust evidence IDs must be unique")
        if any(
            evidence.source_reference not in {page.evidence_id, str(page.url)}
            for page in self.pages
            for evidence in page.trust_evidence
        ):
            raise ValueError(
                "trust evidence source references must identify the containing page record"
            )
        if any(
            evidence.source_reference not in {page.evidence_id, str(page.url)}
            for page in self.pages
            for evidence in [*page.semantic_entities, *page.snippet_evidence]
        ):
            raise ValueError(
                "semantic and snippet evidence references must identify the containing page record"
            )
        if any(
            len({item.entity_id for item in page.semantic_entities})
            != len(page.semantic_entities)
            for page in self.pages
        ):
            raise ValueError("competitor page semantic entity IDs must be unique")
        if any(
            len(
                {
                    (item.target_query.casefold(), item.format, item.heading.casefold())
                    for item in page.snippet_evidence
                }
            )
            != len(page.snippet_evidence)
            for page in self.pages
        ):
            raise ValueError("competitor snippet evidence must be unique")
        if any(
            page.published_at is not None and page.published_at > page.observed_at
            for page in self.pages
        ):
            raise ValueError(
                "publication timestamps cannot postdate evidence observation"
            )
        if not set(self.profile.evidence_ids).issubset(page_ids):
            raise ValueError(
                "profile evidence IDs must reference supplied competitor pages"
            )
        if any(
            not set(conflict.evidence_ids).issubset(page_ids)
            for conflict in self.profile.conflicting_claims
        ):
            raise ValueError(
                "conflicting claims must reference supplied competitor pages"
            )
        return self


class CompetitorAuditRequest(StrictModel):
    homepage_comparison_only: bool = False
    audited_at: datetime
    guava_crawl_evidence: CrawlResponse
    guava_service_page_urls: list[AnyHttpUrl] = Field(min_length=1, max_length=10)
    target_services: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        min_length=1,
        max_length=30,
    )
    target_audiences: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        min_length=1,
        max_length=20,
    )
    target_markets: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        min_length=1,
        max_length=20,
    )
    candidates: list[CompetitorCandidate] = Field(min_length=1, max_length=10)
    use_claude_semantics: bool = False
    opportunity_effort_evidence: list[OpportunityEffortEvidence] = Field(
        default_factory=list,
        max_length=100,
    )
    target_query_intents: list[TargetQueryIntent] = Field(
        default_factory=list,
        max_length=30,
    )
    onpage_evidence: OnPageAuditResponse | None = None
    link_evidence: LinkAuditResponse | None = None
    keyword_evidence: KeywordAuditResponse | None = None
    advanced_content_evidence: AdvancedContentAuditResponse | None = None

    @field_validator("audited_at")
    @classmethod
    def audited_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @model_validator(mode="after")
    def validate_evidence_scope(self) -> "CompetitorAuditRequest":
        crawl = self.guava_crawl_evidence
        if any(
            item.observed_at > self.audited_at
            for item in self.opportunity_effort_evidence
        ):
            raise ValueError("audit timestamp predates opportunity effort evidence")
        if (
            sum(
                len(page.semantic_entities)
                for candidate in self.candidates
                for page in candidate.pages
            )
            > MAX_COMPETITOR_SEMANTIC_ANNOTATIONS
        ):
            raise ValueError(
                f"competitor semantic annotations exceed {MAX_COMPETITOR_SEMANTIC_ANNOTATIONS}"
            )
        if (
            sum(
                len(page.snippet_evidence)
                for candidate in self.candidates
                for page in candidate.pages
            )
            > MAX_COMPETITOR_SNIPPET_ANNOTATIONS
        ):
            raise ValueError(
                f"competitor snippet annotations exceed {MAX_COMPETITOR_SNIPPET_ANNOTATIONS}"
            )
        _require_guava_url(crawl.requested_url)
        crawl_urls = {str(page.final_url) for page in crawl.pages}
        page_timestamps = [page.fetched_at for page in crawl.pages]
        if crawl.completed_at is not None:
            page_timestamps.append(crawl.completed_at)
        latest_crawl_timestamp = max(page_timestamps, default=self.audited_at)
        selected_urls = {str(url) for url in self.guava_service_page_urls}
        if not selected_urls.issubset(crawl_urls):
            raise ValueError(
                "Guava Trees service pages must reference supplied crawl pages"
            )
        if len(selected_urls) != len(self.guava_service_page_urls):
            raise ValueError("Guava Trees service page URLs must be unique")
        if self.onpage_evidence is not None:
            onpage = self.onpage_evidence
            if onpage.requested_url != crawl.requested_url:
                raise ValueError(
                    "M4A on-page evidence must match the supplied crawl request"
                )
            if onpage.audited_at > self.audited_at:
                raise ValueError("audit timestamp predates M4A on-page evidence")
            if onpage.audited_at < latest_crawl_timestamp:
                raise ValueError("M4A evidence predates the supplied crawl")
            onpage_urls = (
                {item.url for item in onpage.page_statistics}
                | {item.url for item in onpage.keyword_assessments}
                | {item.url for item in onpage.intent_assessments}
                | {finding.affected_url for finding in onpage.findings}
            )
            if not onpage_urls.issubset(crawl_urls):
                raise ValueError(
                    "M4A findings reference pages outside the supplied crawl"
                )
        if self.link_evidence is not None:
            links = self.link_evidence
            if links.requested_url != crawl.requested_url:
                raise ValueError(
                    "M4B link evidence must match the supplied crawl request"
                )
            if links.audited_at > self.audited_at:
                raise ValueError("audit timestamp predates M4B link evidence")
            if links.audited_at < latest_crawl_timestamp:
                raise ValueError("M4B evidence predates the supplied crawl")
            link_source_urls = {item.source_url for item in links.observations} | {
                item.url for item in links.graph.page_statistics
            }
            if not link_source_urls.issubset(crawl_urls):
                raise ValueError(
                    "M4B evidence references pages outside the supplied crawl"
                )
            page_by_url = {str(page.final_url): page for page in crawl.pages}
            if any(
                item.provenance.page_fetched_at
                != page_by_url[item.source_url].fetched_at
                for item in links.observations
            ):
                raise ValueError(
                    "M4B evidence timestamps conflict with the supplied crawl"
                )
        if self.keyword_evidence is not None:
            keyword = self.keyword_evidence
            if keyword.requested_url != crawl.requested_url:
                raise ValueError(
                    "M5 keyword evidence must match the supplied crawl request"
                )
            if keyword.audited_at > self.audited_at:
                raise ValueError("audit timestamp predates M5 keyword evidence")
            if keyword.audited_at < latest_crawl_timestamp:
                raise ValueError("M5 keyword evidence predates the supplied crawl")
            referenced_keyword_urls = {
                keyword.requested_url,
                *(
                    url
                    for entity in keyword.semantic_entities
                    for url in entity.page_urls
                ),
                *(url for gap in keyword.topic_gaps for url in gap.page_urls),
                *(
                    url
                    for mapping in keyword.page_mappings
                    for url in [mapping.page_url]
                ),
            }
            if not referenced_keyword_urls.issubset(crawl_urls):
                raise ValueError(
                    "M5 keyword evidence references pages outside the supplied crawl"
                )
            entities_by_id = {
                entity.entity_id: entity for entity in keyword.semantic_entities
            }
            entity_urls = {
                entity.entity_id: set(entity.page_urls)
                for entity in keyword.semantic_entities
            }
            crawl_pages_by_url = {str(page.final_url): page for page in crawl.pages}
            for entity in keyword.semantic_entities:
                evidence_urls = {
                    item.page_url
                    for item in entity.evidence
                    if item.page_url is not None
                }
                if evidence_urls != set(entity.page_urls) or any(
                    item.evidence_status != "verified_crawl"
                    or item.page_url not in crawl_pages_by_url
                    or item.observed_at != crawl_pages_by_url[item.page_url].fetched_at
                    for item in entity.evidence
                ):
                    raise ValueError(
                        "M5 semantic entity provenance must match supplied crawl pages and timestamps"
                    )
            if any(
                not set(item.evidence_page_urls).issubset(
                    entity_urls.get(item.source_entity_id, set())
                    & entity_urls.get(item.target_entity_id, set())
                )
                for item in keyword.entity_relationships
            ):
                raise ValueError(
                    "M5 entity relationship provenance must be present on both entities"
                )
            for candidate in self.candidates:
                for page in candidate.pages:
                    for annotation in page.semantic_entities:
                        if annotation.entity_id not in entities_by_id:
                            raise ValueError(
                                "competitor semantic annotations must reference supplied M5 entities"
                            )
                        entity = entities_by_id[annotation.entity_id]
                        known_terms = {
                            _normalize_annotation(entity.label),
                            *(
                                _normalize_annotation(alias)
                                for alias in entity.aliases_observed
                            ),
                        }
                        if (
                            _normalize_annotation(annotation.observed_text)
                            not in known_terms
                        ):
                            raise ValueError(
                                "competitor entity annotation must use an M5-validated label or observed alias"
                            )
            relationships = keyword.entity_relationships
            entity_ids = set(entities_by_id)
            if any(
                item.source_entity_id not in entity_ids
                or item.target_entity_id not in entity_ids
                or not set(item.evidence_page_urls).issubset(crawl_urls)
                for item in relationships
            ):
                raise ValueError(
                    "M5 entity relationships must reference supplied entities and crawl pages"
                )
        elif any(
            page.semantic_entities
            for candidate in self.candidates
            for page in candidate.pages
        ):
            raise ValueError(
                "competitor semantic annotations require validated M5 taxonomy evidence"
            )
        if self.advanced_content_evidence is not None:
            advanced = self.advanced_content_evidence
            if advanced.requested_url != crawl.requested_url:
                raise ValueError(
                    "M6 content evidence must match the supplied crawl request"
                )
            if advanced.audited_at > self.audited_at:
                raise ValueError("audit timestamp predates M6 content evidence")
            if advanced.audited_at < latest_crawl_timestamp:
                raise ValueError("M6 content evidence predates the supplied crawl")
            referenced_content_urls = {
                finding.affected_url for finding in advanced.findings
            } | {profile.url for profile in advanced.profiles}
            referenced_content_urls.update(
                item.url for item in advanced.trust_assessments
            )
            referenced_content_urls.update(
                item.url for item in advanced.snippet_assessments
            )
            referenced_content_urls.update(
                item.affected_url for item in advanced.semantic_advisories
            )
            referenced_content_urls.update(
                item.url for item in advanced.integrated_evidence
            )
            if not referenced_content_urls.issubset(crawl_urls):
                raise ValueError(
                    "M6 content evidence references pages outside the supplied crawl"
                )
            profile_urls = [profile.url for profile in advanced.profiles]
            if len(profile_urls) != len(set(profile_urls)):
                raise ValueError("M6 content profiles must have unique page URLs")
            if any(
                profile.topic_coverage_status == "supported_for_supplied_scope"
                and profile.missing_required_topics
                for profile in advanced.profiles
            ):
                raise ValueError(
                    "M6 topic-completeness fields contain contradictory evidence"
                )
        for page in crawl.pages:
            _require_guava_url(str(page.final_url))
            if crawl.completed_at is not None and page.fetched_at > crawl.completed_at:
                raise ValueError(
                    "crawl completion predates a supplied Guava Trees page"
                )
        candidate_ids = [candidate.candidate_id for candidate in self.candidates]
        candidate_hosts = [
            _normalized_host(str(item.homepage_url)) for item in self.candidates
        ]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("competitor candidate IDs must be unique")
        if len(candidate_hosts) != len(set(candidate_hosts)):
            raise ValueError("competitor candidate domains must be unique")
        first_party_hosts = {
            _normalized_host(crawl.requested_url),
            *(_normalized_host(str(page.final_url)) for page in crawl.pages),
        }
        if any(
            host in ALLOWED_HOSTS or host in first_party_hosts
            for host in candidate_hosts
        ):
            raise ValueError("Guava Trees cannot be supplied as a competitor")
        all_evidence_ids = [
            page.evidence_id
            for candidate in self.candidates
            for page in candidate.pages
        ]
        if len(all_evidence_ids) != len(set(all_evidence_ids)):
            raise ValueError("competitor evidence IDs must be unique across candidates")
        source_references = {
            *crawl_urls,
            *all_evidence_ids,
            *(
                evidence.evidence_id
                for candidate in self.candidates
                for page in candidate.pages
                for evidence in page.trust_evidence
            ),
            *(
                evidence.entity_id
                for candidate in self.candidates
                for page in candidate.pages
                for evidence in page.semantic_entities
            ),
            *(
                evidence.source_reference
                for candidate in self.candidates
                for page in candidate.pages
                for evidence in [*page.semantic_entities, *page.snippet_evidence]
            ),
        }
        if self.keyword_evidence is not None:
            source_references.update(
                {
                    self.keyword_evidence.audit_id,
                    *(
                        item.entity_id
                        for item in self.keyword_evidence.semantic_entities
                    ),
                    *(
                        item.cluster_id
                        for item in self.keyword_evidence.keyword_clusters
                    ),
                }
            )
        if self.advanced_content_evidence is not None:
            source_references.add(self.advanced_content_evidence.audit_id)
        if self.onpage_evidence is not None:
            source_references.add(self.onpage_evidence.audit_id)
        if self.link_evidence is not None:
            source_references.add(self.link_evidence.audit_id)
        if any(
            item.source_reference not in source_references
            for item in self.opportunity_effort_evidence
        ):
            raise ValueError("opportunity effort evidence references an unknown source")
        effort_topics = [
            _normalize_annotation(item.topic)
            for item in self.opportunity_effort_evidence
        ]
        if len(effort_topics) != len(set(effort_topics)):
            raise ValueError("opportunity effort evidence topics must be unique")
        total_pages = sum(len(candidate.pages) for candidate in self.candidates)
        if total_pages > 50:
            raise ValueError("competitor evidence exceeds 50 pages")
        imported_topic_count = len(self.target_services) + (
            len(self.keyword_evidence.topic_gaps)
            + len(self.keyword_evidence.semantic_entities)
            if self.keyword_evidence is not None
            else 0
        )
        if imported_topic_count > MAX_COMPETITOR_ANALYSIS_TOPICS:
            raise ValueError(
                f"combined competitor analysis topics exceed {MAX_COMPETITOR_ANALYSIS_TOPICS}"
            )
        source_timestamps = [
            page.observed_at
            for candidate in self.candidates
            for page in candidate.pages
        ]
        if crawl.completed_at is not None:
            source_timestamps.append(crawl.completed_at)
        source_timestamps.extend(page.fetched_at for page in crawl.pages)
        if source_timestamps and self.audited_at < max(source_timestamps):
            raise ValueError("audit timestamp predates supplied source evidence")
        if any(
            item.observed_at > self.audited_at for item in self.target_query_intents
        ):
            raise ValueError("audit timestamp predates target-query intent evidence")
        return self


class CompetitorQualification(StrictModel):
    candidate_id: str
    name: str
    classification: CompetitorClass
    confidence: Literal["high", "medium", "low", "insufficient"]
    rationale: str
    evidence_refs: list[str] = Field(max_length=20)
    limitations: list[str] = Field(max_length=10)


class CompetitorGap(StrictModel):
    finding_id: str = Field(pattern=r"^M7-[a-f0-9]{16}$")
    candidate_id: str
    topic: str
    status: GapStatus
    guava_page_urls: list[AnyHttpUrl] = Field(min_length=1, max_length=10)
    competitor_evidence_refs: list[str] = Field(min_length=1, max_length=10)
    guava_evidence_refs: list[str] = Field(default_factory=list, max_length=20)
    rationale: str
    human_review_required: bool = True
    relationship_status: Literal["not_applicable", "validated_m5_relationship"] = (
        "not_applicable"
    )


class ComparisonObservation(StrictModel):
    candidate_id: str
    competitor_page_url: AnyHttpUrl
    dimension: ComparisonDimension
    status: ComparisonStatus | EvidenceReviewStatus
    summary: str = Field(min_length=1, max_length=500)
    competitor_evidence_refs: list[str] = Field(max_length=10)
    guava_evidence_refs: list[str] = Field(max_length=20)


class CompetitorOpportunity(StrictModel):
    opportunity_id: str = Field(pattern=r"^M7-[a-f0-9]{16}$")
    candidate_id: str
    affected_url: AnyHttpUrl
    opportunity: str
    classification: Literal[
        "improve_existing_page",
        "research_supporting_topic",
        "clarify_positioning",
        "collect_first_party_evidence",
        "propose_candidate_supporting_page",
        "improve_content_clarity",
    ]
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]
    priority: Literal["high", "medium", "low", "not_prioritized"]
    priority_rationale: str
    priority_evidence_refs: list[
        Annotated[str, Field(min_length=1, max_length=200)]
    ] = Field(
        default_factory=list,
        max_length=10,
    )
    confidence: Literal["high", "medium", "low", "insufficient"]
    competitor_evidence_refs: list[str] = Field(min_length=1, max_length=10)
    guava_evidence_refs: list[str] = Field(max_length=20)
    human_review_required: bool = True
    acceptance_test: str
    observed_comparison: str = Field(default="", max_length=500)
    limitations: list[str] = Field(default_factory=list, max_length=10)


class CompetitorSemanticAdvisory(StrictModel):
    candidate_id: str = Field(min_length=1, max_length=80)
    competitor_page_url: AnyHttpUrl
    finding_type: Literal[
        "service_positioning",
        "semantic_relationship",
        "search_intent",
        "technical_difference",
        "differentiation_candidate",
        "research_candidate",
    ]
    summary: str = Field(min_length=1, max_length=400)
    recommendation: Literal[
        "Have an editor compare the cited evidence.",
        "Have an editor verify the cited evidence.",
        "Ask a subject-matter expert to review the cited evidence.",
        "Research this question before taking action.",
    ]
    evidence_refs: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        min_length=1,
        max_length=10,
    )
    confidence: float = Field(ge=0, le=1)
    limitations: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        min_length=1,
        max_length=5,
    )
    human_review_required: Literal[True] = True


class CompetitorSemanticOutput(StrictModel):
    findings: list[CompetitorSemanticAdvisory] = Field(max_length=100)
    limitations: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        min_length=1,
        max_length=10,
    )


class CompetitorSemanticFinding(CompetitorSemanticAdvisory):
    finding_id: str = Field(pattern=r"^M7-[a-f0-9]{16}$")


class SemanticModelMetadata(StrictModel):
    task_category: Literal["content_evaluation", "complex_strategy"]
    tier: Literal["balanced", "advanced"]
    model_id: str = Field(min_length=1, max_length=120)
    effort: Literal["low", "medium", "high", "max"]
    estimated_cost_usd: float = Field(ge=0)
    reconciled_cost_usd: float | None = Field(default=None, ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)


class CompetitorAuditResponse(StrictModel):
    audited_at: datetime
    qualifications: list[CompetitorQualification] = Field(max_length=10)
    comparisons: list[ComparisonObservation] = Field(max_length=3100)
    gaps: list[CompetitorGap] = Field(max_length=3000)
    opportunities: list[CompetitorOpportunity] = Field(max_length=3000)
    limitations: list[str] = Field(min_length=1, max_length=20)
    semantic_analysis_status: SemanticAnalysisStatus = "not_requested"
    semantic_model: SemanticModelMetadata | None = None
    semantic_findings: list[CompetitorSemanticFinding] = Field(
        default_factory=list,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_semantic_response(self) -> "CompetitorAuditResponse":
        finding_ids = [item.finding_id for item in self.semantic_findings]
        if len(finding_ids) != len(set(finding_ids)):
            raise ValueError("semantic finding IDs must be unique")
        if self.semantic_analysis_status == "completed" and self.semantic_model is None:
            raise ValueError("completed semantic analysis requires model metadata")
        if self.semantic_analysis_status != "completed" and self.semantic_findings:
            raise ValueError("semantic findings require completed semantic analysis")
        return self


def _normalized_host(url: str) -> str:
    hostname = urlsplit(url).hostname or ""
    return hostname.removeprefix("www.").casefold()


def _require_guava_url(url: str) -> None:
    try:
        parse_public_url(url)
    except (ValueError, UrlRejected) as exc:
        raise ValueError(
            "First-party crawl evidence must use an authorized HTTPS host with public DNS syntax"
        ) from exc
