import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from publicsuffix2 import get_sld

from sga.backlink_audit.schemas import (
    AcquisitionMethod,
    BacklinkAuditRequest,
    BacklinkAuditResponse,
    BacklinkAuditSummary,
    BacklinkDestinationSummary,
    BacklinkEvidence,
    BacklinkFinding,
    BacklinkObservation,
    CampaignBrief,
    CompetitorBacklinkEvidence,
    CompetitorGap,
    OpportunityCategory,
    ReferringDomainSummary,
    SnapshotChange,
)
from sga.crawler.urls import ALLOWED_HOSTS, active_hosts
from sga.link_audit.engine import (
    _classify_anchor,
    _destination_facts,
    _normalize_rel,
    _normalize_url,
    _phrase,
)
from sga.link_audit.schemas import PageTopicMapping

ANCHOR_CLASSES = (
    "branded",
    "exact_match",
    "partial_match",
    "generic",
    "naked_url",
    "image_alt_text",
    "empty",
    "other_descriptive",
)
CAMPAIGN_TEMPLATES: tuple[tuple[OpportunityCategory, str, AcquisitionMethod], ...] = (
    ("guest_post", "Guest-post contribution", "guest_post"),
    ("editorial_content_reference", "Editorial content reference", "editorial"),
    ("broken_link_replacement", "Broken-link replacement research", "unknown"),
    ("relevant_resource_page", "Relevant resource-page research", "resource_page"),
    ("digital_pr", "Digital PR research", "digital_pr"),
    ("original_technical_research", "Original technical research", "original_research"),
    ("first_party_case_study", "First-party case study", "case_study"),
    ("verified_partnership", "Verified partnership research", "partnership"),
    (
        "legitimate_business_directory",
        "Legitimate business-directory research",
        "directory",
    ),
    ("unlinked_brand_mention", "Unlinked brand-mention research", "brand_mention"),
    (
        "podcast_or_expert_contribution",
        "Podcast or expert contribution",
        "podcast_or_expert",
    ),
)
CAMPAIGN_CONTENT = {
    "guest_post": "Prepare a genuinely useful, publication-specific draft only after an editor and current publisher guidelines are independently reviewed.",
    "editorial_content_reference": "Develop a factual, useful resource that an editor may independently choose to cite; do not request or assume placement.",
    "broken_link_replacement": "Manually verify a relevant, genuinely broken resource and offer a directly comparable replacement only when the publisher welcomes corrections.",
    "relevant_resource_page": "Research maintained resource pages and propose an accurate resource only when it serves that page's audience.",
    "digital_pr": "Develop a substantiated story or resource for relevant journalists; do not promise coverage or fabricate newsworthiness.",
    "original_technical_research": "Design reproducible, first-party research with methodology, limitations, and accessible source data.",
    "first_party_case_study": "Prepare a consented, accurately sourced case study with documented methodology and permission for every attribution.",
    "verified_partnership": "Document an existing relationship and obtain partner approval before describing or linking to it.",
    "legitimate_business_directory": "Evaluate only accurate, relevant directories; avoid paid, automated, or bulk submissions.",
    "unlinked_brand_mention": "Manually confirm a genuine brand mention and request a citation only where appropriate; do not imply an obligation.",
    "podcast_or_expert_contribution": "Prepare expertise and evidence for a relevant editorial invitation without sending unsolicited mass outreach.",
}
CAMPAIGN_RISKS = {
    "guest_post": "Avoid scaled guest-post schemes, paid placements, keyword-rich required anchors, and content that exists primarily for links.",
    "editorial_content_reference": "Editorial inclusion and links are controlled by the publisher; avoid compensation or anchor requirements.",
    "broken_link_replacement": "Do not label a URL broken without direct verification; no external URLs are fetched by this audit.",
    "relevant_resource_page": "Do not imply a publisher endorses or accepts the resource without current first-party confirmation.",
    "digital_pr": "Do not invent news, journalist interest, or guaranteed coverage.",
    "original_technical_research": "Avoid overstating results; publish methods, caveats, and source evidence.",
    "first_party_case_study": "Obtain written consent and check claims, privacy, and attribution.",
    "verified_partnership": "Do not describe a relationship as verified without first-party evidence and partner approval.",
    "legitimate_business_directory": "Avoid irrelevant, deceptive, automated, or paid link submissions.",
    "unlinked_brand_mention": "A mention does not create a publisher obligation; request citations sparingly and respectfully.",
    "podcast_or_expert_contribution": "No publisher or host willingness is implied; all outreach remains a human-reviewed draft.",
}


