import ipaddress
import re
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from sga.crawler.errors import UrlRejected
from sga.crawler.urls import ALLOWED_HOSTS, canonical_public_url
from sga.schemas import StrictModel

CONTRACT_VERSION = "2.0"
INTENT_VOCABULARY_VERSION = "keyword-intent-2026-10-22"
INTENT_LABELS = frozenset(
    {
        "informational",
        "navigational",
        "commercial",
        "commercial_investigation",
        "local",
        "transactional",
        "mixed",
        "unknown",
    }
)
MAX_MARKET_SCOPES = 10
MAX_LANGUAGE_SCOPES = 10
MAX_SOURCE_REFERENCES = 2_000
MAX_EVIDENCE_RECORDS = 5_000
MAX_KEYWORD_CANDIDATES = 500
UNAVAILABLE_METRICS = frozenset(
    {
        "search_volume",
        "ranking_position",
        "keyword_difficulty",
        "cost_per_click",
        "traffic",
        "clicks",
        "conversions",
    }
)
SUPPORTED_COUNTRY_CODES = frozenset({"AE", "BH", "IN", "KW", "OM", "QA", "SA"})
SUPPORTED_REGIONS = {
    "AE": frozenset({"AE-AZ", "AE-AJ", "AE-DU", "AE-FU", "AE-RK", "AE-SH", "AE-UQ"}),
    "IN": frozenset({"IN-DL", "IN-GJ", "IN-KA", "IN-MH", "IN-TN"}),
    "SA": frozenset(
        {
            "SA-01",
            "SA-02",
            "SA-03",
            "SA-04",
            "SA-05",
            "SA-06",
            "SA-07",
            "SA-08",
            "SA-09",
            "SA-10",
            "SA-11",
            "SA-12",
            "SA-13",
        }
    ),
}
_EVIDENCE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_LANGUAGE_TAG = re.compile(
    r"^[a-z]{2,3}(?:-[a-z]{3}){0,3}(?:-[A-Z][a-z]{3})?"
    r"(?:-(?:[A-Z]{2}|[0-9]{3}))?"
    r"(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*$"
)
_REGION_CODE = re.compile(r"^[A-Z0-9-]{1,20}$")

IntentV2 = Literal[
    "informational",
    "navigational",
    "commercial",
    "commercial_investigation",
    "local",
    "transactional",
    "mixed",
    "unknown",
]
SourceModule = Literal["M2", "M3", "M4A", "M4B", "M5", "M6", "M7"]
SourceOwnership = Literal["first_party", "competitor", "provider", "analyst"]
VerificationStatus = Literal[
    "verified_crawl",
    "provider_reported",
    "independently_verified",
    "analyst_supplied",
    "unverified",
    "insufficient",
]
EvidenceKind = Literal[
    "observation",
    "interpretation",
    "candidate_recommendation",
]
V2SourceType = Literal[
    "m5_keyword_candidate",
    "m6_content_finding",
    "m6_integrated_evidence",
    "m7_competitor_page",
    "provider_gsc_observation",
    "provider_serp_observation",
]
UnavailableMetric = Literal[
    "search_volume",
    "ranking_position",
    "keyword_difficulty",
    "cost_per_click",
    "traffic",
    "clicks",
    "conversions",
]


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return value


def canonical_first_party_url(value: str) -> str:
    try:
        return canonical_public_url(value)
    except (UrlRejected, ValueError) as exc:
        raise ValueError("URL must use the existing authorized HTTPS policy") from exc


def canonical_competitor_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise ValueError("competitor URL is malformed") from exc
    hostname = parts.hostname
    if (
        parts.scheme != "https"
        or hostname is None
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or hostname.endswith(".")
        or "%" in parts.netloc
        or hostname.casefold() in ALLOWED_HOSTS
        or hostname.casefold().endswith(".guavatrees.com")
    ):
        raise ValueError("competitor URL must be an external canonical HTTPS URL")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise ValueError("competitor URLs must use a hostname, not an IP address")
    canonical = f"https://{hostname.casefold()}{parts.path or '/'}"
    if value != canonical:
        raise ValueError("competitor URL must not contain a query or fragment")
    return canonical


