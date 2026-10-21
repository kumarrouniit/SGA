import ipaddress
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from sga.link_audit.schemas import AnchorClassification, PageTopicMapping
from sga.schemas import StrictModel

VerificationStatus = Literal[
    "provider_reported",
    "independently_verified",
    "unverified",
    "unavailable",
]
AcquisitionMethod = Literal[
    "editorial",
    "guest_post",
    "resource_page",
    "business_citation",
    "partnership",
    "digital_pr",
    "original_research",
    "case_study",
    "directory",
    "brand_mention",
    "podcast_or_expert",
    "unknown",
]
OpportunityCategory = Literal[
    "guest_post",
    "editorial_content_reference",
    "broken_link_replacement",
    "relevant_resource_page",
    "digital_pr",
    "original_technical_research",
    "first_party_case_study",
    "verified_partnership",
    "legitimate_business_directory",
    "unlinked_brand_mention",
    "podcast_or_expert_contribution",
]
SnapshotRecordState = Literal[
    "newly_observed",
    "not_observed_in_latest_snapshot",
    "confirmed_lost",
    "changed",
    "unchanged",
]

MAX_RECORDS = 5_000
MAX_TOTAL_RECORDS = 10_000
MAX_TEXT = 2_000


def _require_timezone(value: datetime | None) -> datetime | None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError("timestamps must include a timezone")
    return value


def _validate_public_hostname(hostname: str, label: str) -> None:
    normalized = hostname.casefold().rstrip(".")
    if (
        not normalized
        or normalized in {"localhost", "localhost.localdomain"}
        or normalized.endswith((".localhost", ".local", ".internal"))
    ):
        raise ValueError(f"{label} must use a public hostname")
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return
    if not address.is_global:
        raise ValueError(f"{label} must not use a non-public IP address")


class IndependentVerificationEvidence(StrictModel):
    verifier: str = Field(min_length=1, max_length=100)
    method: Literal[
        "manual_source_inspection",
        "publisher_confirmation",
        "provider_direct_api",
        "other_documented_method",
    ]
    checked_at: datetime
    evidence_summary: str = Field(min_length=1, max_length=500)
    evidence_reference: str | None = Field(default=None, max_length=500)

    @field_validator("checked_at")
    @classmethod
    def checked_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_timezone(value) or value