class BacklinkIntelligenceEngine:
    """Deterministic analysis of submitted backlink evidence only."""

    def __init__(
        self,
        approved_destination_hosts: frozenset[str] = ALLOWED_HOSTS,
    ) -> None:
        self.approved_destination_hosts = frozenset(
            host.casefold() for host in approved_destination_hosts
        )
        if (
            not self.approved_destination_hosts
            or not self.approved_destination_hosts.issubset(active_hosts())
        ):
            raise ValueError(
                "approved backlink destination hosts must use the M2 allowlist"
            )

    def analyze(self, request: BacklinkAuditRequest) -> BacklinkAuditResponse:
        records = list(request.observations or [])
        if request.current_snapshot is not None:
            records = list(request.current_snapshot.observations)
        if request.previous_snapshot is not None:
            self._validate_records(request.previous_snapshot.observations, [])
            self._validate_removals(request.previous_snapshot)
        if request.current_snapshot is not None:
            self._validate_removals(request.current_snapshot)
        for mapping in request.target_topic_mappings:
            host = (mapping.url.host or "").casefold()
            if (
                mapping.url.scheme != "https"
                or host not in self.approved_destination_hosts
            ):
                raise ValueError(
                    "topic mapping URL is not an approved HTTPS Guava Trees host"
                )
            if mapping.url.port not in (None, 443):
                raise ValueError("topic mapping URL must use the default HTTPS port")
        self._validate_records(records, request.competitor_observations)
        topic_lookup = _topics(request.target_topic_mappings)
        audited_observations = [
            self._analyze_record(item, topic_lookup, request.brand_names)
            for item in records
        ]
        signature_counts = Counter(
            _record_signature(item) for item in audited_observations
        )
        audited_observations = [
            item.model_copy(
                update={
                    "duplicate_count": signature_counts[_record_signature(item)],
                    "is_duplicate": signature_counts[_record_signature(item)] > 1,
                }
            )
            for item in audited_observations
        ]
        audited_observations.sort(
            key=lambda item: (
                item.referring_domain,
                item.normalized_source_url,
                item.normalized_destination_url,
                item.observation_id,
            )
        )
        competitor_records = [
            self._analyze_competitor(item, topic_lookup, request.brand_names)
            for item in request.competitor_observations
        ]
        competitor_records.sort(
            key=lambda item: (
                item.registrable_domain,
                item.normalized_source_url,
                item.normalized_destination_url,
                item.observation_id,
            )
        )
        summary = _summary(audited_observations, request.audited_at)
        changes = _compare_snapshots(
            request.previous_snapshot,
            request.current_snapshot,
        )
        gaps = _competitor_gaps(audited_observations, competitor_records)
        findings = _findings(audited_observations)
        campaigns = _campaigns(audited_observations, request.target_topic_mappings)
        material = {
            "records": [item.model_dump(mode="json") for item in audited_observations],
            "competitors": [
                item.model_dump(mode="json") for item in competitor_records
            ],
            "changes": [item.model_dump(mode="json") for item in changes],
        }
        audit_id = _stable_id("BACKLINK-AUDIT", _json(material))
        limitations = [
            "Provider exports and manually submitted claims are not independently verified by this offline audit.",
            "No external source, publisher, competitor, or destination URL is fetched.",
            "Referring-domain grouping uses the bundled public suffix list; unfamiliar suffixes are conservatively grouped by hostname.",
            "Domain counts and concentration are descriptive only and are not an authority score or ranking prediction.",
            "Campaign briefs are drafts for human research and approval; no outreach or placement is performed.",
        ]
        if (
            request.previous_snapshot is not None
            and request.current_snapshot is not None
            and (
                not request.previous_snapshot.export_complete
                or not request.current_snapshot.export_complete
            )
        ):
            limitations.append(
                "Incomplete snapshot exports can show records as not observed, not as confirmed lost."
            )
        return BacklinkAuditResponse(
            audit_id=audit_id,
            audited_at=request.audited_at,
            approved_destination_hosts=sorted(self.approved_destination_hosts),
            summary=summary,
            observations=audited_observations,
            snapshot_changes=changes,
            competitor_gaps=gaps,
            findings=findings,
            campaign_briefs=campaigns,
            limitations=limitations,
        )

    def _validate_records(
        self,
        records: list[BacklinkEvidence],
        competitors: list[CompetitorBacklinkEvidence],
    ) -> None:
        for record in records:
            destination = _normalize_url(str(record.destination_url))
            parts = urlsplit(destination or "")
            if (
                parts.scheme != "https"
                or parts.hostname not in self.approved_destination_hosts
                or parts.port not in (None, 443)
            ):
                raise ValueError(
                    "destination URL is not an approved HTTPS Guava Trees host"
                )
            source_host = (record.source_page_url.host or "").casefold()
            if _is_approved_site_host(source_host, self.approved_destination_hosts):
                raise ValueError(
                    "backlink source URL must be external to approved destinations"
                )
            if record.source_referring_domain:
                reported_domain = record.source_referring_domain.casefold().rstrip(".")
                if reported_domain not in {
                    source_host,
                    _registrable_domain(source_host),
                }:
                    raise ValueError(
                        "source_referring_domain does not match the source host's public-suffix grouping"
                    )
        for record in competitors:
            competitor_host = (record.destination_url.host or "").casefold()
            if _is_approved_site_host(competitor_host, self.approved_destination_hosts):
                raise ValueError(
                    "competitor evidence must identify a non-Guava Trees destination"
                )
            if not competitor_host:
                raise ValueError(
                    "competitor evidence requires a public destination hostname"
                )
            if _is_approved_site_host(
                (record.source_page_url.host or "").casefold(),
                self.approved_destination_hosts,
            ):
                raise ValueError("competitor backlink source must be external")
            if record.source_referring_domain:
                source_host = (record.source_page_url.host or "").casefold()
                reported = record.source_referring_domain.casefold().rstrip(".")
                if reported not in {source_host, _registrable_domain(source_host)}:
                    raise ValueError(
                        "competitor source_referring_domain does not match the source host"
                    )
            parsed_competitor_destination = urlsplit(
                _normalize_url(str(record.destination_url)) or ""
            )
            if (
                parsed_competitor_destination.scheme != "https"
                or parsed_competitor_destination.port not in (None, 443)
            ):
                raise ValueError(
                    "competitor destination evidence must be an HTTPS public URL"
                )

    def _validate_removals(self, snapshot) -> None:
        for removal in snapshot.confirmed_removals:
            destination = _normalize_url(str(removal.destination_url))
            parsed = urlsplit(destination or "")
            if (
                parsed.scheme != "https"
                or parsed.hostname not in self.approved_destination_hosts
                or parsed.port not in (None, 443)
            ):
                raise ValueError(
                    "confirmed-removal destination must use an approved HTTPS Guava Trees host"
                )
            source_host = (removal.source_page_url.host or "").casefold()
            if _is_approved_site_host(source_host, self.approved_destination_hosts):
                raise ValueError("confirmed-removal source URL must be external")

    def _analyze_record(
        self,
        record: BacklinkEvidence,
        topics: dict[str, set[str]],
        brand_names: list[str],
    ) -> BacklinkObservation:
        return _audited_record(record, topics, brand_names)

    def _analyze_competitor(
        self,
        record: CompetitorBacklinkEvidence,
        topics: dict[str, set[str]],
        brand_names: list[str],
    ) -> BacklinkObservation:
        return _audited_record(
            record,
            topics,
            brand_names,
            competitor_name=record.competitor_name,
        )