class MarketScope(StrictModel):
    market_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")
    country_code: str = Field(min_length=2, max_length=2, pattern=r"^[A-Z]{2}$")
    region_code: str | None = Field(default=None, max_length=20)
    language_code: str | None = Field(default=None, max_length=35)
    data_source_market_coverage: list[
        Annotated[
            str,
            Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$"),
        ]
    ] = Field(default_factory=list, max_length=20)

    @field_validator("region_code")
    @classmethod
    def validate_region_code(cls, value: str | None) -> str | None:
        if value is not None and not _REGION_CODE.fullmatch(value):
            raise ValueError(
                "region_code must use the explicit uppercase region format"
            )
        return value

    @field_validator("language_code")
    @classmethod
    def validate_language_code(cls, value: str | None) -> str | None:
        if value is not None and not _LANGUAGE_TAG.fullmatch(value):
            raise ValueError("language_code must be a canonical BCP 47 language tag")
        return value

    @field_validator("data_source_market_coverage")
    @classmethod
    def unique_coverage(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("data-source market coverage entries must be unique")
        return value

    @model_validator(mode="after")
    def validate_country_region(self) -> "MarketScope":
        if self.country_code not in SUPPORTED_COUNTRY_CODES:
            raise ValueError(
                "country_code is not in the currently supported market set"
            )
        if (
            self.region_code is not None
            and self.region_code
            not in SUPPORTED_REGIONS.get(
                self.country_code,
                frozenset(),
            )
        ):
            raise ValueError(
                "region_code is not in the validated region set for this country"
            )
        return self


class AggregateMarketComparison(StrictModel):
    aggregate_id: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )
    market_ids: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        min_length=2,
        max_length=MAX_MARKET_SCOPES,
    )
    rationale: str = Field(min_length=1, max_length=300)

    @field_validator("market_ids")
    @classmethod
    def market_ids_must_be_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("aggregate comparison market IDs must be unique")
        return value


class KeywordResearchSettings(StrictModel):
    maximum_evidence_age_days: int = Field(default=365, ge=1, le=3_650)
    include_m6_content_evidence: bool = True
    include_m7_competitor_evidence: bool = True


class RegisteredEvidenceReference(StrictModel):
    module: SourceModule
    evidence_id: str = Field(min_length=1, max_length=100)
    parent_audit_id: str | None = Field(default=None, max_length=100)
    ownership: SourceOwnership
    canonical_property_url: str | None = Field(default=None, max_length=2048)
    canonical_page_url: str | None = Field(default=None, max_length=2048)
    canonical_competitor_url: str | None = Field(default=None, max_length=2048)
    market_id: str | None = Field(default=None, max_length=80)
    language_code: str | None = Field(default=None, max_length=35)
    provider_name: str | None = Field(default=None, max_length=100)

    @field_validator("evidence_id")
    @classmethod
    def validate_evidence_id(cls, value: str) -> str:
        if not _EVIDENCE_ID.fullmatch(value):
            raise ValueError("evidence_id contains unsupported characters")
        return value

    @field_validator("canonical_property_url", "canonical_page_url")
    @classmethod
    def canonicalize_property_urls(cls, value: str | None) -> str | None:
        return canonical_first_party_url(value) if value is not None else None

    @field_validator("canonical_competitor_url")
    @classmethod
    def validate_competitor_url(cls, value: str | None) -> str | None:
        return canonical_competitor_url(value) if value is not None else None

    @field_validator("language_code")
    @classmethod
    def validate_reference_language(cls, value: str | None) -> str | None:
        if value is not None and not _LANGUAGE_TAG.fullmatch(value):
            raise ValueError("language_code must be a canonical BCP 47 language tag")
        return value

    @model_validator(mode="after")
    def validate_ownership_scope(self) -> "RegisteredEvidenceReference":
        if self.ownership == "competitor":
            if self.module != "M7":
                raise ValueError("only M7 references may be competitor-owned")
            if self.canonical_competitor_url is None:
                raise ValueError("competitor references require a competitor URL")
            if (
                self.canonical_page_url is not None
                or self.canonical_property_url is not None
            ):
                raise ValueError(
                    "competitor references cannot claim first-party URL scope"
                )
            if self.parent_audit_id is not None:
                raise ValueError("M7 does not expose a competitor parent audit ID")
        elif self.canonical_competitor_url is not None:
            raise ValueError(
                "non-competitor references cannot claim competitor URL scope"
            )
        if self.module == "M7" and self.ownership != "competitor":
            raise ValueError("M7 references must remain competitor-owned")
        if (
            self.canonical_property_url
            and self.canonical_page_url
            and urlsplit(self.canonical_property_url).hostname
            != urlsplit(self.canonical_page_url).hostname
        ):
            raise ValueError("registered first-party page conflicts with its property")
        return self


