import hashlib
import json
import logging
from datetime import UTC, date, datetime
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.crawler.urls import canonicalize_url
from sga.structured_data.extractor import (
    ParsedEntity,
    extract_structured_entities,
)
from sga.structured_data.google_policy import (
    GOOGLE_POLICY_REVIEWED_AT,
    GOOGLE_POLICY_VERSION,
    GoogleFeaturePolicy,
    policies_for_types,
    policy_is_stale,
)
from sga.structured_data.schemas import (
    StructuredDataAuditResponse,
    StructuredDataEntity,
    StructuredDataEvidenceSufficiency,
    StructuredDataFinding,
    StructuredDataUnavailableCheck,
)
from sga.structured_data.vocabulary import (
    DEPRECATED_TERMS,
    DEPRECATED_TYPES,
    PROPERTY_REGISTRY,
    SCHEMA_ORG_CURRENT_DATA_URL,
    SCHEMA_ORG_RELEASES_URL,
    TYPE_REGISTRY,
    VOCABULARY_REVIEWED_AT,
    VOCABULARY_VERSION,
    is_schema_namespace,
    is_subtype,
    schema_term_name,
    value_matches_range,
)

logger = logging.getLogger(__name__)
SUPPORTED_VOCABULARY_VERSION = VOCABULARY_VERSION
MAX_FINDINGS = 5000
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
GOOGLE_POLICY_MAX_AGE_DAYS = 180
VOCABULARY_MAX_AGE_DAYS = 365