def _audited_record(
    record: BacklinkEvidence,
    topics: dict[str, set[str]],
    brand_names: list[str],
    *,
    competitor_name: str | None = None,
) -> BacklinkObservation:
    source = _normalize_url(str(record.source_page_url))
    destination = _normalize_url(str(record.destination_url))
    if source is None or destination is None:
        raise ValueError("source and destination URLs must be valid HTTP(S) URLs")
    host = urlsplit(source).hostname
    if host is None:
        raise ValueError("source URL must contain a public hostname")
    registrable = _registrable_domain(host)
    normalized_rel = _normalize_rel(record.rel_attributes)
    label = record.anchor_text or record.image_alt_text or ""
    destination_facts = {destination: _destination_facts(destination, {}, topics)}
    anchor = _classify_anchor(
        label,
        record.anchor_text or "",
        record.image_alt_text,
        None,
        None,
        destination,
        topics,
        brand_names,
        destination_facts,
    )
    attribute_classification = _attribute_class(normalized_rel)
    acquisition = record.acquisition_method or "unknown"
    if record.image_link:
        backlink_type = "image"
    elif acquisition != "unknown" and record.acquisition_method_evidence:
        backlink_type = acquisition
    else:
        backlink_type = "unknown"
    stable_payload = {
        "source": source,
        "destination": destination,
        "anchor": record.anchor_text,
        "image_alt": record.image_alt_text,
        "rel": normalized_rel,
        "provider": record.provider_name,
        "origin": record.data_origin,
        "observed_at": record.observation_timestamp.isoformat(),
        "placement_key": record.placement_key,
        "image_link": record.image_link,
    }
    record_fields = record.model_dump(include=set(BacklinkEvidence.model_fields))
    record_fields["rel_attributes"] = normalized_rel
    return BacklinkObservation(
        **record_fields,
        observation_id=_stable_id("BACKLINK", _json(stable_payload)),
        duplicate_count=1,
        is_duplicate=False,
        normalized_source_url=source,
        referring_domain=host,
        competitor_name=competitor_name,
        registrable_domain=registrable,
        normalized_destination_url=destination,
        anchor_classification=anchor,
        backlink_type=backlink_type,
        attribute_classification=attribute_classification,
    )