class ExistingAuditReference(StrictModel):
    module: Literal["M5", "M6", "M7"]
    audit_id: str | None = Field(default=None, min_length=1, max_length=100)
    evidence_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=MAX_SOURCE_REFERENCES,
    )

    @model_validator(mode="after")
    def validate_exposed_audit_identity(self) -> "ExistingAuditReference":
        if self.module in {"M5", "M6"} and self.audit_id is None:
            raise ValueError(f"{self.module} audit reference requires an audit ID")
        if self.module == "M7" and self.audit_id is not None:
            raise ValueError("M7 responses do not expose an audit ID")
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("audit evidence references must be unique")
        return self


class KeywordResearchV2Request(StrictModel):
    audit_id: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )
    audited_at: datetime
    canonical_property_url: str = Field(min_length=1, max_length=2048)
    authorized_target_pages: list[
        Annotated[str, Field(min_length=1, max_length=2048)]
    ] = Field(default_factory=list, max_length=10)
    market_scopes: list[MarketScope] = Field(
        default_factory=list,
        max_length=MAX_MARKET_SCOPES,
    )
    requested_language_scopes: list[
        Annotated[str, Field(min_length=2, max_length=35)]
    ] = Field(default_factory=list, max_length=MAX_LANGUAGE_SCOPES)
    existing_audit_references: list[ExistingAuditReference] = Field(
        default_factory=list,
        max_length=3,
    )
    trusted_source_references: list[RegisteredEvidenceReference] = Field(
        default_factory=list,
        max_length=MAX_SOURCE_REFERENCES,
    )
    aggregate_market_comparison: AggregateMarketComparison | None = None
    settings: KeywordResearchSettings = Field(default_factory=KeywordResearchSettings)

    @field_validator("audited_at")
    @classmethod
    def audited_at_must_be_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @field_validator("canonical_property_url")
    @classmethod
    def canonicalize_property(cls, value: str) -> str:
        return canonical_first_party_url(value)

    @field_validator("authorized_target_pages")
    @classmethod
    def canonicalize_target_pages(cls, value: list[str]) -> list[str]:
        return [canonical_first_party_url(item) for item in value]

    @field_validator("requested_language_scopes")
    @classmethod
    def validate_language_scopes(cls, value: list[str]) -> list[str]:
        if any(not _LANGUAGE_TAG.fullmatch(item) for item in value):
            raise ValueError("language scopes must use canonical BCP 47 tags")
        if len(value) != len(set(value)):
            raise ValueError("requested language scopes must be unique")
        return value

    @model_validator(mode="after")
    def validate_request_scope(self) -> "KeywordResearchV2Request":
        property_host = urlsplit(self.canonical_property_url).hostname
        if len(self.authorized_target_pages) != len(set(self.authorized_target_pages)):
            raise ValueError("authorized target pages must be unique")
        if any(
            urlsplit(page).hostname != property_host
            for page in self.authorized_target_pages
        ):
            raise ValueError(
                "authorized target pages must belong to the target property"
            )
        market_ids = [item.market_id for item in self.market_scopes]
        if len(market_ids) != len(set(market_ids)):
            raise ValueError("market IDs must be unique")
        if any(
            item.language_code is not None
            and item.language_code not in self.requested_language_scopes
            for item in self.market_scopes
        ):
            raise ValueError(
                "market language must be included in requested language scope"
            )
        audit_modules = [item.module for item in self.existing_audit_references]
        if len(audit_modules) != len(set(audit_modules)):
            raise ValueError("existing audit references must be unique by module")
        source_keys = [item.evidence_id for item in self.trusted_source_references]
        if len(source_keys) != len(set(source_keys)):
            raise ValueError("trusted source evidence IDs must be globally unique")
        market_id_set = set(market_ids)
        for source in self.trusted_source_references:
            if (
                source.canonical_property_url is not None
                and urlsplit(source.canonical_property_url).hostname != property_host
                and source.ownership == "first_party"
            ):
                raise ValueError(
                    "first-party source property conflicts with target property"
                )
            if source.market_id is not None and source.market_id not in market_id_set:
                raise ValueError("source market is outside requested market scope")
            if (
                source.language_code is not None
                and source.language_code not in self.requested_language_scopes
            ):
                raise ValueError("source language is outside requested language scope")
        if self.aggregate_market_comparison is not None and not set(
            self.aggregate_market_comparison.market_ids
        ).issubset(market_id_set):
            raise ValueError("aggregate comparison references an unrequested market")
        return self


