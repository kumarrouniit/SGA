import ipaddress
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from sga.crawler.schemas import CrawlResponse
from sga.crawler.urls import ALLOWED_HOSTS
from sga.schemas import StrictModel

CompetitorClass = Literal[
    "direct_competitor",
    "adjacent_competitor",
    "informational_reference",
    "unrelated",
    "insufficient_evidence",
]
GapStatus = Literal["OBSERVED_GAP", "CANDIDATE_GAP", "NOT_ASSESSED"]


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
    if (
        host in ALLOWED_HOSTS
        or host.endswith(".guavatrees.com")
        or host == "localhost"
    ):
        raise ValueError("competitor evidence must not use an authorized Guava Trees host")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("competitor evidence URLs must use a hostname, not an IP address")
    path = parsed.path or "/"
    normalized = urlunsplit(("https", host, path, "", ""))
    if raw != normalized:
        raise ValueError("competitor evidence URLs must use normalized host and path")
    return value


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value


class CompetitorPageEvidence(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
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
    extraction_complete: bool = False

    @field_validator("url")
    @classmethod
    def require_canonical_external_url(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        return _canonical_external_url(value)

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)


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
    business_type: Literal["service_provider", "publisher", "reference", "unknown"] = "unknown"
    evidence_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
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
            raise ValueError("competitor page URLs must match the candidate homepage host")
        page_ids = [page.evidence_id for page in self.pages]
        if len(page_ids) != len(set(page_ids)):
            raise ValueError("competitor page evidence IDs must be unique")
        if len({str(page.url) for page in self.pages}) != len(self.pages):
            raise ValueError("competitor page URLs must be unique")
        if not set(self.profile.evidence_ids).issubset(page_ids):
            raise ValueError("profile evidence IDs must reference supplied competitor pages")
        return self


class CompetitorAuditRequest(StrictModel):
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

    @field_validator("audited_at")
    @classmethod
    def audited_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @model_validator(mode="after")
    def validate_evidence_scope(self) -> "CompetitorAuditRequest":
        crawl = self.guava_crawl_evidence
        _require_guava_url(crawl.requested_url)
        crawl_urls = {str(page.final_url) for page in crawl.pages}
        selected_urls = {str(url) for url in self.guava_service_page_urls}
        if not selected_urls.issubset(crawl_urls):
            raise ValueError("Guava Trees service pages must reference supplied crawl pages")
        for page in crawl.pages:
            _require_guava_url(str(page.final_url))
            if (
                crawl.completed_at is not None
                and page.fetched_at > crawl.completed_at
            ):
                raise ValueError("crawl completion predates a supplied Guava Trees page")
        candidate_ids = [candidate.candidate_id for candidate in self.candidates]
        candidate_hosts = [_normalized_host(str(item.homepage_url)) for item in self.candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("competitor candidate IDs must be unique")
        if len(candidate_hosts) != len(set(candidate_hosts)):
            raise ValueError("competitor candidate domains must be unique")
        if any(host in ALLOWED_HOSTS for host in candidate_hosts):
            raise ValueError("Guava Trees cannot be supplied as a competitor")
        all_evidence_ids = [
            page.evidence_id
            for candidate in self.candidates
            for page in candidate.pages
        ]
        if len(all_evidence_ids) != len(set(all_evidence_ids)):
            raise ValueError("competitor evidence IDs must be unique across candidates")
        total_pages = sum(len(candidate.pages) for candidate in self.candidates)
        if total_pages > 50:
            raise ValueError("competitor evidence exceeds 50 pages")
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
    rationale: str
    human_review_required: bool = True


class CompetitorAuditResponse(StrictModel):
    audited_at: datetime
    qualifications: list[CompetitorQualification] = Field(max_length=10)
    gaps: list[CompetitorGap] = Field(max_length=300)
    limitations: list[str] = Field(min_length=1, max_length=20)


def _normalized_host(url: str) -> str:
    hostname = urlsplit(url).hostname or ""
    return hostname.removeprefix("www.").casefold()


def _require_guava_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError("Guava Trees crawl evidence must use an authorized HTTPS host")