def _attribute_class(
    rel: list[str],
) -> Literal[
    "ordinary_followable",
    "nofollow",
    "sponsored",
    "ugc",
    "combined_attributes",
    "unknown",
]:
    qualifying = [item for item in rel if item in {"nofollow", "sponsored", "ugc"}]
    if len(qualifying) > 1:
        return "combined_attributes"
    if not qualifying:
        return "ordinary_followable"
    if qualifying[0] == "nofollow":
        return "nofollow"
    if qualifying[0] == "sponsored":
        return "sponsored"
    if qualifying[0] == "ugc":
        return "ugc"
    return "ordinary_followable"


def _summary(
    observations: list[BacklinkObservation],
    audited_at: datetime,
) -> BacklinkAuditSummary:
    signatures = Counter(_record_signature(item) for item in observations)
    domains: dict[str, list[BacklinkObservation]] = defaultdict(list)
    destinations: dict[str, list[BacklinkObservation]] = defaultdict(list)
    source_urls: set[str] = set()
    attributes: Counter[str] = Counter(
        {
            "ordinary_followable": 0,
            "nofollow": 0,
            "sponsored": 0,
            "ugc": 0,
            "combined_attributes": 0,
            "unknown": 0,
        }
    )
    anchors: Counter[str] = Counter(dict.fromkeys(ANCHOR_CLASSES, 0))
    verification: Counter[str] = Counter(
        {
            "provider_reported": 0,
            "independently_verified": 0,
            "unverified": 0,
            "unavailable": 0,
        }
    )
    acquisition: Counter[str] = Counter()
    for item in observations:
        domains[item.registrable_domain].append(item)
        destinations[item.normalized_destination_url].append(item)
        source_urls.add(item.normalized_source_url)
        attributes[item.attribute_classification] += 1
        anchors[item.anchor_classification.classification] += 1
        verification[item.verification_status] += 1
        acquisition[item.acquisition_method or "unknown"] += 1
    total = len(observations)
    domain_rows = [
        ReferringDomainSummary(
            referring_domain=domain,
            backlink_records=len(items),
            source_urls=sorted({item.normalized_source_url for item in items}),
            record_share=len(items) / total if total else 0,
        )
        for domain, items in sorted(domains.items())
    ]
    destination_rows = [
        BacklinkDestinationSummary(
            destination_url=destination,
            backlink_records=len(items),
            unique_referring_domains=len({item.registrable_domain for item in items}),
        )
        for destination, items in sorted(destinations.items())
    ]
    timestamps = [item.observation_timestamp for item in observations]
    newest = max(timestamps) if timestamps else None
    oldest = min(timestamps) if timestamps else None
    newest_age = (audited_at - newest).days if newest else None
    if newest_age is not None and newest_age < 0:
        raise ValueError("backlink observation timestamps must not follow audited_at")
    largest_share = max((item.record_share for item in domain_rows), default=0.0)
    return BacklinkAuditSummary(
        total_observed_records=total,
        duplicate_records=sum(count - 1 for count in signatures.values() if count > 1),
        unique_referring_source_urls=len(source_urls),
        unique_referring_domains=len(domains),
        newest_observation_at=newest,
        oldest_observation_at=oldest,
        newest_observation_age_days=newest_age,
        referring_domains=domain_rows,
        destinations=destination_rows,
        attribute_counts=dict(sorted(attributes.items())),
        anchor_category_counts=dict(sorted(anchors.items())),
        verification_counts=dict(sorted(verification.items())),
        acquisition_method_counts=dict(sorted(acquisition.items())),
        largest_domain_record_share=largest_share,
        domain_concentration_note=(
            "Largest registrable-domain share is descriptive concentration only; it is not an authority metric."
        ),
    )