class FieldProvenance(StrictModel):
    field_name: str = Field(min_length=1, max_length=100)
    source_reference: str = Field(min_length=1, max_length=2048)
    source_module: SourceModule
    observed_value: str = Field(max_length=500)
    verification_status: VerificationStatus
    observed_at: datetime | None = None
    canonical_page_url: str | None = Field(default=None, max_length=2048)
    market_id: str | None = Field(default=None, max_length=80)
    language_code: str | None = Field(default=None, max_length=35)

    @field_validator("observed_at")
    @classmethod
    def observed_at_must_be_aware(cls, value: datetime | None) -> datetime | None:
        return _aware(value) if value is not None else None

    @field_validator("canonical_page_url")
    @classmethod
    def canonicalize_page_url(cls, value: str | None) -> str | None:
        return canonical_first_party_url(value) if value is not None else None

    @field_validator("language_code")
    @classmethod
    def validate_field_language(cls, value: str | None) -> str | None:
        if value is not None and not _LANGUAGE_TAG.fullmatch(value):
            raise ValueError("language_code must be a canonical BCP 47 tag")
        return value


class IntentNormalization(StrictModel):
    original_label: str = Field(min_length=1, max_length=50)
    normalized_label: IntentV2
    vocabulary_version: str = INTENT_VOCABULARY_VERSION
    normalization_note: str = Field(min_length=1, max_length=300)
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]

    @model_validator(mode="after")
    def validate_normalization(self) -> "IntentNormalization":
        if self.original_label in INTENT_LABELS:
            if self.normalized_label != self.original_label:
                raise ValueError(
                    "known intent labels must not be semantically relabeled"
                )
        elif (
            self.normalized_label != "unknown"
            or self.evidence_sufficiency != "insufficient"
        ):
            raise ValueError("unrecognized intent labels must remain insufficient")
        if self.original_label in {
            "mixed",
            "unknown",
        } and self.evidence_sufficiency not in {
            "low",
            "insufficient",
        }:
            raise ValueError(
                "mixed and unknown intents cannot carry confident sufficiency"
            )
        return self


class M5PageMappingV2(StrictModel):
    page_url: str = Field(min_length=1, max_length=2048)
    mapping_status: Literal["candidate", "not_assessed"]
    relevance_score: float = Field(ge=0, le=1)
    relevance_evidence: list[str] = Field(max_length=10)
    intent_compatibility: Literal["compatible", "different", "not_assessed"]
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]
    candidate_role: Literal["primary", "secondary"]
    limitation: str = Field(min_length=1, max_length=500)

    @field_validator("page_url")
    @classmethod
    def validate_page_url(cls, value: str) -> str:
        return canonical_first_party_url(value)


