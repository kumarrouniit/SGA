import hashlib
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from sga.schemas import StrictModel

CrawlFailureCode = Literal[
    "url_rejected",
    "dns_rejected",
    "robots_unavailable",
    "robots_disallowed",
    "sitemap_unavailable",
    "redirect_limit",
    "redirect_missing_location",
    "redirect_loop",
    "timeout",
    "request_failed",
    "response_too_large",
    "unsupported_content_type",
    "http_error",
    "parse_error",
]
StructuredMarkupFormat = Literal["json_ld", "microdata", "rdfa"]
HeadingTag = Literal["h1", "h2", "h3", "h4", "h5", "h6"]
MainContentSource = Literal["main", "article", "role_main", "body", "legacy_or_unknown"]


class CrawlRequest(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    max_pages: int = Field(default=10, ge=1, le=10)
    max_depth: int = Field(default=1, ge=0, le=2)


class LinkEvidence(StrictModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    url: AnyHttpUrl = Field(max_length=2048)
    anchor_text: str = Field(max_length=1000)
    destination: Literal["internal", "outbound"]
    rel: list[Annotated[str, Field(max_length=50)]] = Field(max_length=20)
    target: str | None = Field(default=None, max_length=50)
    raw_destination: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=False, max_length=2048),
        ]
        | None
    ) = None
    image_alt_text: str | None = Field(default=None, max_length=1000)
    aria_label: str | None = Field(default=None, max_length=1000)
    title_text: str | None = Field(default=None, max_length=1000)
    context: str | None = Field(default=None, max_length=1000)


class ImageEvidence(StrictModel):
    url: AnyHttpUrl = Field(max_length=2048)
    alt: str | None = Field(default=None, max_length=1000)


class HeadingEvidence(StrictModel):
    tag: HeadingTag
    text: str = Field(max_length=500)


class ContentBlockEvidence(StrictModel):
    kind: Literal["paragraph"] = "paragraph"
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    excerpt: str = Field(max_length=180)
    word_count: int = Field(ge=0, le=10_000)


class StructuredMarkupEvidence(StrictModel):
    format: StructuredMarkupFormat
    block_index: int = Field(ge=0, le=39)
    source_page_url: AnyHttpUrl = Field(max_length=2048)
    source_ref: str = Field(pattern=r"^markup-[a-f0-9]{16}$")
    markup: str = Field(max_length=20_000)

    @model_validator(mode="after")
    def source_ref_matches_markup(self) -> "StructuredMarkupEvidence":
        digest = hashlib.sha256(
            (
                f"{self.format}\0{self.block_index}\0{self.source_page_url}"
                f"\0{self.markup}"
            ).encode()
        ).hexdigest()[:16]
        if self.source_ref != f"markup-{digest}":
            raise ValueError("source_ref must identify the supplied markup")
        return self


class RedirectEvidence(StrictModel):
    source_url: AnyHttpUrl = Field(max_length=2048)
    destination_url: AnyHttpUrl = Field(max_length=2048)
    status_code: int = Field(ge=300, le=399)

    @field_validator("status_code")
    @classmethod
    def status_code_must_be_redirect(cls, value: int) -> int:
        if value not in {301, 302, 303, 307, 308}:
            raise ValueError("status_code must be a supported redirect status")
        return value


class PageEvidence(StrictModel):
    final_url: AnyHttpUrl = Field(max_length=2048)
    http_status: int = Field(ge=100, le=599)
    requested_url: AnyHttpUrl | None = Field(default=None, max_length=2048)
    redirects: list[RedirectEvidence] = Field(default_factory=list, max_length=5)
    page_title: str | None = Field(default=None, max_length=500)
    meta_description: str | None = Field(default=None, max_length=2000)
    title_declarations: list[Annotated[str, Field(max_length=500)]] = Field(
        default_factory=list,
        max_length=10,
    )
    meta_description_declarations: list[Annotated[str, Field(max_length=2000)]] = Field(
        default_factory=list, max_length=10
    )
    metadata_declarations_available: bool = False
    headings: list[Annotated[str, Field(max_length=500)]] = Field(max_length=100)
    heading_elements: list[HeadingEvidence] = Field(
        default_factory=list, max_length=100
    )
    heading_structure_available: bool = False
    canonical_url: AnyHttpUrl | None = Field(default=None, max_length=2048)
    canonical_declarations: list[Annotated[str, Field(max_length=2048)]] = Field(
        default_factory=list,
        max_length=10,
    )
    meta_robots: list[Annotated[str, Field(max_length=100)]] = Field(max_length=40)
    internal_links: list[LinkEvidence] = Field(max_length=200)
    outbound_links: list[LinkEvidence] = Field(max_length=200)
    images: list[ImageEvidence] = Field(max_length=100)
    main_text: str = Field(max_length=20_000)
    word_count: int = Field(ge=0)
    main_content_available: bool = False
    main_content_source: MainContentSource = "legacy_or_unknown"
    content_blocks: list[ContentBlockEvidence] = Field(
        default_factory=list, max_length=30
    )
    content_blocks_available: bool = False
    structured_data_markup: list[StructuredMarkupEvidence] = Field(
        default_factory=list,
        max_length=40,
    )
    structured_data_extraction_available: bool = False
    structured_data_markup_truncated: bool = False
    link_evidence_available: bool = False
    link_evidence_complete: bool = False
    fetched_at: datetime
    content_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("fetched_at")
    @classmethod
    def fetched_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fetched_at must include a timezone")
        return value

    @model_validator(mode="after")
    def complete_link_evidence_requires_available_extraction(self) -> "PageEvidence":
        if self.link_evidence_complete and not self.link_evidence_available:
            raise ValueError("link_evidence_complete requires link_evidence_available")
        return self

    @model_validator(mode="after")
    def validate_structured_data_evidence(self) -> "PageEvidence":
        if (
            self.structured_data_markup
            and not self.structured_data_extraction_available
        ):
            raise ValueError(
                "structured markup requires available structured-data extraction"
            )
        if any(
            item.source_page_url != self.final_url
            for item in self.structured_data_markup
        ):
            raise ValueError("structured markup source page must match final_url")
        total_bytes = sum(
            len(item.markup.encode("utf-8")) for item in self.structured_data_markup
        )
        if total_bytes > 100_000:
            raise ValueError("structured markup evidence exceeds the 100 KB page limit")
        return self


class CrawlFailure(StrictModel):
    url: str = Field(max_length=2048)
    code: CrawlFailureCode
    message: str = Field(max_length=300)
    http_status: int | None = Field(default=None, ge=400, le=599)


class CrawlResponse(StrictModel):
    requested_url: str = Field(max_length=2048)
    pages: list[PageEvidence] = Field(max_length=10)
    failures: list[CrawlFailure] = Field(max_length=50)
    sitemap_urls: list[AnyHttpUrl] = Field(default_factory=list, max_length=2000)
    site_discovery_urls: list[AnyHttpUrl] = Field(default_factory=list, max_length=2000)
    site_discovery_complete: bool = False
    crawl_coverage_complete: bool = False
    request_count: int = Field(ge=0)
    elapsed_ms: float = Field(ge=0)
    cached: bool = False
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_coverage_evidence(self) -> "CrawlResponse":
        if self.site_discovery_complete and not self.site_discovery_urls:
            raise ValueError("site_discovery_complete requires site_discovery_urls")
        if self.crawl_coverage_complete and not self.site_discovery_complete:
            raise ValueError("crawl_coverage_complete requires complete site discovery")
        return self

    @field_validator("completed_at")
    @classmethod
    def completed_at_must_be_timezone_aware(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("completed_at must include a timezone")
        return value