def _compare_snapshots(previous, current):
    if previous is None or current is None:
        return []
    prior = list(previous.observations)
    latest = list(current.observations)
    prior_groups = _group_comparison(prior)
    latest_groups = _group_comparison(latest)
    output: list[SnapshotChange] = []
    for key in sorted(set(prior_groups) | set(latest_groups)):
        old_items = prior_groups.get(key, [])
        new_items = latest_groups.get(key, [])
        old_ids = [_snapshot_id(item) for item in old_items]
        new_ids = [_snapshot_id(item) for item in new_items]
        if len(old_items) > 1 or len(new_items) > 1:
            old_by_signature = {_evidence_signature(item): item for item in old_items}
            new_by_signature = {_evidence_signature(item): item for item in new_items}
            for signature in sorted(set(old_by_signature) & set(new_by_signature)):
                old = old_by_signature.pop(signature)
                new = new_by_signature.pop(signature)
                output.append(
                    _change(
                        "unchanged",
                        [_snapshot_id(old)],
                        [_snapshot_id(new)],
                        str(old.source_page_url),
                        str(old.destination_url),
                        str(new.destination_url),
                        [],
                        "The same source/provider placement signature is present in both dated snapshots.",
                    )
                )
            old_items = list(old_by_signature.values())
            new_items = list(new_by_signature.values())
            if len(old_items) == len(new_items) == 1:
                old, new = old_items[0], new_items[0]
                changed_fields = [
                    field
                    for field in ("anchor_text", "rel_attributes", "destination_url")
                    if _snapshot_field(old, field) != _snapshot_field(new, field)
                ]
                output.append(
                    _change(
                        "changed",
                        [_snapshot_id(old)],
                        [_snapshot_id(new)],
                        str(old.source_page_url),
                        str(old.destination_url),
                        str(new.destination_url),
                        changed_fields,
                        "One remaining source/provider placement changed between snapshots.",
                    )
                )
                continue
            if old_items and new_items:
                current_ids = [_snapshot_id(item) for item in new_items]
                for item in old_items:
                    output.append(
                        _change(
                            "not_observed_in_latest_snapshot",
                            [_snapshot_id(item)],
                            current_ids,
                            str(item.source_page_url),
                            str(item.destination_url),
                            None,
                            [],
                            "Multiple placements share an ambiguous source/provider key; no exact one-to-one match is supported.",
                        )
                    )
                for item in new_items:
                    output.append(
                        _change(
                            "newly_observed",
                            [],
                            [_snapshot_id(item)],
                            str(item.source_page_url),
                            None,
                            str(item.destination_url),
                            [],
                            "A new unmatched record appears in the later snapshot; matching is ambiguous for other placements.",
                        )
                    )
                continue
            if old_items:
                for item in old_items:
                    output.append(
                        _change(
                            "not_observed_in_latest_snapshot",
                            [_snapshot_id(item)],
                            new_ids,
                            str(item.source_page_url),
                            str(item.destination_url),
                            None,
                            [],
                            "No unambiguous current record matched this prior placement.",
                        )
                    )
                continue
            if new_items:
                for item in new_items:
                    output.append(
                        _change(
                            "newly_observed",
                            [],
                            [_snapshot_id(item)],
                            str(item.source_page_url),
                            None,
                            str(item.destination_url),
                            [],
                            "A new unmatched record appears in the later snapshot.",
                        )
                    )
                continue
        if len(old_items) == len(new_items) == 1:
            old, new = old_items[0], new_items[0]
            changed_fields = [
                field
                for field in ("anchor_text", "rel_attributes", "destination_url")
                if _snapshot_field(old, field) != _snapshot_field(new, field)
            ]
            if changed_fields:
                state = "changed"
                reason = "One source/provider placement is present in both dated snapshots with changed fields."
            else:
                state = "unchanged"
                reason = "The same source/provider placement is present in both dated snapshots."
            output.append(
                _change(
                    state,
                    old_ids,
                    new_ids,
                    str(old.source_page_url),
                    str(old.destination_url),
                    str(new.destination_url),
                    changed_fields,
                    reason,
                )
            )
            continue
        if not old_items:
            for item in new_items:
                output.append(
                    _change(
                        "newly_observed",
                        [],
                        [_snapshot_id(item)],
                        str(item.source_page_url),
                        None,
                        str(item.destination_url),
                        [],
                        "This record appears in the later provider snapshot only.",
                    )
                )
            continue
        if not new_items:
            confirmed = {
                (
                    _normalize_url(str(item.source_page_url)),
                    _normalize_url(str(item.destination_url)),
                    item.provider_name,
                )
                for item in current.confirmed_removals
            }
            for item in old_items:
                is_confirmed = (
                    _normalize_url(str(item.source_page_url)),
                    _normalize_url(str(item.destination_url)),
                    item.provider_name,
                ) in confirmed
                state = (
                    "confirmed_lost"
                    if is_confirmed
                    and previous.export_complete
                    and current.export_complete
                    else "not_observed_in_latest_snapshot"
                )
                output.append(
                    _change(
                        state,
                        [_snapshot_id(item)],
                        [],
                        str(item.source_page_url),
                        str(item.destination_url),
                        None,
                        [],
                        (
                            "Separate direct removal evidence was supplied."
                            if state == "confirmed_lost"
                            else "Absence from an export is not proof of removal; completeness or direct verification is insufficient."
                        ),
                    )
                )
            continue
        for item in old_items:
            output.append(
                _change(
                    "not_observed_in_latest_snapshot",
                    [_snapshot_id(item)],
                    new_ids,
                    str(item.source_page_url),
                    str(item.destination_url),
                    None,
                    [],
                    "Multiple placements share a source/provider key; matching is ambiguous without a stable placement key.",
                )
            )
    return sorted(
        output, key=lambda item: (item.source_page_url, item.state, item.change_id)
    )