class KeywordEvidenceRecord(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=100)
    source_type: V2SourceType
    source_identity: str = Field(min_length=1, max_length=100)
    parent_audit_id: str | None = Field(default=None, max_length=100)
    ownership: SourceOwnership
    canonical_property_url: str | None = Field(default=None, max_length=2048)
    canonical_page_url: str | None = Field(default=None, max_length=2048)
    canonical_competitor_url: str | None = Field(default=None, max_length=2048)
    provider_name: str | None = Field(default=None, max_length=100)
    collection_timestamp: datetime | None = None
    observed_at: datetime | None = None
    observation_timestamps: list[datetime] = Field(default_factory=list, max_length=100)
    observation_start: datetime | None = None
    observation_end: datetime | None = None
    market_id: str | None = Field(default=None, max_length=80)
    language_code: str | None = Field(default=None, max_length=35)
    verification_status: VerificationStatus
    evidence_kind: EvidenceKind
    observation: str = Field(min_length=1, max_length=2_000)
    interpretation: str | None = Field(default=None, max_length=1_000)
    source_intent: IntentNormalization | None = None
    field_provenance: list[FieldProvenance] = Field(
        default_factory=list,
        max_length=100,
    )
    missing_fields: list[str] = Field(default_factory=list, max_length=30)
    unsupported_fields: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(min_length=1, max_length=20)

    @field_validator(
        "collection_timestamp",
        "observed_at",
        "observation_start",
        "observation_end",
    )
    @classmethod
    def timestamps_must_be_aware(cls, value: datetime | None) -> datetime | None:
        return _aware(value) if value is not None else None

    @field_validator("canonical_property_url", "canonical_page_url")
    @classmethod
    def canonicalize_first_party_urls(cls, value: str | None) -> str | None:
        return canonical_first_party_url(value) if value is not None else None

    @field_validator("canonical_competitor_url")
    @classmethod
    def validate_competitor_url(cls, value: str | None) -> str | None:
        return canonical_competitor_url(value) if value is not None else None

    @field_validator("language_code")
    @classmethod
    def validate_evidence_language(cls, value: str | None) -> str | None:
        if value is not None and not _LANGUAGE_TAG.fullmatch(value):
            raise ValueError("language_code must be a canonical BCP 47 tag")
        return value

    @field_validator("unsupported_fields")
    @classmethod
    def reject_fabricated_metric_values(cls, value: list[str]) -> list[str]:
        if set(value) != UNAVAILABLE_METRICS or len(value) != len(UNAVAILABLE_METRICS):
            raise ValueError("all unsupported SEO metrics must remain unavailable")
        return value

    @model_validator(mode="after")
    def validate_observation_period(self) -> "KeywordEvidenceRecord":
        if (
            self.observation_start is not None
            and self.observation_end is not None
            and self.observation_start > self.observation_end
        ):
            raise ValueError("observation_start must not follow observation_end")
        if any(
            value.tzinfo is None or value.utcoffset() is None
            for value in self.observation_timestamps
        ):
            raise ValueError("observation timestamps must include a timezone")
        if self.observation_timestamps and len(self.observation_timestamps) != len(
            set(self.observation_timestamps)
        ):
            raise ValueError("observation timestamps must be unique")
        if self.observed_at is not None and self.observation_timestamps:
            raise ValueError("use observed_at or observation_timestamps, not both")
        if self.ownership == "competitor" and self.canonical_property_url is not None:
            raise ValueError(
                "competitor evidence cannot claim first-party property scope"
            )
        if self.ownership != "competitor" and self.canonical_competitor_url is not None:
            raise ValueError(
                "non-competitor evidence cannot claim competitor URL scope"
            )
        return self


class KeywordTopicCandidateV2(StrictModel):
    candidate_id: str = Field(pattern=r"^KEYWORD-[a-f0-9]{16}$")
    term: str = Field(min_length=1, max_length=200)
    normalized_term: str = Field(min_length=1, max_length=200)
    source_module: Literal["M5"]
    source_audit_id: str = Field(pattern=r"^KEYWORD-AUDIT-[a-f0-9]{16}$")
    evidence_ids: list[str] = Field(min_length=1, max_length=100)
    associated_page_urls: list[str] = Field(max_length=10)
    m5_page_mappings: list[M5PageMappingV2] = Field(max_length=10)
    source_intent: IntentNormalization
    status: Literal["supported_candidate", "insufficient_evidence"]
    market_id: str | None = None
    language_code: str | None = None
    limitations: list[str] = Field(min_length=1, max_length=20)

    @field_validator("evidence_ids")
    @classmethod
    def evidence_ids_must_be_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("candidate evidence IDs must be unique")
        return value

    @field_validator("associated_page_urls")
    @classmethod
    def validate_associated_pages(cls, value: list[str]) -> list[str]:
        canonical = [canonical_first_party_url(item) for item in value]
        if len(canonical) != len(set(canonical)):
            raise ValueError("candidate page associations must be unique")
        return canonical

    @field_validator("m5_page_mappings")
    @classmethod
    def validate_unique_mappings(
        cls,
        value: list[M5PageMappingV2],
    ) -> list[M5PageMappingV2]:
        pages = [item.page_url for item in value]
        if len(pages) != len(set(pages)):
            raise ValueError("M5 page mappings must be unique by page")
        return value