class StructuredDataEngine:
    """Analyze only bounded structured-data fragments in validated crawl evidence."""

    def __init__(self, *, current_date: date | None = None) -> None:
        self._current_date = current_date

    def analyze(self, crawl: CrawlResponse) -> StructuredDataAuditResponse:
        try:
            requested_url = canonicalize_url(crawl.requested_url)
            matched_primary_scope = False
            for page in crawl.pages:
                canonicalize_url(str(page.final_url))
                if page.requested_url is not None:
                    page_requested_url = canonicalize_url(str(page.requested_url))
                    matched_primary_scope = (
                        matched_primary_scope or page_requested_url == requested_url
                    )
                else:
                    matched_primary_scope = (
                        matched_primary_scope
                        or canonicalize_url(str(page.final_url)) == requested_url
                    )
            if crawl.pages and not matched_primary_scope:
                raise ValueError(
                    "The supplied page evidence does not match the requested audit scope"
                )
        except UrlRejected as exc:
            raise ValueError(str(exc)) from exc

        parsed, issues, unavailable_sources = extract_structured_entities(crawl)
        timestamp = max(
            (page.fetched_at for page in crawl.pages),
            default=crawl.completed_at or _EPOCH,
        )
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            timestamp = _EPOCH

        entities = [_normalize_entity(item) for item in parsed]
        findings: dict[str, StructuredDataFinding] = {}
        for issue in issues:
            _add_finding(
                findings,
                rule_id=issue.rule_id,
                category=issue.category,
                status=issue.status,
                affected_url=issue.page_url,
                title=issue.title,
                observed=issue.observed,
                evidence_refs=[issue.source_ref],
                recommendation=issue.recommendation,
                timestamp=issue.timestamp,
            )

        policy_date = self._current_date or datetime.now(UTC).date()
        pages_by_url = {str(page.final_url): page for page in crawl.pages}
        policy_stale = policy_is_stale(
            GOOGLE_POLICY_REVIEWED_AT,
            today=policy_date,
            max_age_days=GOOGLE_POLICY_MAX_AGE_DAYS,
        )
        vocabulary_stale = policy_is_stale(
            VOCABULARY_REVIEWED_AT,
            today=policy_date,
            max_age_days=VOCABULARY_MAX_AGE_DAYS,
        )
        for item, normalized in zip(parsed, entities, strict=True):
            _validate_entity(
                item,
                findings,
                item.observed_at,
                entity_id=normalized.entity_id,
            )
            if vocabulary_stale:
                _add_finding(
                    findings,
                    rule_id="SCHEMA_VOCABULARY_REVIEW_REQUIRED",
                    category="not_assessed",
                    status="unavailable",
                    affected_url=item.page_url,
                    entity_id=normalized.entity_id,
                    source_location=item.path,
                    title="Schema.org vocabulary snapshot needs review",
                    observed=f"The bundled vocabulary snapshot exceeds its {VOCABULARY_MAX_AGE_DAYS}-day review window.",
                    evidence_refs=[item.source_ref],
                    recommendation="Verify the local type, property, hierarchy, and range definitions against official Schema.org data before relying on these checks.",
                    timestamp=item.observed_at,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url=SCHEMA_ORG_CURRENT_DATA_URL,
                    severity="info",
                    confidence=1.0,
                    rationale="Schema.org vocabulary evolves and the bundled subset is intentionally not exhaustive.",
                    acceptance_test="Review official release information and current term definitions; refresh the local snapshot only after source validation.",
                )
            _validate_google_policy(
                item,
                findings,
                item.observed_at,
                entity_id=normalized.entity_id,
                policy_stale=policy_stale,
            )
            _validate_content_claims(
                item,
                findings,
                item.observed_at,
                entity_id=normalized.entity_id,
                page=pages_by_url.get(item.page_url),
            )
        _validate_identifiers(parsed, findings)
        for page_url, reason in unavailable_sources:
            _add_finding(
                findings,
                rule_id="STRUCTURED_MARKUP_UNAVAILABLE",
                category="unavailable",
                status="unavailable",
                affected_url=page_url,
                title="Structured markup evidence unavailable",
                observed=reason,
                evidence_refs=["page.structured_data_extraction_available"],
                recommendation="Provide validated M2 evidence containing bounded structured-markup observations.",
                timestamp=timestamp,
            )

        unavailable_checks: list[StructuredDataUnavailableCheck] = []
        pages_with_markup = {
            str(page.final_url)
            for page in crawl.pages
            if page.structured_data_extraction_available and page.structured_data_markup
        }
        for page in crawl.pages:
            page_url = str(page.final_url)
            if (
                page.structured_data_extraction_available
                and not page.structured_data_markup
            ):
                _add_finding(
                    findings,
                    rule_id="NO_STRUCTURED_MARKUP_OBSERVED",
                    category="unavailable",
                    status="unavailable",
                    affected_url=page_url,
                    title="No supported structured markup observed",
                    observed="The bounded M2 extraction completed but found no JSON-LD, Microdata, or RDFa blocks.",
                    evidence_refs=["page.structured_data_extraction_available"],
                    recommendation="Confirm the saved page evidence and markup scope before concluding that structured data is absent.",
                    timestamp=page.fetched_at,
                )
            if page_url not in {item.page_url for item in parsed}:
                _add_finding(
                    findings,
                    rule_id="GOOGLE_FEATURE_CHECK_NOT_ASSESSED",
                    category="not_assessed",
                    status="unavailable",
                    affected_url=page_url,
                    title="Google feature check not assessed",
                    observed="No supported structured entity was available for feature-specific policy checks.",
                    evidence_refs=(
                        [block.source_ref for block in page.structured_data_markup[:20]]
                        or ["page.structured_data_extraction_available"]
                    ),
                    recommendation="Supply complete structured-markup evidence before evaluating a feature-specific rule.",
                    timestamp=page.fetched_at,
                    rule_version=GOOGLE_POLICY_VERSION,
                    severity="info",
                    confidence=1.0,
                    rationale="No entity declaration was available to associate with a Google feature policy.",
                    acceptance_test="Provide a typed entity in validated M2 evidence and confirm a feature policy is selected.",
                )
            if page_url not in pages_with_markup:
                unavailable_checks.append(
                    StructuredDataUnavailableCheck(
                        check_id="MARKUP_ENTITY_ANALYSIS",
                        affected_url=page_url,
                        reason=(
                            "No structured entities were available from this page's supplied evidence."
                        ),
                    )
                )

        for page_url, reason in unavailable_sources:
            if not any(item.affected_url == page_url for item in unavailable_checks):
                unavailable_checks.append(
                    StructuredDataUnavailableCheck(
                        check_id="MARKUP_SOURCE_CAPTURE",
                        affected_url=page_url,
                        reason=reason,
                    )
                )

        ordered_findings = sorted(
            findings.values(),
            key=lambda item: (item.rule_id, item.affected_url, item.finding_id),
        )
        unavailable_checks.sort(
            key=lambda item: (item.check_id, item.affected_url, item.reason)
        )
        audit_id = _stable_identifier(
            "SDAUDIT",
            json.dumps(
                {
                    "requested_url": requested_url,
                    "pages": [
                        {
                            "url": str(page.final_url),
                            "timestamp": page.fetched_at.isoformat(),
                            "markup": [
                                block.source_ref
                                for block in page.structured_data_markup
                            ],
                        }
                        for page in crawl.pages
                    ],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        return StructuredDataAuditResponse(
            audit_id=audit_id,
            audited_at=timestamp,
            requested_url=requested_url,
            pages_audited=len(crawl.pages),
            evidence_sufficiency=StructuredDataEvidenceSufficiency(
                complete_for_captured_formats=bool(crawl.pages)
                and all(
                    page.structured_data_extraction_available
                    and not page.structured_data_markup_truncated
                    for page in crawl.pages
                ),
                pages_with_extraction=sum(
                    page.structured_data_extraction_available for page in crawl.pages
                ),
                pages_with_markup=sum(
                    bool(page.structured_data_markup) for page in crawl.pages
                ),
                pages_with_truncated_markup=sum(
                    page.structured_data_markup_truncated for page in crawl.pages
                ),
                pages_without_markup_source=sum(
                    not page.structured_data_extraction_available
                    for page in crawl.pages
                ),
                explanation=(
                    "Completeness describes only the bounded captured JSON-LD, "
                    "Microdata, and RDFa formats; it is not a claim about all page "
                    "semantics or Google feature eligibility."
                ),
            ),
            entities=entities,
            findings=ordered_findings,
            unavailable_checks=unavailable_checks,
            summary=(
                f"Analyzed {len(crawl.pages)} page(s), normalized {len(entities)} "
                f"structured-data entity declaration(s), and recorded "
                f"{len(ordered_findings)} finding(s)."
            ),
        )


def _normalize_entity(item: ParsedEntity) -> StructuredDataEntity:
    identifier = _normalized_identifier(item.identifier, item.page_url)
    digest = hashlib.sha256(
        "\0".join(
            (
                item.page_url,
                item.syntax_format,
                item.source_ref,
                item.path,
                identifier or "",
            )
        ).encode()
    ).hexdigest()[:16]
    return StructuredDataEntity(
        entity_id=f"ENTITY-{digest}",
        source_page_url=item.page_url,
        observed_at=item.observed_at,
        syntax_format=item.syntax_format,
        source_refs=[item.source_ref],
        types=list(dict.fromkeys(item.types))[:20],
        schema_context_supported=item.schema_context_supported,
        identifier=identifier,
        properties=item.properties,
        property_evidence_refs={key: [item.source_ref] for key in item.properties},
    )


def _validate_entity(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    *,
    entity_id: str,
) -> None:
    if not item.schema_context_supported:
        return
    canonical_types = {
        name
        for raw_type in item.types
        if (name := schema_term_name(raw_type)) is not None and name in TYPE_REGISTRY
    }
    unknown_schema_types = [
        raw_type
        for raw_type in item.types
        if (
            is_schema_namespace(raw_type)
            or (
                not raw_type.startswith(("http://", "https://")) and ":" not in raw_type
            )
        )
        and (name := schema_term_name(raw_type)) is not None
        and name not in TYPE_REGISTRY
    ]
    extension_types = [
        raw_type
        for raw_type in item.types
        if not is_schema_namespace(raw_type)
        and (raw_type.startswith(("http://", "https://")) or ":" in raw_type)
    ]
    if unknown_schema_types:
        _add_finding(
            findings,
            rule_id="SCHEMA_TYPE_MAPPING_UNAVAILABLE",
            category="vocabulary_warning",
            status="advisory",
            affected_url=item.page_url,
            entity_id=entity_id,
            source_location=item.path,
            title="Schema.org type is outside the bundled subset",
            observed=f"The Schema.org type(s) {', '.join(unknown_schema_types)[:500]} are not defined in this local snapshot.",
            evidence_refs=[item.source_ref],
            recommendation="Check the term against the cited current Schema.org definition; this finding does not mean the type is invalid.",
            timestamp=timestamp,
            rule_version=VOCABULARY_VERSION,
            rule_reference_url="https://schema.org/docs/releases.html",
            severity="info",
            confidence=0.65,
            rationale="The bundled registry is deliberately partial, and unknown terms may be valid vocabulary additions.",
            acceptance_test="Confirm the term exists in the current Schema.org vocabulary or an approved extension.",
        )

    for raw_type in item.types:
        type_name = schema_term_name(raw_type)
        replacement = DEPRECATED_TYPES.get(type_name or "")
        if replacement is not None:
            _add_deprecated_term_finding(
                item,
                findings,
                timestamp,
                entity_id,
                type_name or raw_type,
                replacement,
            )

    if extension_types:
        _add_finding(
            findings,
            rule_id="SCHEMA_EXTENSION_VOCABULARY_NOT_ASSESSED",
            category="not_assessed",
            status="unavailable",
            affected_url=item.page_url,
            entity_id=entity_id,
            source_location=item.path,
            title="Extension vocabulary was not validated",
            observed=f"Extension type(s) {', '.join(extension_types)[:500]} are outside the bundled Schema.org vocabulary.",
            evidence_refs=[item.source_ref],
            recommendation="Validate extension terms against the extension publisher's vocabulary without treating them as invalid here.",
            timestamp=timestamp,
            rule_version=VOCABULARY_VERSION,
            rule_reference_url=SCHEMA_ORG_CURRENT_DATA_URL,
            severity="info",
            confidence=1.0,
            rationale="The analyzer intentionally does not download or expand external vocabularies.",
            acceptance_test="Resolve the type definition from a trusted, locally reviewed extension vocabulary.",
        )

    for raw_property, value in item.properties.items():
        property_name = schema_term_name(raw_property)
        if property_name is None:
            if raw_property.startswith(("http://", "https://")) or ":" in raw_property:
                _add_finding(
                    findings,
                    rule_id="SCHEMA_EXTENSION_PROPERTY_NOT_ASSESSED",
                    category="not_assessed",
                    status="unavailable",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="Extension property was not validated",
                    observed=f"The property term {raw_property[:300]} is outside the local Schema.org property snapshot.",
                    evidence_refs=[item.source_ref],
                    recommendation="Validate the term using its locally approved extension vocabulary; this analyzer does not fetch or expand extension definitions.",
                    timestamp=timestamp,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url=SCHEMA_ORG_CURRENT_DATA_URL,
                    severity="info",
                    confidence=1.0,
                    rationale="The property uses an external or prefixed namespace not represented by the local Schema.org subset.",
                    acceptance_test="Resolve the property through an approved local extension definition and verify its domain and range.",
                )
            continue
        definition = PROPERTY_REGISTRY.get(property_name)
        replacement = DEPRECATED_TERMS.get(property_name)
        if replacement is not None:
            _add_deprecated_term_finding(
                item,
                findings,
                timestamp,
                entity_id,
                property_name,
                replacement,
            )
        if definition is None:
            if not raw_property.startswith(("http://", "https://")):
                _add_finding(
                    findings,
                    rule_id="SCHEMA_PROPERTY_NOT_IN_LOCAL_SNAPSHOT",
                    category="vocabulary_warning",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="Schema.org property is outside the bundled subset",
                    observed=f"The property {property_name} is not defined in this local vocabulary snapshot.",
                    evidence_refs=[item.source_ref],
                    recommendation="Check the property against the current Schema.org vocabulary; this finding does not mean the property is invalid.",
                    timestamp=timestamp,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url=SCHEMA_ORG_RELEASES_URL,
                    severity="info",
                    confidence=0.65,
                    rationale="The property may be a valid Schema.org addition or a term introduced by an extension context.",
                    acceptance_test="Confirm the property and its expected value type in a trusted vocabulary source.",
                )
            continue
        if canonical_types and not any(
            is_subtype(type_name, domain)
            for type_name in canonical_types
            for domain in definition.domains
        ):
            _add_finding(
                findings,
                rule_id="SCHEMA_PROPERTY_DOMAIN_REVIEW",
                category="vocabulary_warning",
                status="advisory",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title="Property domain is unusual for the declared type",
                observed=f"{property_name} is not documented for declared type(s) {', '.join(sorted(canonical_types))}.",
                evidence_refs=[item.source_ref],
                recommendation="Review the property's Schema.org domain guidance; domain expectations are advisory, not a rejection of valid markup.",
                timestamp=timestamp,
                rule_version=VOCABULARY_VERSION,
                rule_reference_url=f"https://schema.org/{property_name}",
                severity="warning",
                confidence=0.75,
                rationale="Schema.org domain guidance may identify an unusual association but is not treated as a closed-world constraint.",
                acceptance_test="Confirm the property's stated domain and verify the term's use against the source context.",
            )

        values = value if isinstance(value, list) else [value]
        for value_item in values:
            if isinstance(value_item, str) and not value_item.strip():
                _add_finding(
                    findings,
                    rule_id="SCHEMA_PROPERTY_EMPTY_VALUE",
                    category="vocabulary_warning",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="Structured-data property has an empty value",
                    observed=f"{property_name} is present as an empty string and does not provide a usable value.",
                    evidence_refs=[item.source_ref],
                    recommendation="Confirm whether the empty property should be omitted or populated from verified evidence.",
                    timestamp=timestamp,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url=f"https://schema.org/{property_name}",
                    severity="warning",
                    confidence=0.9,
                    rationale="An empty string does not communicate the property's declared value.",
                    acceptance_test="Verify that the property contains an evidence-backed, non-empty value or is omitted.",
                )
            if not any(
                value_matches_range(value_item, expected)
                for expected in definition.ranges
            ):
                _add_finding(
                    findings,
                    rule_id="PROPERTY_VALUE_SHAPE_MISMATCH",
                    category="vocabulary_error",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="Property value does not match a known range",
                    observed=f"{property_name} has a value incompatible with the locally known range {', '.join(definition.ranges)}.",
                    evidence_refs=[item.source_ref],
                    recommendation="Review the observed value against the cited Schema.org range before changing the markup.",
                    timestamp=timestamp,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url=f"https://schema.org/{property_name}",
                    severity="warning",
                    confidence=0.9,
                    rationale="A known property value does not match any range in the bundled Schema.org subset.",
                    acceptance_test="Validate each value against a current Schema.org range and preserve unsupported extensions for human review.",
                )

            if "URL" in definition.ranges and isinstance(value_item, str):
                try:
                    resolved_url = urljoin(item.page_url, value_item)
                except ValueError:
                    continue
                if not _valid_http_url(resolved_url):
                    _add_finding(
                        findings,
                        rule_id="PROPERTY_VALUE_SHAPE_MISMATCH",
                        category="vocabulary_error",
                        status="advisory",
                        affected_url=item.page_url,
                        entity_id=entity_id,
                        source_location=item.path,
                        title="URL-valued property is not a valid HTTP URL",
                        observed=f"The value of {property_name} is not a valid HTTP or HTTPS URL.",
                        evidence_refs=[item.source_ref],
                        recommendation="Review the URL value without fetching it; retain only a valid intended URL.",
                        timestamp=timestamp,
                        rule_version=VOCABULARY_VERSION,
                        rule_reference_url=f"https://schema.org/{property_name}",
                        severity="warning",
                        confidence=0.95,
                        rationale="The value fails the local URL syntax and safety check.",
                        acceptance_test="Confirm the URL parses as HTTP(S) without credentials and belongs to the intended entity.",
                    )

    if "WebPage" in canonical_types:
        for value in _property_values(item.properties, "url"):
            if not isinstance(value, str):
                continue
            try:
                resolved_url = urljoin(item.page_url, value)
            except ValueError:
                continue
            if _valid_http_url(resolved_url) and resolved_url != item.page_url:
                _add_finding(
                    findings,
                    rule_id="WEBPAGE_URL_SCOPE_MISMATCH",
                    category="content_inconsistency",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="WebPage URL differs from observed page URL",
                    observed="The structured WebPage URL does not match the M2 page identity.",
                    evidence_refs=[item.source_ref, "page.final_url"],
                    recommendation="Confirm canonical page identity before changing structured data.",
                    timestamp=timestamp,
                    rule_version=VOCABULARY_VERSION,
                    rule_reference_url="https://schema.org/WebPage",
                    severity="warning",
                    confidence=0.9,
                    rationale="The schema URL and the page URL in supplied M2 evidence differ.",
                    acceptance_test="Compare the structured URL with the validated final URL and any supplied canonical declaration.",
                )


def _add_deprecated_term_finding(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    entity_id: str,
    term: str,
    replacement: str,
) -> None:
    _add_finding(
        findings,
        rule_id="SCHEMA_TERM_DEPRECATED",
        category="vocabulary_warning",
        status="advisory",
        affected_url=item.page_url,
        entity_id=entity_id,
        source_location=item.path,
        title="Schema.org term is marked as superseded",
        observed=f"Schema.org marks {term} as superseded by {replacement}.",
        evidence_refs=[item.source_ref],
        recommendation=f"Review whether {replacement} accurately expresses the same relationship before adopting it.",
        timestamp=timestamp,
        rule_version=VOCABULARY_VERSION,
        rule_reference_url=f"https://schema.org/{term}",
        severity="warning",
        confidence=0.98,
        rationale="The official Schema.org term page explicitly identifies a superseding term.",
        acceptance_test=f"Confirm that the current term page still lists {replacement} as the superseding term and that the replacement matches the intended meaning.",
    )


def _validate_google_policy(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    *,
    entity_id: str,
    policy_stale: bool,
) -> None:
    if not item.schema_context_supported:
        return
    canonical_types = {
        name
        for raw_type in item.types
        if (name := schema_term_name(raw_type)) is not None and name in TYPE_REGISTRY
    }
    for policy in policies_for_types(canonical_types):
        if policy_stale:
            _add_finding(
                findings,
                rule_id="GOOGLE_POLICY_REVIEW_REQUIRED",
                category="not_assessed",
                status="unavailable",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title=f"{policy.name} policy needs a freshness review",
                observed=f"The bundled Google policy snapshot exceeds its {GOOGLE_POLICY_MAX_AGE_DAYS}-day review window.",
                evidence_refs=[item.source_ref],
                recommendation="Review the cited official Google Search Central page before interpreting feature requirements.",
                timestamp=timestamp,
                rule_version=GOOGLE_POLICY_VERSION,
                rule_reference_url=policy.reference_url,
                severity="info",
                confidence=1.0,
                rationale="Policy requirements can change independently of Schema.org vocabulary.",
                acceptance_test="Refresh the reviewed-at date only after verifying the official current policy.",
            )
            continue

        if policy.availability == "policy_review":
            _add_finding(
                findings,
                rule_id=f"{policy.policy_id}_AVAILABILITY_UNVERIFIED",
                category="not_assessed",
                status="unavailable",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title=f"{policy.name} availability is not verified",
                observed=policy.note,
                evidence_refs=[item.source_ref],
                recommendation="Confirm current feature availability and eligibility with Google Search Central; do not add markup solely to seek a rich result.",
                timestamp=timestamp,
                rule_version=GOOGLE_POLICY_VERSION,
                rule_reference_url=policy.reference_url,
                severity="info",
                confidence=1.0,
                rationale="The live feature documentation is unavailable or redirects, so this snapshot does not claim current eligibility.",
                acceptance_test="Check the linked official documentation and record the current supported feature and restrictions.",
            )
            continue

        if policy.availability == "not_supported":
            _add_finding(
                findings,
                rule_id=f"{policy.policy_id}_NOT_IN_SEARCH_GALLERY",
                category="google_feature_not_supported",
                status="advisory",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title=f"No Google rich-result feature is defined for {policy.name}",
                observed=policy.note,
                evidence_refs=[item.source_ref],
                recommendation="Keep any valid Schema.org markup for its general semantics, but do not present it as a Google rich-result feature.",
                timestamp=timestamp,
                rule_version=GOOGLE_POLICY_VERSION,
                rule_reference_url=policy.reference_url,
                severity="info",
                confidence=0.9,
                rationale="The feature is absent from the locally reviewed Google Search structured-data feature registry.",
                acceptance_test="Confirm the current Search gallery still does not define the claimed feature.",
            )
            continue

        property_names = {
            name
            for key in item.properties
            if (name := schema_term_name(key)) is not None
            if any(
                _has_usable_property_value(name, value)
                for value in _property_values(item.properties, name)
            )
        }
        for property_name in policy.required_properties:
            if property_name not in property_names:
                _add_finding(
                    findings,
                    rule_id=f"{policy.policy_id}_{property_name.upper()}_REQUIRED",
                    category="google_required_property_missing",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title=f"Google {policy.name} required property is missing",
                    observed=f"{policy.name} requires {property_name} for its documented feature profile.",
                    evidence_refs=[item.source_ref],
                    recommendation=f"Have a human verify whether accurate {property_name} evidence exists before considering this markup.",
                    timestamp=timestamp,
                    rule_version=GOOGLE_POLICY_VERSION,
                    rule_reference_url=policy.reference_url,
                    severity="warning",
                    confidence=0.95,
                    rationale="The linked Google documentation lists this property as required for the specific feature.",
                    acceptance_test=f"Confirm {property_name} is present, correctly typed, and supported by page evidence.",
                )
        for property_name in policy.recommended_properties:
            if property_name not in property_names:
                _add_finding(
                    findings,
                    rule_id=f"{policy.policy_id}_{property_name.upper()}_RECOMMENDED",
                    category="google_recommended_property_missing",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title=f"Google recommends reviewing {property_name}",
                    observed=f"{property_name} is a recommended, not required, property for {policy.name}.",
                    evidence_refs=[item.source_ref],
                    recommendation=f"Add {property_name} only if it accurately reflects content visible to users and is confirmed by a human.",
                    timestamp=timestamp,
                    rule_version=GOOGLE_POLICY_VERSION,
                    rule_reference_url=policy.reference_url,
                    severity="info",
                    confidence=0.9,
                    rationale="The linked Google documentation labels this field recommended, not required.",
                    acceptance_test=f"Determine whether truthful {property_name} evidence is available; do not invent it to satisfy a recommendation.",
                )

        if policy.minimum_list_items:
            entries = _property_values(item.properties, "itemListElement")
            if len(entries) < policy.minimum_list_items:
                _add_finding(
                    findings,
                    rule_id="GOOGLE_BREADCRUMB_MINIMUM_ITEMS",
                    category="google_required_property_missing",
                    status="advisory",
                    affected_url=item.page_url,
                    entity_id=entity_id,
                    source_location=item.path,
                    title="Breadcrumb trail needs at least two list items",
                    observed="Google's breadcrumb feature documentation specifies a trail containing at least two ListItem entries.",
                    evidence_refs=[item.source_ref],
                    recommendation="Verify that a genuine user navigation trail with at least two ordered items exists before editing markup.",
                    timestamp=timestamp,
                    rule_version=GOOGLE_POLICY_VERSION,
                    rule_reference_url=policy.reference_url,
                    severity="warning",
                    confidence=0.95,
                    rationale="The supplied BreadcrumbList is absent or has fewer entries than the documented minimum.",
                    acceptance_test="Confirm at least two ListItem values with consecutive positive positions and appropriate labels.",
                )
            else:
                _validate_breadcrumb_items(
                    entries,
                    item,
                    findings,
                    timestamp,
                    entity_id,
                    policy,
                )


def _validate_breadcrumb_items(
    entries: list[Any],
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    entity_id: str,
    policy: GoogleFeaturePolicy,
) -> None:
    positions: list[int] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            _add_breadcrumb_finding(
                findings,
                item,
                timestamp,
                entity_id,
                policy,
                index,
                "Breadcrumb entry is not a ListItem object",
                "Each Google breadcrumb entry must be represented as a ListItem.",
            )
            continue
        raw_type = entry.get("@type")
        if raw_type is not None:
            raw_types = [raw_type] if isinstance(raw_type, str) else raw_type
            if not isinstance(raw_types, list) or not any(
                isinstance(raw, str)
                and (name := schema_term_name(raw)) is not None
                and is_subtype(name, "ListItem")
                for raw in raw_types
            ):
                _add_breadcrumb_finding(
                    findings,
                    item,
                    timestamp,
                    entity_id,
                    policy,
                    index,
                    "Breadcrumb entry has an incompatible type",
                    "An inline breadcrumb entry must use ListItem or a recognized ListItem subtype.",
                )
        elif not isinstance(entry.get("@id"), str):
            _add_breadcrumb_finding(
                findings,
                item,
                timestamp,
                entity_id,
                policy,
                index,
                "Breadcrumb entry has no ListItem type or reference",
                "A breadcrumb entry must be a ListItem declaration or a reference to one.",
            )
        raw_position = entry.get("position")
        if (
            not isinstance(raw_position, int)
            or isinstance(raw_position, bool)
            or raw_position < 1
        ):
            _add_breadcrumb_finding(
                findings,
                item,
                timestamp,
                entity_id,
                policy,
                index,
                "Breadcrumb position is missing or invalid",
                "Each ListItem must have a positive integer position.",
            )
        else:
            positions.append(raw_position)
        name = entry.get("name")
        item_value = entry.get("item")
        is_last = index == len(entries) - 1
        if not isinstance(name, str) and not (
            isinstance(item_value, dict)
            and (
                isinstance(item_value.get("name"), str)
                or isinstance(item_value.get("@id"), str)
            )
        ):
            _add_breadcrumb_finding(
                findings,
                item,
                timestamp,
                entity_id,
                policy,
                index,
                "Breadcrumb label is missing",
                "Each breadcrumb needs a name unless its item is a named Thing.",
            )
        if item_value is None and not is_last:
            _add_breadcrumb_finding(
                findings,
                item,
                timestamp,
                entity_id,
                policy,
                index,
                "Non-final breadcrumb has no item URL or entity",
                "The item property may be omitted for the final breadcrumb only.",
            )
    if positions and positions != list(range(1, len(entries) + 1)):
        _add_breadcrumb_finding(
            findings,
            item,
            timestamp,
            entity_id,
            policy,
            0,
            "Breadcrumb positions are not unique and consecutive",
            "Observed breadcrumb positions must follow the ordered 1-based sequence.",
        )


def _add_breadcrumb_finding(
    findings: dict[str, StructuredDataFinding],
    item: ParsedEntity,
    timestamp: datetime,
    entity_id: str,
    policy: GoogleFeaturePolicy,
    index: int,
    title: str,
    observed: str,
) -> None:
    _add_finding(
        findings,
        rule_id="GOOGLE_BREADCRUMB_LIST_ITEM_INVALID",
        category="google_required_property_missing",
        status="advisory",
        affected_url=item.page_url,
        entity_id=entity_id,
        source_location=f"{item.path}/itemListElement/{index}",
        title=title,
        observed=observed,
        evidence_refs=[item.source_ref],
        recommendation="Review the supplied breadcrumb structure against the current Google requirements and visible navigation.",
        timestamp=timestamp,
        rule_version=GOOGLE_POLICY_VERSION,
        rule_reference_url=policy.reference_url,
        severity="warning",
        confidence=0.95,
        rationale="The observed ListItem does not satisfy the bundled breadcrumb rule.",
        acceptance_test="Check each entry's type, position, label, and URL/entity relationship; confirm the last item rule.",
    )


def _property_values(properties: dict[str, Any], name: str) -> list[Any]:
    values: list[Any] = []
    for raw_name, value in properties.items():
        if schema_term_name(raw_name) != name:
            continue
        if isinstance(value, list):
            values.extend(value)
        else:
            values.append(value)
    return values


def _first_property_value(properties: dict[str, Any], name: str) -> Any | None:
    values = _property_values(properties, name)
    return values[0] if values else None


def _has_usable_property_value(key: str, value: Any) -> bool:
    if isinstance(value, list):
        return any(_has_usable_property_value(key, entry) for entry in value)
    if value is None or (isinstance(value, str) and not value.strip()):
        return False
    if key in {"address", "itemListElement"} and isinstance(value, dict):
        if key == "itemListElement":
            return bool(value)
        return any(
            isinstance(value.get(name), str) and value[name].strip()
            for name in (
                "streetAddress",
                "addressLocality",
                "addressRegion",
                "postalCode",
                "addressCountry",
            )
        )
    return True


def _validate_content_claims(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    *,
    entity_id: str,
    page: PageEvidence | None,
) -> None:
    canonical_types = {
        name
        for raw_type in item.types
        if (name := schema_term_name(raw_type)) is not None and name in TYPE_REGISTRY
    }
    review_types = {
        "Organization",
        "LocalBusiness",
        "Service",
        "Article",
        "BreadcrumbList",
        "FAQPage",
        "HowTo",
    }
    if not any(
        is_subtype(type_name, expected)
        for type_name in canonical_types
        for expected in review_types
    ):
        return
    claim_properties = {
        "Organization": {
            "name",
            "url",
            "logo",
            "description",
            "sameAs",
            "contactPoint",
            "address",
            "telephone",
            "email",
            "iso6523Code",
            "taxID",
            "vatID",
        },
        "LocalBusiness": {
            "name",
            "url",
            "address",
            "telephone",
            "openingHoursSpecification",
            "sameAs",
            "priceRange",
            "geo",
        },
        "Service": {
            "name",
            "description",
            "serviceType",
            "provider",
            "areaServed",
            "offers",
        },
        "Article": {
            "headline",
            "author",
            "datePublished",
            "dateModified",
            "image",
            "publisher",
        },
        "BreadcrumbList": {"itemListElement"},
        "FAQPage": {"mainEntity"},
        "HowTo": {"step", "tool", "supply", "totalTime"},
    }
    claims = sorted(
        property_name
        for type_name in canonical_types
        for expected, properties in claim_properties.items()
        if is_subtype(type_name, expected)
        for property_name in properties
        if _property_values(item.properties, property_name)
    )
    if not claims:
        return
    _add_finding(
        findings,
        rule_id="STRUCTURED_CONTENT_CLAIMS_REQUIRE_VISIBLE_CONTENT_REVIEW",
        category="content_verification_required",
        status="unavailable",
        affected_url=item.page_url,
        entity_id=entity_id,
        source_location=item.path,
        title="Structured-data claims require visible-content verification",
        observed=f"Markup declares {', '.join(claims)[:500]}; this audit cannot establish whether those claims match visible page content.",
        evidence_refs=[item.source_ref],
        recommendation="Have a human compare each claim with the supplied page and authoritative business or editorial evidence before implementation.",
        timestamp=timestamp,
        rule_version=VOCABULARY_VERSION,
        rule_reference_url="https://schema.org/",
        severity="info",
        confidence=1.0,
        rationale="M8.1 validates vocabulary and structural rules but does not establish truth or consistency with rendered page content.",
        acceptance_test="Verify each material property against visible page content and appropriate source evidence; otherwise leave it unverified.",
    )
    if "Article" in canonical_types:
        published = _date_value(_first_property_value(item.properties, "datePublished"))
        modified = _date_value(_first_property_value(item.properties, "dateModified"))
        if published is not None and modified is not None and modified < published:
            _add_finding(
                findings,
                rule_id="ARTICLE_DATE_ORDER_REVIEW",
                category="content_inconsistency",
                status="advisory",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title="Article modification date precedes publication date",
                observed="The supplied dateModified value is earlier than datePublished.",
                evidence_refs=[item.source_ref],
                recommendation="Have an editor verify the dates against publication history; do not infer or replace dates.",
                timestamp=timestamp,
                rule_version=VOCABULARY_VERSION,
                rule_reference_url="https://schema.org/dateModified",
                severity="warning",
                confidence=0.95,
                rationale="The two syntactically valid date values conflict in chronological order.",
                acceptance_test="Verify both dates against the source record and ensure dateModified is not earlier than datePublished.",
            )
        headline = _first_property_value(item.properties, "headline")
        if (
            page is not None
            and isinstance(headline, str)
            and page.page_title
            and headline.casefold() != page.page_title.casefold()
        ):
            _add_finding(
                findings,
                rule_id="ARTICLE_HEADLINE_PAGE_TITLE_DIFFERS",
                category="content_inconsistency",
                status="advisory",
                affected_url=item.page_url,
                entity_id=entity_id,
                source_location=item.path,
                title="Article headline differs from the supplied page title",
                observed="The structured headline and M2 page title differ; this may be intentional and is not proof of inaccurate markup.",
                evidence_refs=[item.source_ref, "page.page_title"],
                recommendation="Have an editor compare the headline with the visible article heading and title before changing either value.",
                timestamp=timestamp,
                rule_version=VOCABULARY_VERSION,
                rule_reference_url="https://schema.org/headline",
                severity="info",
                confidence=0.75,
                rationale="A title difference is a review signal, not an automatically confirmed content error.",
                acceptance_test="Compare the structured headline with the visible page title and article heading; record any accepted variation.",
            )


def _date_value(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(value), datetime.min.time())
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _valid_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and (port is None or 1 <= port <= 65535)
    )


def _validate_identifiers(
    entities: list[ParsedEntity],
    findings: dict[str, StructuredDataFinding],
) -> None:
    identifiers = {
        normalized
        for item in entities
        if item.identifier is not None
        if (normalized := _normalized_identifier(item.identifier, item.page_url))
        is not None
    }
    declarations: dict[str, list[ParsedEntity]] = {}
    for item in entities:
        if item.identifier is None:
            continue
        normalized = _normalized_identifier(item.identifier, item.page_url)
        if normalized is not None:
            declarations.setdefault(normalized, []).append(item)
    for identifier, declarations_for_id in declarations.items():
        signatures = {
            (
                tuple(item.types),
                json.dumps(item.properties, sort_keys=True, ensure_ascii=True),
            )
            for item in declarations_for_id
        }
        if len(signatures) > 1:
            _add_finding(
                findings,
                rule_id="ENTITY_IDENTIFIER_CONFLICT",
                category="vocabulary_warning",
                status="advisory",
                affected_url=declarations_for_id[0].page_url,
                title="Conflicting structured-data declarations share an identifier",
                observed=f"Multiple declarations for one identifier disagree: {identifier[:500]}.",
                evidence_refs=list(
                    dict.fromkeys(item.source_ref for item in declarations_for_id)
                )[:20],
                recommendation="Review whether the declarations describe the same entity before reconciling them.",
                timestamp=declarations_for_id[0].observed_at,
            )

    for item in entities:
        for reference in _entity_references(item.properties):
            normalized = _normalized_identifier(reference, item.page_url)
            if normalized not in identifiers:
                _add_finding(
                    findings,
                    rule_id="ENTITY_REFERENCE_UNRESOLVED",
                    category="vocabulary_warning",
                    status="advisory",
                    affected_url=item.page_url,
                    title="Structured-data entity reference is unresolved",
                    observed=f"Reference {reference[:500]} has no declaration in the supplied page set.",
                    evidence_refs=[item.source_ref],
                    recommendation="Confirm the referenced entity is intentionally external or provide its validated declaration.",
                    timestamp=item.observed_at,
                )


def _entity_references(value: Any, depth: int = 0) -> list[str]:
    if depth > 12:
        return []
    references: list[str] = []
    if isinstance(value, dict):
        if set(value).issubset({"@id", "@context"}) and isinstance(
            value.get("@id"), str
        ):
            references.append(value["@id"])
        else:
            for item in value.values():
                references.extend(_entity_references(item, depth + 1))
    elif isinstance(value, list):
        for item in value:
            references.extend(_entity_references(item, depth + 1))
    return references


def _normalized_identifier(value: str | None, page_url: str) -> str | None:
    if value is None:
        return None
    if value.startswith("_:"):
        return value
    try:
        return urljoin(page_url, value)
    except ValueError:
        return value


def _add_finding(
    findings: dict[str, StructuredDataFinding],
    *,
    rule_id: str,
    category: Literal[
        "syntax_error",
        "vocabulary_warning",
        "vocabulary_error",
        "google_feature",
        "google_required_property_missing",
        "google_recommended_property_missing",
        "google_feature_not_supported",
        "content_inconsistency",
        "content_verification_required",
        "not_assessed",
        "unavailable",
    ],
    status: Literal["confirmed", "advisory", "unavailable"],
    affected_url: str,
    title: str,
    observed: str,
    evidence_refs: list[str],
    recommendation: str,
    timestamp: datetime,
    entity_id: str | None = None,
    source_location: str | None = None,
    rule_version: str = "m8.1-local-1",
    rule_reference_url: str | None = None,
    severity: Literal["error", "warning", "info"] | None = None,
    confidence: float = 0.8,
    rationale: str | None = None,
    acceptance_test: str = "Review the cited evidence and rule definition before acting.",
) -> None:
    if len(findings) >= MAX_FINDINGS:
        return
    if len(findings) == MAX_FINDINGS - 1 and rule_id != "STRUCTURED_DATA_FINDING_LIMIT":
        rule_id = "STRUCTURED_DATA_FINDING_LIMIT"
        category = "unavailable"
        status = "unavailable"
        title = "Structured-data finding limit reached"
        observed = (
            f"The audit stopped adding findings at its {MAX_FINDINGS}-finding "
            "response limit; additional checks may not be represented."
        )
        recommendation = "Reduce the supplied markup scope and rerun the audit before relying on the findings."
    if not evidence_refs:
        evidence_refs = ["page.structured_data_markup"]
    material = "\0".join(
        (
            rule_id,
            affected_url,
            entity_id or "",
            source_location or "",
            title,
            observed,
            ",".join(evidence_refs),
            rule_version,
        )
    )
    finding_id = _stable_identifier("SD", material)
    if severity is None:
        if status == "confirmed":
            severity = "error"
        elif category in {
            "vocabulary_error",
            "google_required_property_missing",
            "syntax_error",
        }:
            severity = "warning"
        else:
            severity = "info"
    findings[finding_id] = StructuredDataFinding(
        finding_id=finding_id,
        rule_id=rule_id,
        rule_version=rule_version,
        rule_reference_url=rule_reference_url,
        category=category,
        status=status,
        affected_url=affected_url,
        entity_id=entity_id,
        source_location=source_location[:500] if source_location else None,
        title=title,
        observed=observed[:2000],
        rationale=(rationale or observed)[:1000],
        evidence_refs=evidence_refs[:20],
        recommendation=recommendation,
        severity=severity,
        confidence=confidence,
        acceptance_test=acceptance_test[:500],
        timestamp=timestamp,
        limitations=[
            "Deterministic M8.1 local snapshot; human review is required before changes."
        ],
    )


def _stable_identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode()).hexdigest()[:16]
    return f"{prefix}-{digest}"