def _group_comparison(
    records: list[BacklinkEvidence],
) -> dict[tuple[str, str, str], list[BacklinkEvidence]]:
    groups: dict[tuple[str, str, str], list[BacklinkEvidence]] = defaultdict(list)
    for record in records:
        source = _normalize_url(str(record.source_page_url)) or str(
            record.source_page_url
        )
        key = record.placement_key or ""
        groups[(source, record.provider_name, key)].append(record)
    for items in groups.values():
        items.sort(
            key=lambda item: (
                _normalize_url(str(item.destination_url)) or str(item.destination_url),
                _phrase(item.anchor_text or ""),
                tuple(sorted(_normalize_rel(item.rel_attributes))),
            )
        )
    return groups


def _snapshot_id(item: BacklinkEvidence) -> str:
    return _stable_id(
        "BACKLINK",
        _json(
            [
                _normalize_url(str(item.source_page_url)),
                _normalize_url(str(item.destination_url)),
                item.anchor_text,
                item.image_alt_text,
                _normalize_rel(item.rel_attributes),
                item.provider_name,
                item.data_origin,
                item.observation_timestamp.isoformat(),
                item.placement_key,
                item.image_link,
            ]
        ),
    )


def _snapshot_field(item: BacklinkEvidence, field: str):
    if field == "destination_url":
        return _normalize_url(str(item.destination_url))
    if field == "rel_attributes":
        return _normalize_rel(item.rel_attributes)
    if field == "anchor_text":
        return " ".join((item.anchor_text or "").split())
    return getattr(item, field)