class CompatibleAuditSummary(StrictModel):
    module: Literal["M5", "M6", "M7"]
    audit_id: str | None = None
    status: Literal["adapted", "partial", "unavailable", "not_supplied"]
    source_record_count: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    adapted_record_count: int = Field(ge=0, le=MAX_EVIDENCE_RECORDS)
    limitations: list[str] = Field(min_length=1, max_length=20)


class IntentVocabularyV2(StrictModel):
    version: str = INTENT_VOCABULARY_VERSION
    mappings: dict[str, IntentV2] = Field(max_length=20)
    limitations: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_vocabulary(self) -> "IntentVocabularyV2":
        if self.mappings != {label: label for label in INTENT_LABELS}:
            raise ValueError("v2 intent vocabulary must preserve every declared label")
        return self


class KeywordResearchV2Response(StrictModel):
    contract_version: Literal["2.0"] = CONTRACT_VERSION
    intent_vocabulary_version: str = INTENT_VOCABULARY_VERSION
    request_audit_id: str = Field(min_length=1, max_length=100)
    audit_id: str = Field(min_length=1, max_length=100)
    audited_at: datetime
    canonical_property_url: str = Field(min_length=1, max_length=2048)
    authorized_target_pages: list[str] = Field(max_length=10)
    market_scopes: list[MarketScope] = Field(max_length=MAX_MARKET_SCOPES)
    requested_language_scopes: list[str] = Field(max_length=MAX_LANGUAGE_SCOPES)
    aggregate_market_comparison: AggregateMarketComparison | None = None
    existing_audit_summaries: list[CompatibleAuditSummary] = Field(
        min_length=3,
        max_length=3,
    )
    source_evidence_references: list[str] = Field(max_length=MAX_EVIDENCE_RECORDS)
    evidence_records: list[KeywordEvidenceRecord] = Field(
        max_length=MAX_EVIDENCE_RECORDS
    )
    keyword_topic_candidates: list[KeywordTopicCandidateV2] = Field(
        max_length=MAX_KEYWORD_CANDIDATES
    )
    intent_vocabulary: IntentVocabularyV2
    evidence_completeness: Literal[
        "complete_for_declared_inputs", "partial", "insufficient"
    ]
    unavailable_metrics: list[UnavailableMetric] = Field(
        min_length=7,
        max_length=7,
    )
    deterministic_identifiers: list[str] = Field(max_length=MAX_EVIDENCE_RECORDS)
    warnings: list[str] = Field(max_length=100)
    abstentions: list[str] = Field(max_length=100)

    @field_validator("audited_at")
    @classmethod
    def audited_at_must_be_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @field_validator("canonical_property_url")
    @classmethod
    def canonicalize_property(cls, value: str) -> str:
        return canonical_first_party_url(value)

    @field_validator("authorized_target_pages")
    @classmethod
    def validate_target_pages(cls, value: list[str]) -> list[str]:
        return [canonical_first_party_url(item) for item in value]

    @field_validator("requested_language_scopes")
    @classmethod
    def validate_language_scopes(cls, value: list[str]) -> list[str]:
        if any(not _LANGUAGE_TAG.fullmatch(item) for item in value):
            raise ValueError("language scopes must use canonical BCP 47 tags")
        if len(value) != len(set(value)):
            raise ValueError("requested language scopes must be unique")
        return value

    @model_validator(mode="after")
    def validate_response_references(self) -> "KeywordResearchV2Response":
        if self.audit_id != self.request_audit_id:
            raise ValueError("response audit identity must match the request")
        if (
            self.intent_vocabulary_version != self.intent_vocabulary.version
            or self.intent_vocabulary.version != INTENT_VOCABULARY_VERSION
        ):
            raise ValueError("response intent vocabulary version is inconsistent")
        property_host = urlsplit(self.canonical_property_url).hostname
        if any(
            urlsplit(page).hostname != property_host
            for page in self.authorized_target_pages
        ):
            raise ValueError("response target pages must belong to its property")
        market_ids = [item.market_id for item in self.market_scopes]
        if len(market_ids) != len(set(market_ids)):
            raise ValueError("response market IDs must be unique")
        market_id_set = set(market_ids)
        language_set = set(self.requested_language_scopes)
        if len(language_set) != len(self.requested_language_scopes):
            raise ValueError("response language scopes must be unique")
        if any(
            item.language_code is not None and item.language_code not in language_set
            for item in self.market_scopes
        ):
            raise ValueError("response market language is outside requested scope")
        if self.aggregate_market_comparison is not None and not set(
            self.aggregate_market_comparison.market_ids
        ).issubset(market_id_set):
            raise ValueError("response aggregate references an unrequested market")
        summaries = {
            item.module: item.audit_id for item in self.existing_audit_summaries
        }
        if set(summaries) != {"M5", "M6", "M7"}:
            raise ValueError(
                "response must contain exactly one summary per audit module"
            )
        for record in self.evidence_records:
            if (
                record.source_intent is not None
                and record.source_intent.vocabulary_version
                != self.intent_vocabulary_version
            ):
                raise ValueError("record intent uses an incompatible vocabulary")
            if (
                record.canonical_property_url is not None
                and record.canonical_property_url != self.canonical_property_url
            ):
                raise ValueError("evidence record property conflicts with the response")
            if (
                record.canonical_page_url is not None
                and record.canonical_page_url not in self.authorized_target_pages
            ):
                raise ValueError(
                    "evidence record page is outside response authorization"
                )
            if record.market_id is not None and record.market_id not in market_id_set:
                raise ValueError("evidence record market is outside response scope")
            if (
                record.language_code is not None
                and record.language_code not in language_set
            ):
                raise ValueError("evidence record language is outside response scope")
            if (
                record.parent_audit_id is not None
                and record.parent_audit_id not in summaries.values()
            ):
                raise ValueError("evidence record references an unrelated audit")
            if record.source_type == "m7_competitor_page" and (
                record.ownership != "competitor" or record.parent_audit_id is not None
            ):
                raise ValueError(
                    "M7 records must remain competitor-owned and unparented"
                )
            if record.source_type.startswith("m5_") and (
                record.ownership != "first_party"
                or record.parent_audit_id != summaries["M5"]
            ):
                raise ValueError("M5 records must retain first-party audit ownership")
            if record.source_type.startswith("m6_") and (
                record.ownership != "first_party"
                or record.parent_audit_id != summaries["M6"]
            ):
                raise ValueError("M6 records must retain first-party audit ownership")
            is_provider_record = record.source_type.startswith("provider_")
            if is_provider_record and (
                record.ownership != "provider" or record.provider_name is None
            ):
                raise ValueError(
                    "provider records require provider ownership and identity"
                )
            if not is_provider_record and record.ownership == "provider":
                raise ValueError("provider ownership requires a provider source type")
        if any(
            candidate.source_audit_id != summaries.get("M5")
            or (
                candidate.market_id is not None
                and candidate.market_id not in market_id_set
            )
            or (
                candidate.language_code is not None
                and candidate.language_code not in language_set
            )
            or not set(candidate.associated_page_urls).issubset(
                self.authorized_target_pages
            )
            or any(
                mapping.page_url not in self.authorized_target_pages
                for mapping in candidate.m5_page_mappings
            )
            for candidate in self.keyword_topic_candidates
        ):
            raise ValueError(
                "keyword candidate has unregistered audit, market, or page scope"
            )
        ids = [record.evidence_id for record in self.evidence_records]
        if len(ids) != len(set(ids)):
            raise ValueError("evidence record IDs must be unique")
        candidate_ids = [item.candidate_id for item in self.keyword_topic_candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("keyword candidate IDs must be unique")
        registry = set(ids)
        if any(
            evidence_id not in registry
            for item in self.keyword_topic_candidates
            for evidence_id in item.evidence_ids
        ):
            raise ValueError("keyword candidates must cite registered evidence records")
        if self.source_evidence_references != sorted(registry):
            raise ValueError(
                "source evidence references must match sorted evidence IDs"
            )
        if set(self.unavailable_metrics) != UNAVAILABLE_METRICS or len(
            self.unavailable_metrics
        ) != len(UNAVAILABLE_METRICS):
            raise ValueError("all unsupported SEO metrics must remain unavailable")
        expected_deterministic_ids = sorted(registry | set(candidate_ids))
        if self.deterministic_identifiers != expected_deterministic_ids:
            raise ValueError("deterministic identifiers do not match response records")
        return self