class BacklinkEvidence(StrictModel):
    source_page_url: AnyHttpUrl
    source_referring_domain: str | None = Field(default=None, max_length=253)
    destination_url: AnyHttpUrl
    anchor_text: str | None = Field(default=None, max_length=MAX_TEXT)
    image_alt_text: str | None = Field(default=None, max_length=MAX_TEXT)
    image_link: bool = False
    rel_attributes: list[Annotated[str, Field(min_length=1, max_length=30)]] = Field(
        default_factory=list,
        max_length=10,
    )
    observation_timestamp: datetime
    provider_name: str = Field(min_length=1, max_length=100)
    data_origin: Literal["provider_export", "manual_submission"]
    import_timestamp: datetime
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    placement_context: str | None = Field(default=None, max_length=MAX_TEXT)
    publisher_evidence: str | None = Field(default=None, max_length=MAX_TEXT)
    acquisition_method: AcquisitionMethod | None = None
    acquisition_method_evidence: str | None = Field(default=None, max_length=MAX_TEXT)
    verification_status: VerificationStatus = "provider_reported"
    verification_evidence: IndependentVerificationEvidence | None = None
    placement_key: str | None = Field(default=None, max_length=200)
    topical_relevance_evidence: str | None = Field(default=None, max_length=MAX_TEXT)

    @field_validator("source_page_url", "destination_url")
    @classmethod
    def reject_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("URLs must not contain credentials")
        return value

    @field_validator("source_page_url")
    @classmethod
    def require_external_public_host(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        _validate_public_hostname(value.host or "", "source URL")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "BacklinkEvidence":
        for timestamp in (
            self.observation_timestamp,
            self.import_timestamp,
            self.first_seen,
            self.last_seen,
        ):
            _require_timezone(timestamp)
        if self.first_seen and self.last_seen and self.first_seen > self.last_seen:
            raise ValueError("first_seen must not be later than last_seen")
        if self.observation_timestamp > self.import_timestamp:
            raise ValueError("observation_timestamp must not follow import_timestamp")
        if self.image_alt_text and not self.image_link:
            raise ValueError("image_alt_text evidence requires image_link to be true")
        if self.verification_status == "independently_verified":
            if self.verification_evidence is None:
                raise ValueError(
                    "independent verification requires separate verification evidence"
                )
        elif self.verification_evidence is not None:
            raise ValueError(
                "verification evidence requires independently_verified status"
            )
        if (
            self.acquisition_method or "unknown"
        ) != "unknown" and not self.acquisition_method_evidence:
            raise ValueError(
                "a classified acquisition method requires supporting source evidence"
            )
        return self


class ConfirmedRemovalEvidence(StrictModel):
    source_page_url: AnyHttpUrl
    destination_url: AnyHttpUrl
    provider_name: str = Field(min_length=1, max_length=100)
    checked_at: datetime
    verifier: str = Field(min_length=1, max_length=100)
    method: Literal["manual_source_inspection", "publisher_confirmation"]
    evidence_summary: str = Field(min_length=1, max_length=500)

    @field_validator("source_page_url", "destination_url")
    @classmethod
    def removal_urls_must_not_contain_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("removal evidence URLs must not contain credentials")
        return value

    @field_validator("checked_at")
    @classmethod
    def removal_timestamp_must_be_aware(cls, value: datetime) -> datetime:
        return _require_timezone(value) or value


class BacklinkSnapshot(StrictModel):
    snapshot_id: str = Field(min_length=1, max_length=100)
    provider_name: str = Field(min_length=1, max_length=100)
    scope: str = Field(min_length=1, max_length=300)
    captured_at: datetime
    export_complete: bool
    observations: list[BacklinkEvidence] = Field(max_length=MAX_RECORDS)
    confirmed_removals: list[ConfirmedRemovalEvidence] = Field(
        default_factory=list,
        max_length=MAX_RECORDS,
    )

    @field_validator("captured_at")
    @classmethod
    def captured_at_must_be_aware(cls, value: datetime) -> datetime:
        return _require_timezone(value) or value

    @model_validator(mode="after")
    def validate_snapshot_contents(self) -> "BacklinkSnapshot":
        if any(item.provider_name != self.provider_name for item in self.observations):
            raise ValueError("snapshot records must match the snapshot provider")
        if any(
            item.observation_timestamp > self.captured_at for item in self.observations
        ):
            raise ValueError("snapshot records must not postdate snapshot capture")
        if any(
            item.provider_name != self.provider_name
            or item.checked_at > self.captured_at
            for item in self.confirmed_removals
        ):
            raise ValueError("removal evidence must match and predate snapshot capture")
        return self


class CompetitorBacklinkEvidence(BacklinkEvidence):
    competitor_name: str = Field(min_length=1, max_length=100)

    @field_validator("destination_url")
    @classmethod
    def require_public_competitor_destination(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("competitor destination URLs must not contain credentials")
        _validate_public_hostname(value.host or "", "competitor destination")
        return value


class CampaignBrief(StrictModel):
    campaign_id: str = Field(pattern=r"^CAMPAIGN-[a-f0-9]{16}$")
    category: OpportunityCategory
    title: str = Field(min_length=1, max_length=160)
    evidence_status: Literal["evidence_backed", "generic_strategy_template"]
    source_evidence_ids: list[str] = Field(max_length=MAX_RECORDS)
    publisher_leads: list[str] = Field(max_length=MAX_RECORDS)
    audience_and_topical_relevance: str = Field(min_length=1, max_length=500)
    proposed_useful_content: str = Field(min_length=1, max_length=500)
    potential_destination_url: str | None = Field(default=None, max_length=2048)
    editorial_and_spam_risks: list[str] = Field(min_length=1, max_length=10)
    research_limitations: list[str] = Field(min_length=1, max_length=10)
    human_review_required: bool = True
    outreach_status: Literal["draft_only"] = "draft_only"


class SnapshotChange(StrictModel):
    change_id: str = Field(pattern=r"^CHANGE-[a-f0-9]{16}$")
    state: SnapshotRecordState
    previous_observation_ids: list[str] = Field(max_length=MAX_RECORDS)
    current_observation_ids: list[str] = Field(max_length=MAX_RECORDS)
    source_page_url: str = Field(min_length=1, max_length=2048)
    previous_destination_url: str | None = Field(default=None, max_length=2048)
    current_destination_url: str | None = Field(default=None, max_length=2048)
    changed_fields: list[str] = Field(max_length=10)
    reason: str = Field(min_length=1, max_length=500)


class BacklinkAuditRequest(StrictModel):
    audited_at: datetime
    observations: list[BacklinkEvidence] | None = Field(
        default=None,
        max_length=MAX_RECORDS,
    )
    current_snapshot: BacklinkSnapshot | None = None
    previous_snapshot: BacklinkSnapshot | None = None
    competitor_observations: list[CompetitorBacklinkEvidence] = Field(
        default_factory=list,
        max_length=MAX_RECORDS,
    )
    target_topic_mappings: list[PageTopicMapping] = Field(
        default_factory=list, max_length=10
    )
    brand_names: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
    )

    @model_validator(mode="after")
    def validate_sources(self) -> "BacklinkAuditRequest":
        _require_timezone(self.audited_at)
        if (self.observations is None) == (self.current_snapshot is None):
            raise ValueError("provide exactly one current evidence source")
        if self.previous_snapshot is not None and self.current_snapshot is None:
            raise ValueError("snapshot comparison requires a current snapshot")
        if self.current_snapshot is not None and self.previous_snapshot is not None:
            previous = self.previous_snapshot
            current = self.current_snapshot
            if (
                previous.provider_name != current.provider_name
                or previous.scope != current.scope
            ):
                raise ValueError(
                    "backlink snapshots must have matching provider and scope"
                )
            if previous.captured_at >= current.captured_at:
                raise ValueError(
                    "current snapshot must be later than previous snapshot"
                )
        observations = self.observations or (
            self.current_snapshot.observations if self.current_snapshot else []
        )
        all_evidence = list(observations) + list(self.competitor_observations)
        if self.previous_snapshot is not None:
            all_evidence.extend(self.previous_snapshot.observations)
        if any(
            item.verification_evidence is not None
            and item.verification_evidence.checked_at > self.audited_at
            for item in all_evidence
        ):
            raise ValueError("verification evidence must not follow audited_at")
        if any(item.import_timestamp > self.audited_at for item in all_evidence):
            raise ValueError("import_timestamp must not follow audited_at")
        if (
            self.current_snapshot
            and self.current_snapshot.captured_at > self.audited_at
        ):
            raise ValueError("current snapshot timestamp must not follow audited_at")
        if (
            self.previous_snapshot
            and self.previous_snapshot.captured_at > self.audited_at
        ):
            raise ValueError("previous snapshot timestamp must not follow audited_at")
        total_records = (
            len(observations)
            + len(self.competitor_observations)
            + (
                len(self.previous_snapshot.observations)
                if self.previous_snapshot is not None
                else 0
            )
        )
        if total_records > MAX_TOTAL_RECORDS:
            raise ValueError(
                f"combined backlink evidence exceeds {MAX_TOTAL_RECORDS} records"
            )
        allowed_hosts = {"guavatrees.com", "www.guavatrees.com"}
        for mapping in self.target_topic_mappings:
            if mapping.url.username is not None or mapping.url.password is not None:
                raise ValueError("topic mapping URLs must not contain credentials")
            if mapping.url.scheme != "https" or mapping.url.host not in allowed_hosts:
                raise ValueError(
                    "topic mappings must use an approved HTTPS Guava Trees URL"
                )
        return self


class BacklinkFinding(StrictModel):
    finding_id: str = Field(pattern=r"^BACKLINK-[a-f0-9]{16}$")
    rule_id: str = Field(pattern=r"^BACKLINK_[A-Z0-9_]{2,76}$")
    title: str = Field(min_length=1, max_length=160)
    observation_ids: list[str] = Field(max_length=MAX_RECORDS)
    source_urls: list[str] = Field(max_length=MAX_RECORDS)
    affected_urls: list[str] = Field(max_length=MAX_RECORDS)
    evidence_sufficiency: Literal["high", "medium", "low", "insufficient"]
    priority: Literal["critical", "high", "medium", "low", "info"]
    priority_justification: str = Field(min_length=1, max_length=500)
    observation: str = Field(min_length=1, max_length=1000)
    next_action: str = Field(min_length=1, max_length=1000)
    limitations: list[str] = Field(max_length=10)
    acceptance_test: str = Field(min_length=1, max_length=1000)


class ReferringDomainSummary(StrictModel):
    referring_domain: str = Field(min_length=1, max_length=253)
    backlink_records: int = Field(ge=0, le=MAX_RECORDS)
    source_urls: list[str] = Field(max_length=MAX_RECORDS)
    record_share: float = Field(ge=0, le=1)


class BacklinkDestinationSummary(StrictModel):
    destination_url: str = Field(min_length=1, max_length=2048)
    backlink_records: int = Field(ge=0, le=MAX_RECORDS)
    unique_referring_domains: int = Field(ge=0, le=MAX_RECORDS)


class BacklinkAuditSummary(StrictModel):
    total_observed_records: int = Field(ge=0, le=MAX_RECORDS)
    duplicate_records: int = Field(ge=0, le=MAX_RECORDS)
    unique_referring_source_urls: int = Field(ge=0, le=MAX_RECORDS)
    unique_referring_domains: int = Field(ge=0, le=MAX_RECORDS)
    newest_observation_at: datetime | None = None
    oldest_observation_at: datetime | None = None
    newest_observation_age_days: int | None = Field(default=None, ge=0)
    referring_domains: list[ReferringDomainSummary] = Field(max_length=MAX_RECORDS)
    destinations: list[BacklinkDestinationSummary] = Field(max_length=MAX_RECORDS)
    attribute_counts: dict[str, int]
    anchor_category_counts: dict[str, int]
    verification_counts: dict[str, int]
    acquisition_method_counts: dict[str, int]
    largest_domain_record_share: float = Field(ge=0, le=1)
    domain_concentration_note: str = Field(min_length=1, max_length=300)


class CompetitorGap(StrictModel):
    referring_domain: str = Field(min_length=1, max_length=253)
    competitor_names: list[str] = Field(min_length=1, max_length=MAX_RECORDS)
    competitor_source_urls: list[str] = Field(min_length=1, max_length=MAX_RECORDS)
    competitor_destination_urls: list[str] = Field(min_length=1, max_length=MAX_RECORDS)
    relevance_evidence: list[str] = Field(max_length=MAX_RECORDS)
    relevance_status: Literal["evidence_supplied", "not_assessed"]
    limitation: str = Field(min_length=1, max_length=500)


class BacklinkObservation(BacklinkEvidence):
    observation_id: str = Field(pattern=r"^BACKLINK-[a-f0-9]{16}$")
    duplicate_count: int = Field(ge=1, le=MAX_RECORDS)
    is_duplicate: bool
    normalized_source_url: str = Field(min_length=1, max_length=2048)
    referring_domain: str = Field(min_length=1, max_length=253)
    competitor_name: str | None = Field(default=None, max_length=100)
    registrable_domain: str = Field(min_length=1, max_length=253)
    normalized_destination_url: str = Field(min_length=1, max_length=2048)
    anchor_classification: AnchorClassification
    attribute_classification: Literal[
        "ordinary_followable",
        "nofollow",
        "sponsored",
        "ugc",
        "combined_attributes",
        "unknown",
    ]
    backlink_type: Literal[
        "ordinary_followable",
        "nofollow",
        "sponsored",
        "ugc",
        "combined_attributes",
        "image",
        "editorial",
        "guest_post",
        "resource_page",
        "business_citation",
        "partnership",
        "digital_pr",
        "original_research",
        "case_study",
        "directory",
        "brand_mention",
        "podcast_or_expert",
        "unknown",
    ]


class BacklinkAuditResponse(StrictModel):
    audit_id: str = Field(pattern=r"^BACKLINK-AUDIT-[a-f0-9]{16}$")
    audited_at: datetime
    approved_destination_hosts: list[str] = Field(min_length=1, max_length=10)
    summary: BacklinkAuditSummary
    observations: list[BacklinkObservation] = Field(max_length=MAX_RECORDS)
    snapshot_changes: list[SnapshotChange] = Field(max_length=MAX_RECORDS)
    competitor_gaps: list[CompetitorGap] = Field(max_length=MAX_RECORDS)
    findings: list[BacklinkFinding] = Field(max_length=MAX_RECORDS)
    campaign_briefs: list[CampaignBrief] = Field(min_length=1, max_length=11)
    limitations: list[str] = Field(min_length=1, max_length=20)