def _evidence_signature(item: BacklinkEvidence) -> str:
    return _json(
        [
            _normalize_url(str(item.source_page_url)),
            _normalize_url(str(item.destination_url)),
            _phrase(item.anchor_text or ""),
            item.image_alt_text,
            _normalize_rel(item.rel_attributes),
            item.provider_name,
            item.data_origin,
            item.image_link,
        ]
    )


def _change(state, old_ids, new_ids, source, old_url, new_url, fields, reason):
    material = [state, old_ids, new_ids, source, old_url, new_url, fields]
    return SnapshotChange(
        change_id=_stable_id("CHANGE", _json(material)),
        state=state,
        previous_observation_ids=old_ids,
        current_observation_ids=new_ids,
        source_page_url=source,
        previous_destination_url=old_url,
        current_destination_url=new_url,
        changed_fields=fields,
        reason=reason,
    )


def _competitor_gaps(target, competitors):
    target_domains = {item.registrable_domain for item in target}
    grouped: dict[str, list[BacklinkObservation]] = defaultdict(list)
    for item in competitors:
        if item.registrable_domain not in target_domains:
            grouped[item.registrable_domain].append(item)
    result = []
    for domain, records in sorted(grouped.items()):
        evidence = sorted(
            {
                item.topical_relevance_evidence
                for item in records
                if item.topical_relevance_evidence
            }
        )
        result.append(
            CompetitorGap(
                referring_domain=domain,
                competitor_names=sorted(
                    {getattr(item, "competitor_name", "competitor") for item in records}
                ),
                competitor_source_urls=sorted(
                    {item.normalized_source_url for item in records}
                ),
                competitor_destination_urls=sorted(
                    {item.normalized_destination_url for item in records}
                ),
                relevance_evidence=evidence,
                relevance_status="evidence_supplied" if evidence else "not_assessed",
                limitation=(
                    "A competitor record documents a link on this domain, not publisher interest, suitability, or a guaranteed opportunity."
                    if evidence
                    else "Domain overlap is only a research candidate; topical relevance and publisher suitability were not assessed."
                ),
            )
        )
    return result


def _findings(observations):
    groups: dict[str, list[BacklinkObservation]] = defaultdict(list)
    if any(item.verification_status == "provider_reported" for item in observations):
        groups["BACKLINK_PROVIDER_REPORTED_ONLY"] = [
            item
            for item in observations
            if item.verification_status == "provider_reported"
        ]
    if any(
        item.anchor_classification.classification == "empty" for item in observations
    ):
        groups["BACKLINK_MISSING_ANCHOR"] = [
            item
            for item in observations
            if item.anchor_classification.classification == "empty"
        ]
    if any(item.acquisition_method in (None, "unknown") for item in observations):
        groups["BACKLINK_ACQUISITION_METHOD_UNKNOWN"] = [
            item
            for item in observations
            if item.acquisition_method in (None, "unknown")
        ]
    titles = {
        "BACKLINK_PROVIDER_REPORTED_ONLY": "Provider-reported links are not independently verified",
        "BACKLINK_MISSING_ANCHOR": "Backlink anchor text is missing",
        "BACKLINK_ACQUISITION_METHOD_UNKNOWN": "Acquisition method is not evidenced",
    }
    observations_text = {
        "BACKLINK_PROVIDER_REPORTED_ONLY": "Imported provider records are provider-reported evidence and were not independently verified by this offline audit.",
        "BACKLINK_MISSING_ANCHOR": "One or more supplied backlink observations have no visible anchor text or supplied image alternative text.",
        "BACKLINK_ACQUISITION_METHOD_UNKNOWN": "The acquisition method is unknown unless the record supplies both a method and supporting source evidence.",
    }
    actions = {
        "BACKLINK_PROVIDER_REPORTED_ONLY": "Treat the records as reported observations. If a decision requires current verification, have a reviewer inspect the source directly and record separate verification evidence.",
        "BACKLINK_MISSING_ANCHOR": "Review the source evidence if available; do not infer the anchor text or contact the publisher automatically.",
        "BACKLINK_ACQUISITION_METHOD_UNKNOWN": "Leave acquisition method unknown unless first-party or provider source evidence supports a classification.",
    }
    findings = []
    for rule, records in sorted(groups.items()):
        ids = sorted({item.observation_id for item in records})
        urls = sorted({item.normalized_destination_url for item in records})
        sources = sorted({item.normalized_source_url for item in records})
        findings.append(
            BacklinkFinding(
                finding_id=_stable_id("BACKLINK", _json([rule, ids, urls])),
                rule_id=rule,
                title=titles[rule],
                observation_ids=ids,
                source_urls=sources,
                affected_urls=urls,
                evidence_sufficiency="medium" if records else "insufficient",
                priority="info",
                priority_justification="Informational evidence-quality classification; no ranking impact or link value is inferred.",
                observation=observations_text[rule],
                next_action=actions[rule],
                limitations=[
                    "The audit does not fetch external pages or validate provider claims.",
                    "No action, removal, ranking change, or publisher intent is inferred.",
                ],
                acceptance_test="Confirm the finding references only supplied record IDs and that unverified/provider-reported data is never described as independently verified.",
            )
        )
    return findings


def _campaigns(observations, mappings: list[PageTopicMapping]) -> list[CampaignBrief]:
    result = []
    destinations = sorted({item.normalized_destination_url for item in observations})
    for category, title, method in CAMPAIGN_TEMPLATES:
        evidence_records = [
            item
            for item in observations
            if method != "unknown"
            and item.acquisition_method == method
            and item.acquisition_method_evidence
        ]
        if category == "broken_link_replacement":
            evidence_records = []
        mapped_destinations = {_normalize_url(str(mapping.url)) for mapping in mappings}
        destination = next(
            (url for url in destinations if url in mapped_destinations),
            destinations[0] if destinations else None,
        )
        evidence_ids = sorted({item.observation_id for item in evidence_records})
        publishers = sorted(
            {
                item.normalized_source_url
                for item in evidence_records
                if item.publisher_evidence
            }
        )
        result.append(
            CampaignBrief(
                campaign_id=_stable_id(
                    "CAMPAIGN",
                    _json([category, evidence_ids, destination]),
                ),
                category=category,
                title=title,
                evidence_status=(
                    "evidence_backed"
                    if evidence_records
                    else "generic_strategy_template"
                ),
                source_evidence_ids=evidence_ids,
                publisher_leads=publishers,
                audience_and_topical_relevance=(
                    "Use only the audience and topical relevance explicitly evidenced in the cited source record; independently validate fit before proceeding."
                    if evidence_records
                    else "Generic research template only. No publisher, audience, or topical fit has been supplied or verified."
                ),
                proposed_useful_content=CAMPAIGN_CONTENT[category],
                potential_destination_url=destination,
                editorial_and_spam_risks=[CAMPAIGN_RISKS[category]],
                research_limitations=[
                    "No publisher lead is created from a domain alone.",
                    "No placement, permission, relationship, or response is implied.",
                    "No external pages are fetched during this analysis.",
                ],
            )
        )
    return result


def _topics(mappings: list[PageTopicMapping]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for mapping in mappings:
        destination = _normalize_url(str(mapping.url))
        if destination:
            result[destination].update(_phrase(keyword) for keyword in mapping.keywords)
    return result


def _registrable_domain(host: str) -> str:
    normalized = host.casefold().rstrip(".")
    try:
        result = get_sld(normalized, strict=True)
    except (ValueError, UnicodeError):
        result = None
    return result.casefold() if result else normalized


def _is_approved_site_host(host: str, approved_hosts: frozenset[str]) -> bool:
    approved_domains = {allowed.removeprefix("www.") for allowed in approved_hosts}
    return any(
        host == domain or host.endswith(f".{domain}") for domain in approved_domains
    )


def _record_signature(item: BacklinkObservation) -> str:
    return _json(
        [
            item.normalized_source_url,
            item.normalized_destination_url,
            item.anchor_text,
            item.image_alt_text,
            item.rel_attributes,
            item.provider_name,
            item.observation_timestamp.isoformat(),
        ]
    )


def _stable_id(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
