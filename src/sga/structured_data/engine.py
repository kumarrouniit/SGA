import hashlib
import json
import logging
import unicodedata
from datetime import UTC, date, datetime
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

from sga.advanced_content.schemas import AdvancedContentAuditResponse
from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.crawler.urls import canonicalize_url
from sga.onpage_audit.schemas import OnPageAuditResponse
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
    ClaimType,
    StructuredDataAuditResponse,
    StructuredDataClaimAssessment,
    StructuredDataClaimObservation,
    StructuredDataEntity,
    StructuredDataEvidenceSufficiency,
    StructuredDataFinding,
    StructuredDataUnavailableCheck,
    validate_related_audit_scope,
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
MAX_CLAIM_ASSESSMENTS = 5000
CLAIM_RULE_VERSION = "m8.2-visible-evidence.1"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
GOOGLE_POLICY_MAX_AGE_DAYS = 180
VOCABULARY_MAX_AGE_DAYS = 365


class StructuredDataEngine:
    """Analyze only bounded structured-data fragments in validated crawl evidence."""

    def __init__(self, *, current_date: date | None = None) -> None:
        self._current_date = current_date

    def analyze(
        self,
        crawl: CrawlResponse,
        *,
        onpage_evidence: OnPageAuditResponse | None = None,
        advanced_content_evidence: AdvancedContentAuditResponse | None = None,
    ) -> StructuredDataAuditResponse:
        if onpage_evidence is not None or advanced_content_evidence is not None:
            validate_related_audit_scope(
                crawl,
                onpage_evidence,
                advanced_content_evidence,
            )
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
        claim_assessments: list[StructuredDataClaimAssessment] = []
        claim_assessment_limit_reached = False
        conflicting_identifiers = _conflicting_identifier_declarations(parsed)
        declared_entities = {
            identifier: item
            for item in parsed
            if (identifier := _normalized_identifier(item.identifier, item.page_url))
            is not None
        }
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
            claim_assessment_limit_reached = (
                _validate_content_claims(
                    item,
                    findings,
                    item.observed_at,
                    entity_id=normalized.entity_id,
                    page=pages_by_url.get(item.page_url),
                    claim_assessments=claim_assessments,
                    conflicting_identifiers=conflicting_identifiers,
                    declared_entities=declared_entities,
                    onpage_evidence=onpage_evidence,
                    advanced_content_evidence=advanced_content_evidence,
                )
                or claim_assessment_limit_reached
            )
        _validate_identifiers(parsed, findings)
        if claim_assessment_limit_reached:
            _add_finding(
                findings,
                rule_id="STRUCTURED_DATA_CLAIM_ASSESSMENT_LIMIT",
                category="not_assessed",
                status="unavailable",
                affected_url=requested_url,
                title="Claim assessment response limit reached",
                observed=f"Property-level assessments are capped at {MAX_CLAIM_ASSESSMENTS}; some supplied claims are not represented.",
                evidence_refs=["page.structured_data_markup"],
                recommendation="Reduce markup scope and rerun the audit; do not infer the status of omitted claims.",
                timestamp=timestamp,
                rule_version=CLAIM_RULE_VERSION,
                severity="info",
                confidence=1.0,
                rationale="The bounded response limit prevents an oversized claim-assessment response.",
                acceptance_test="Confirm every required claim appears in claim_assessments before relying on the audit.",
            )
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
                            "content_fingerprint": page.content_fingerprint,
                            "metadata": {
                                "title": page.page_title,
                                "titles": page.title_declarations,
                                "canonical_url": (
                                    str(page.canonical_url)
                                    if page.canonical_url
                                    else None
                                ),
                                "canonical_declarations": page.canonical_declarations,
                            },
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
            claim_assessments=claim_assessments,
            findings=ordered_findings,
            unavailable_checks=unavailable_checks,
            summary=(
                f"Analyzed {len(crawl.pages)} page(s), normalized {len(entities)} "
                f"structured-data entity declaration(s), and recorded "
                f"{len(ordered_findings)} finding(s)."
            ),
        )


def _page_link_urls(page: PageEvidence) -> set[str]:
    return {
        identity
        for link in [*page.internal_links, *page.outbound_links]
        if (identity := _normalized_http_identity(str(link.url))) is not None
    } | {
        identity
        for identity in (
            _normalized_http_identity(str(page.final_url)),
            _normalized_http_identity(str(page.requested_url))
            if page.requested_url is not None
            else None,
            _normalized_http_identity(str(page.canonical_url))
            if page.canonical_url is not None
            else None,
        )
        if identity is not None
    }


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
                _google_policy_property_is_usable(policy, name, value)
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
            isinstance(entry, str)
            and entry.strip()
            and schema_term_name(name)
            in {
                "streetAddress",
                "addressLocality",
                "addressRegion",
                "postalCode",
                "addressCountry",
            }
            for name, entry in value.items()
        )
    return True


def _google_policy_property_is_usable(
    policy: GoogleFeaturePolicy,
    property_name: str,
    value: Any,
) -> bool:
    if policy.policy_id == "GOOGLE_LOCAL_BUSINESS" and property_name == "address":
        values = value if isinstance(value, list) else [value]
        for address in values:
            if not isinstance(address, dict):
                continue
            raw_types = address.get("@type")
            address_types = (
                [raw_types]
                if isinstance(raw_types, str)
                else raw_types
                if isinstance(raw_types, list)
                else []
            )
            if any(
                isinstance(raw_type, str)
                and (type_name := schema_term_name(raw_type)) is not None
                and is_subtype(type_name, "PostalAddress")
                for raw_type in address_types
            ) and _has_usable_property_value("address", address):
                return True
        return False
    return _has_usable_property_value(property_name, value)


def _validate_content_claims(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
    *,
    entity_id: str,
    page: PageEvidence | None,
    claim_assessments: list[StructuredDataClaimAssessment],
    conflicting_identifiers: dict[str, list[ParsedEntity]],
    declared_entities: dict[str, ParsedEntity],
    onpage_evidence: OnPageAuditResponse | None,
    advanced_content_evidence: AdvancedContentAuditResponse | None,
) -> bool:
    canonical_types = {
        name
        for raw_type in item.types
        if (name := schema_term_name(raw_type)) is not None and name in TYPE_REGISTRY
    }
    properties_by_type = {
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
            "mainEntityOfPage",
        },
        "WebPage": {
            "name",
            "headline",
            "description",
            "url",
            "mainEntity",
            "about",
            "isPartOf",
        },
        "BreadcrumbList": {"itemListElement"},
        "ListItem": {"name", "position", "item"},
        "FAQPage": {"mainEntity"},
        "Question": {"name", "text", "acceptedAnswer"},
        "Answer": {"text"},
        "HowTo": {"name", "description", "step", "tool", "supply", "totalTime"},
        "HowToStep": {"name", "text", "position", "url"},
        "AggregateRating": {
            "ratingValue",
            "reviewCount",
            "ratingCount",
            "bestRating",
            "worstRating",
        },
        "Rating": {"ratingValue", "bestRating", "worstRating"},
        "Review": {"reviewBody", "reviewRating", "author", "datePublished"},
        "PostalAddress": {
            "streetAddress",
            "addressLocality",
            "addressRegion",
            "postalCode",
            "addressCountry",
        },
        "ContactPoint": {"telephone", "email", "contactType"},
        "ImageObject": {"url", "contentUrl", "caption", "name"},
        "Country": {"name"},
    }
    expected_properties = {
        property_name
        for type_name in canonical_types
        for expected, properties in properties_by_type.items()
        if is_subtype(type_name, expected)
        for property_name in properties
    }
    entity_assessments: list[StructuredDataClaimAssessment] = []
    for index, raw_type in enumerate(item.types):
        if schema_term_name(raw_type) in {"Organization", "LocalBusiness", "Service"}:
            entity_assessments.append(
                _build_claim_assessment(
                    item,
                    entity_id,
                    page,
                    property_path=f"{item.path}/@type/{index}",
                    property_name="@type",
                    claim_type="other",
                    value=raw_type,
                    timestamp=timestamp,
                    onpage_evidence=onpage_evidence,
                    advanced_content_evidence=advanced_content_evidence,
                    declared_entities=declared_entities,
                )
            )
    if item.identifier is not None:
        normalized_identifier = _normalized_identifier(item.identifier, item.page_url)
        assessment = _build_claim_assessment(
            item,
            entity_id,
            page,
            property_path=f"{item.path}/@id",
            property_name="@id",
            claim_type="identity",
            value=item.identifier,
            timestamp=timestamp,
            conflicting_declarations=(
                conflicting_identifiers.get(normalized_identifier or "", [])
            ),
            onpage_evidence=onpage_evidence,
            advanced_content_evidence=advanced_content_evidence,
            declared_entities=declared_entities,
        )
        entity_assessments.append(assessment)

    if expected_properties:
        for raw_property, raw_value in item.properties.items():
            property_name = schema_term_name(raw_property)
            if property_name not in expected_properties:
                continue
            values = raw_value if isinstance(raw_value, list) else [raw_value]
            for index, value in enumerate(values):
                path = f"{item.path}/{raw_property}"
                if isinstance(raw_value, list):
                    path = f"{path}/{index}"
                assessment = _build_claim_assessment(
                    item,
                    entity_id,
                    page,
                    property_path=path,
                    property_name=property_name,
                    claim_type=_claim_type(property_name, canonical_types),
                    value=value,
                    timestamp=timestamp,
                    onpage_evidence=onpage_evidence,
                    advanced_content_evidence=advanced_content_evidence,
                    declared_entities=declared_entities,
                )
                entity_assessments.append(assessment)
    remaining = max(0, MAX_CLAIM_ASSESSMENTS - len(claim_assessments))
    truncated_assessments = len(entity_assessments) > remaining
    claim_assessments.extend(entity_assessments[:remaining])
    entity_assessments = entity_assessments[:remaining]

    needs_review = [
        claim for claim in entity_assessments if claim.status != "supported"
    ]
    for claim in entity_assessments:
        if claim.status == "conflicting_evidence":
            _add_finding(
                findings,
                rule_id="STRUCTURED_DATA_VISIBLE_CLAIM_CONFLICT",
                category="content_inconsistency",
                status="advisory",
                affected_url=claim.source_page_url,
                entity_id=claim.entity_id,
                source_location=claim.property_path,
                title="Structured-data claim has conflicting observations",
                observed=f"Claim {claim.property_path} has contradictory supplied observations; inspect its claim assessment.",
                evidence_refs=claim.evidence_refs,
                recommendation=claim.recommendation,
                timestamp=claim.timestamp,
                rule_version=claim.rule_version,
                severity="warning",
                confidence=0.9,
                rationale="The cited page metadata or structured declarations explicitly disagree; no automatic correction is made.",
                acceptance_test=claim.acceptance_test,
            )
    if needs_review:
        _add_finding(
            findings,
            rule_id="STRUCTURED_CONTENT_CLAIMS_REQUIRE_VISIBLE_CONTENT_REVIEW",
            category="content_verification_required",
            status="advisory",
            affected_url=item.page_url,
            entity_id=entity_id,
            source_location=item.path,
            title="Structured-data claims need content or source review",
            observed=(
                f"{len(needs_review)} of {len(entity_assessments)} assessed claim(s) "
                "are unverified or have conflicting supplied observations; see the "
                "property-level claim assessments."
            ),
            evidence_refs=list(
                dict.fromkeys(
                    reference
                    for claim in needs_review
                    for reference in claim.evidence_refs
                )
            )[:20],
            recommendation="Have a human compare each listed claim with visible content and authoritative evidence; unavailable evidence is not a reason to delete markup.",
            timestamp=timestamp,
            rule_version=CLAIM_RULE_VERSION,
            rule_reference_url="https://schema.org/",
            severity="info",
            confidence=1.0,
            rationale="M2 evidence is bounded and caller-supplied; matching observations establish consistency with that evidence, not independent factual truth.",
            acceptance_test="Review each claim's status, source references, sufficiency and limitations; resolve conflicts or retain an explicit unverified state.",
        )
    if any(is_subtype(type_name, "Article") for type_name in canonical_types):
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
    return truncated_assessments


def _claim_type(property_name: str, entity_types: set[str]) -> ClaimType:
    if property_name in {"@id", "identifier"}:
        return "identity"
    if property_name in {"url", "mainEntityOfPage"}:
        if property_name == "url" and any(
            is_subtype(type_name, "ImageObject") for type_name in entity_types
        ):
            return "image"
        return "url"
    if property_name in {"logo", "image"}:
        return "image"
    if property_name == "sameAs":
        return "social_profile"
    if property_name in {"address", "geo"}:
        return "address"
    if property_name in {"telephone", "email", "contactPoint"}:
        return "contact"
    if property_name in {"datePublished", "dateModified"}:
        return "date"
    if property_name == "item":
        return "url"
    if property_name in {"itemListElement", "position"}:
        return "navigation"
    if property_name == "name":
        if any(is_subtype(type_name, "Question") for type_name in entity_types):
            return "question"
        if any(is_subtype(type_name, "ListItem") for type_name in entity_types):
            return "navigation"
        return "text"
    if property_name == "acceptedAnswer":
        return "answer"
    if property_name in {"step", "tool", "supply", "totalTime"}:
        return "instruction"
    if property_name == "text":
        if any(is_subtype(type_name, "HowToStep") for type_name in entity_types):
            return "instruction"
        if any(is_subtype(type_name, "Question") for type_name in entity_types):
            return "question"
        return "answer"
    if property_name in {
        "ratingValue",
        "reviewCount",
        "ratingCount",
        "bestRating",
        "worstRating",
        "reviewRating",
    }:
        return "rating"
    if property_name in {"reviewBody"}:
        return "review"
    if property_name in {"author", "publisher", "provider", "about", "isPartOf"}:
        return "relationship"
    if property_name in {"description", "headline", "serviceType"}:
        return "text"
    return "other"


def _build_claim_assessment(
    item: ParsedEntity,
    entity_id: str,
    page: PageEvidence | None,
    *,
    property_path: str,
    property_name: str,
    claim_type: ClaimType,
    value: Any,
    timestamp: datetime,
    conflicting_declarations: list[ParsedEntity] | None = None,
    onpage_evidence: OnPageAuditResponse | None = None,
    advanced_content_evidence: AdvancedContentAuditResponse | None = None,
    declared_entities: dict[str, ParsedEntity] | None = None,
) -> StructuredDataClaimAssessment:
    evidence_refs = [item.source_ref]
    supporting: list[StructuredDataClaimObservation] = []
    contradictory: list[StructuredDataClaimObservation] = []
    status: Literal[
        "supported",
        "conflicting_evidence",
        "review_required",
        "not_assessed",
    ] = "not_assessed"
    sufficiency: Literal["sufficient", "partial", "unavailable"] = "unavailable"
    reason = "No relevant source observation was supplied."
    if page is not None:
        evidence_refs.extend(
            _claim_evidence_refs(
                page,
                claim_type=claim_type,
                property_name=property_name,
            )
        )
        if isinstance(value, dict):
            reference = value.get("@id")
            if isinstance(reference, str) and property_name in {
                "mainEntityOfPage",
                "isPartOf",
                "about",
                "publisher",
                "provider",
                "author",
                "item",
            }:
                normalized_reference = _normalized_http_identity(reference)
                normalized_entity_reference = _normalized_identifier(
                    reference,
                    item.page_url,
                )
                target_entity = (declared_entities or {}).get(
                    normalized_entity_reference or ""
                )
                if property_name == "mainEntityOfPage" and _matches_page_identity(
                    reference, page
                ):
                    supporting.append(
                        _claim_observation(
                            "page_identity",
                            "page.final_url",
                            str(page.final_url),
                            page.fetched_at,
                        )
                    )
                    status = "supported"
                    sufficiency = "sufficient"
                    reason = "The declared page relationship matches the supplied page identity."
                elif target_entity is not None:
                    supporting.append(
                        _claim_observation(
                            "local_structured_entity_declaration",
                            target_entity.source_ref,
                            json.dumps(
                                {
                                    "types": target_entity.types,
                                    "identifier": target_entity.identifier,
                                },
                                ensure_ascii=True,
                                sort_keys=True,
                            ),
                            target_entity.observed_at,
                        )
                    )
                    status = "review_required"
                    sufficiency = "partial"
                    reason = "The reference resolves to a declaration in supplied markup, but the business or editorial relationship still requires human verification."
                elif property_name == "item" and (
                    _matches_page_identity(reference, page)
                    or normalized_reference in _page_link_urls(page)
                ):
                    supporting.append(
                        _claim_observation(
                            "page_navigation_link",
                            "page.internal_links",
                            reference,
                            page.fetched_at,
                        )
                    )
                    status = "review_required"
                    sufficiency = "partial"
                    reason = "The destination is present in the supplied page identity or links, but the audit cannot bind it to a rendered breadcrumb."
                else:
                    status = "not_assessed"
                    sufficiency = "partial"
                    reason = "The entity reference is preserved as a relationship and is not flattened or fetched."
            else:
                status = "not_assessed"
                sufficiency = "partial"
                reason = "The structured value is a nested entity or compound claim; this check does not flatten it into unsupported text."
        elif isinstance(value, list):
            status = "not_assessed"
            sufficiency = "partial"
            reason = "The structured list is preserved as a compound value; nested claims are assessed only when separately normalized as entities."
        elif property_name in {
            "ratingValue",
            "reviewCount",
            "ratingCount",
            "bestRating",
            "worstRating",
            "reviewRating",
            "reviewBody",
        }:
            status = "review_required"
            sufficiency = "partial" if page.main_content_available else "unavailable"
            reason = "Ratings and review claims require reliable supporting evidence beyond a matching page string."
        elif property_name == "@type":
            status = (
                "review_required"
                if page.main_content_available or page.page_title or page.headings
                else "not_assessed"
            )
            sufficiency = "partial" if status == "review_required" else "unavailable"
            reason = "M2 page text does not independently establish the declared business or service type or location."
        else:
            if claim_type == "navigation":
                observations = _matching_page_observations(
                    page,
                    claim_type=claim_type,
                    property_name=property_name,
                    value=value,
                )
                supporting.extend(observations)
                if observations or page.link_evidence_available:
                    status = "review_required"
                    sufficiency = "partial"
                    reason = "Navigation evidence is available but cannot establish that this item is a visible breadcrumb or occupies the declared position."
                else:
                    status = "not_assessed"
                    sufficiency = "unavailable"
                    reason = "M2 navigation-link evidence is unavailable, so breadcrumb visibility and order were not assessed."
                observations = []
            else:
                observations = _matching_page_observations(
                    page,
                    claim_type=claim_type,
                    property_name=property_name,
                    value=value,
                )
                supporting.extend(observations)
                date_conflict = _article_date_conflict(item, property_name)
                conflict_observations = _metadata_conflicts(
                    page,
                    property_name=property_name,
                    value=value,
                )
                if property_name == "item" and observations:
                    status = "review_required"
                    sufficiency = "partial"
                    reason = "The destination appears in page navigation evidence, but the supplied data cannot establish that this link is the breadcrumb's rendered destination."
                elif date_conflict is not None:
                    contradictory.append(
                        _claim_observation(
                            "structured_date_relationship",
                            item.source_ref,
                            date_conflict,
                            item.observed_at,
                        )
                    )
                    status = "conflicting_evidence"
                    sufficiency = "partial"
                    reason = "The declared publication and modification dates contradict each other."
                elif conflict_observations:
                    contradictory.extend(conflict_observations)
                    status = (
                        "conflicting_evidence"
                        if not observations
                        else "review_required"
                    )
                    sufficiency = "partial"
                    reason = "Explicit page metadata declarations disagree; the claim cannot be resolved automatically."
                elif observations:
                    status = "supported"
                    sufficiency = "sufficient"
                    reason = "The claim has a direct matching observation in the supplied M2 page evidence; this is consistency, not independent factual verification."
                elif _has_relevant_page_evidence(
                    page,
                    claim_type=claim_type,
                    property_name=property_name,
                ):
                    status = "review_required"
                    sufficiency = "partial"
                    reason = "Relevant bounded page evidence exists, but the claim was not directly observed; absence from an excerpt is not proof of contradiction."
                else:
                    status = "not_assessed"
                    sufficiency = "unavailable"
                    reason = "The supplied page evidence does not contain a usable source for this claim."
    else:
        reason = "The structured-data source page is not present in the supplied page evidence."

    if conflicting_declarations:
        contradictory.extend(
            _claim_observation(
                "conflicting_entity_declaration",
                declaration.source_ref,
                json.dumps(
                    {
                        "types": declaration.types,
                        "properties": declaration.properties,
                    },
                    ensure_ascii=True,
                    sort_keys=True,
                ),
                declaration.observed_at,
            )
            for declaration in conflicting_declarations
        )
        status = "conflicting_evidence"
        sufficiency = "partial"
        reason = "Multiple declarations for this entity identifier disagree in type or properties."

    evidence_refs.extend(
        observation.source_ref for observation in [*supporting, *contradictory]
    )
    related_module_refs = _matching_related_module_refs(
        item.page_url,
        value,
        claim_type=claim_type,
        onpage_evidence=onpage_evidence,
        advanced_content_evidence=advanced_content_evidence,
    )
    material = "\0".join(
        (
            entity_id,
            item.page_url,
            property_path,
            json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
            ",".join(evidence_refs),
            status,
            CLAIM_RULE_VERSION,
        )
    )
    if not supporting and item.source_ref:
        evidence_refs.insert(0, item.source_ref)
    limitations = [
        "Caller-supplied bounded M2 observations are not independent verification.",
        reason[:500],
    ]
    if page is not None and page.structured_data_markup_truncated:
        limitations.append(
            "The page's bounded structured-markup capture was truncated."
        )
    if page is not None and len(page.main_text) >= 20_000:
        limitations.append(
            "The extracted visible-text field reached its 20,000-character bound."
        )
    if related_module_refs:
        limitations.append(
            "M4A/M6 references are caller-supplied derived analysis and do not independently verify this claim."
        )
    if claim_type in {"rating", "review"} and any(
        reference.startswith("M6:trust:") for reference in related_module_refs
    ):
        limitations.append(
            "M6 trust-evidence identifiers are related review references, not rating or review verification."
        )
    return StructuredDataClaimAssessment(
        claim_id=_stable_identifier("SDCLAIM", material),
        rule_id="STRUCTURED_DATA_VISIBLE_CLAIM_CHECK",
        rule_version=CLAIM_RULE_VERSION,
        source_page_url=item.page_url,
        entity_id=entity_id,
        property_path=property_path[:500],
        claim_type=claim_type,  # validated by the strict output schema
        claim_value=value,
        status=status,
        evidence_sufficiency=sufficiency,
        evidence_refs=list(dict.fromkeys(evidence_refs))[:20],
        related_module_refs=related_module_refs,
        supporting_observations=supporting[:20],
        contradictory_observations=contradictory[:20],
        limitations=limitations[:10],
        recommendation=(
            "Have a human compare this claim with visible content and suitable authoritative evidence; do not remove it solely because evidence is missing."
        ),
        acceptance_test=(
            "Confirm the cited source and timestamp, resolve any explicit conflict, and record human approval or leave the claim unverified."
        ),
        timestamp=timestamp,
    )


def _claim_evidence_refs(
    page: PageEvidence,
    *,
    claim_type: ClaimType,
    property_name: str,
) -> list[str]:
    refs: list[str] = []
    if claim_type == "navigation":
        if page.link_evidence_available:
            if page.internal_links:
                refs.append("page.internal_links")
            if page.outbound_links:
                refs.append("page.outbound_links")
    elif claim_type in {"url", "image", "social_profile"}:
        if claim_type == "image":
            if page.images:
                refs.append("page.images")
        elif claim_type == "social_profile":
            if page.link_evidence_available and page.outbound_links:
                refs.append("page.outbound_links")
        elif property_name in {"mainEntityOfPage", "item", "url"}:
            refs.append("page.final_url")
            if page.requested_url is not None:
                refs.append("page.requested_url")
            if page.canonical_url is not None:
                refs.append("page.canonical_url")
            if page.link_evidence_available:
                if page.internal_links:
                    refs.append("page.internal_links")
                if page.outbound_links:
                    refs.append("page.outbound_links")
        if (
            property_name == "url"
            and page.metadata_declarations_available
            and page.canonical_declarations
        ):
            refs.append("page.canonical_declarations")
    else:
        if page.main_content_available and page.main_text:
            refs.append("page.main_text")
        if property_name in {"name", "headline"}:
            if page.page_title:
                refs.append("page.page_title")
            if page.metadata_declarations_available and page.title_declarations:
                refs.append("page.title_declarations")
        if page.headings:
            refs.append("page.headings")
        if page.meta_description:
            refs.append("page.meta_description")
        if page.content_blocks_available and page.content_blocks:
            refs.append("page.content_blocks")
        if page.link_evidence_available:
            if page.internal_links:
                refs.append("page.internal_links")
            if page.outbound_links:
                refs.append("page.outbound_links")
    return refs


def _claim_observation(
    source: str,
    source_ref: str,
    value: str,
    observed_at: datetime,
) -> StructuredDataClaimObservation:
    return StructuredDataClaimObservation(
        source=source,
        source_ref=source_ref,
        observed_value=value[:1000],
        observed_at=observed_at,
    )


def _matching_page_observations(
    page: PageEvidence,
    *,
    claim_type: str,
    property_name: str,
    value: Any,
) -> list[StructuredDataClaimObservation]:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return []
    claim = str(value)
    if not claim.strip():
        return []
    if claim_type == "navigation":
        if property_name != "name" or not page.link_evidence_available:
            return []
        expected_text = _normalize_claim_text(claim)
        return [
            _claim_observation(
                f"page.internal_links[{index}].anchor_text",
                "page.internal_links",
                link.anchor_text,
                page.fetched_at,
            )
            for index, link in enumerate(page.internal_links)
            if expected_text in _normalize_claim_text(link.anchor_text)
        ] + [
            _claim_observation(
                f"page.outbound_links[{index}].anchor_text",
                "page.outbound_links",
                link.anchor_text,
                page.fetched_at,
            )
            for index, link in enumerate(page.outbound_links)
            if expected_text in _normalize_claim_text(link.anchor_text)
        ]
    candidates: list[tuple[str, str]] = []
    if claim_type in {"url", "image", "social_profile"}:
        if property_name in {"mainEntityOfPage", "item"}:
            for label, url in (
                ("page.final_url", str(page.final_url)),
                ("page.requested_url", str(page.requested_url or "")),
                ("page.canonical_url", str(page.canonical_url or "")),
            ):
                if url:
                    candidates.append((label, url))
            if property_name == "item":
                candidates.extend(
                    ("page.internal_links", str(link.url))
                    for link in page.internal_links
                )
                candidates.extend(
                    ("page.outbound_links", str(link.url))
                    for link in page.outbound_links
                )
        elif claim_type == "image":
            candidates.extend(("page.images", str(image.url)) for image in page.images)
        elif claim_type == "social_profile":
            candidates.extend(
                ("page.outbound_links", str(link.url)) for link in page.outbound_links
            )
        else:
            if page.canonical_url is not None:
                candidates.append(("page.canonical_url", str(page.canonical_url)))
            if property_name == "url" and page.metadata_declarations_available:
                candidates.extend(
                    ("page.canonical_declarations", declaration)
                    for declaration in page.canonical_declarations
                )
            candidates.extend(
                ("page.internal_links", str(link.url)) for link in page.internal_links
            )
            candidates.extend(
                ("page.outbound_links", str(link.url)) for link in page.outbound_links
            )
        normalize = _normalized_http_identity
        expected = normalize(claim)
        return [
            _claim_observation(source, source, observed, page.fetched_at)
            for source, observed in candidates
            if expected is not None and normalize(observed) == expected
        ]

    if claim_type == "identity":
        return []
    candidates.extend(
        [
            ("page.page_title", page.page_title or ""),
            ("page.meta_description", page.meta_description or ""),
            ("page.main_text", page.main_text),
        ]
    )
    if property_name in {"headline", "name"} and page.metadata_declarations_available:
        candidates.extend(
            ("page.title_declarations", declaration)
            for declaration in page.title_declarations
        )
    candidates.extend(
        (f"page.headings[{index}]", heading)
        for index, heading in enumerate(page.headings)
    )
    candidates.extend(
        (f"page.content_blocks[{index}].excerpt", block.excerpt)
        for index, block in enumerate(page.content_blocks)
    )
    candidates.extend(
        (f"page.internal_links[{index}].anchor_text", link.anchor_text)
        for index, link in enumerate(page.internal_links)
    )
    candidates.extend(
        (f"page.outbound_links[{index}].anchor_text", link.anchor_text)
        for index, link in enumerate(page.outbound_links)
    )
    expected_text = _normalize_claim_text(claim, digits_only=claim_type == "contact")
    if not expected_text:
        return []
    matches: list[StructuredDataClaimObservation] = []
    seen: set[tuple[str, str]] = set()
    for source, observed in candidates:
        normalized = _normalize_claim_text(
            observed,
            digits_only=claim_type == "contact",
        )
        if expected_text not in normalized:
            continue
        key = (source, observed)
        if key not in seen:
            seen.add(key)
            observed_excerpt = _matching_excerpt(
                observed,
                claim,
                digits_only=claim_type == "contact",
            )
            matches.append(
                _claim_observation(
                    source,
                    source,
                    observed_excerpt,
                    page.fetched_at,
                )
            )
        if len(matches) >= 20:
            break
    return matches


def _matching_excerpt(
    observed: str,
    claim: str,
    *,
    digits_only: bool,
) -> str:
    if digits_only:
        return claim
    position = observed.casefold().find(claim.casefold())
    if position < 0:
        return observed[:1000]
    start = max(0, position - 200)
    end = min(len(observed), position + len(claim) + 200)
    excerpt = observed[start:end]
    return f"...{excerpt}" if start else excerpt


def _matching_related_module_refs(
    page_url: str,
    value: Any,
    *,
    claim_type: ClaimType,
    onpage_evidence: OnPageAuditResponse | None,
    advanced_content_evidence: AdvancedContentAuditResponse | None,
) -> list[str]:
    refs: list[str] = []
    expected = (
        _normalize_claim_text(str(value))
        if isinstance(value, (str, int, float)) and not isinstance(value, bool)
        else ""
    )
    if onpage_evidence is not None:
        for finding in onpage_evidence.findings:
            if _normalized_http_identity(
                finding.affected_url
            ) != _normalized_http_identity(page_url):
                continue
            for evidence in finding.evidence:
                if expected and expected in _normalize_claim_text(evidence.observed):
                    refs.append(f"M4A:{finding.finding_id}:{evidence.source}")
    if advanced_content_evidence is not None:
        for finding in advanced_content_evidence.findings:
            if _normalized_http_identity(
                finding.affected_url
            ) != _normalized_http_identity(page_url):
                continue
            for evidence in finding.evidence:
                if expected and expected in _normalize_claim_text(evidence.observed):
                    refs.append(f"M6:{finding.finding_id}:{evidence.reference}")
        if claim_type in {"rating", "review"}:
            for assessment in advanced_content_evidence.trust_assessments:
                if _normalized_http_identity(
                    assessment.url
                ) == _normalized_http_identity(page_url):
                    refs.extend(f"M6:trust:{item}" for item in assessment.evidence_ids)
    return list(dict.fromkeys(refs))[:20]


def _metadata_conflicts(
    page: PageEvidence,
    *,
    property_name: str,
    value: Any,
) -> list[StructuredDataClaimObservation]:
    if not page.metadata_declarations_available or not isinstance(value, str):
        return []
    if property_name in {"headline", "name"}:
        declarations = page.title_declarations
        source = "page.title_declarations"
    elif property_name == "url":
        declarations = page.canonical_declarations
        source = "page.canonical_declarations"
    else:
        return []
    distinct = {_normalize_claim_text(entry) for entry in declarations if entry.strip()}
    if len(distinct) < 2:
        return []
    expected = _normalize_claim_text(value)
    return [
        _claim_observation(
            "conflicting_metadata_declaration",
            f"{source}[{index}]",
            declaration,
            page.fetched_at,
        )
        for index, declaration in enumerate(declarations)
        if declaration.strip() and _normalize_claim_text(declaration) != expected
    ][:20]


def _article_date_conflict(item: ParsedEntity, property_name: str) -> str | None:
    if property_name not in {"datePublished", "dateModified"}:
        return None
    published = _date_value(_first_property_value(item.properties, "datePublished"))
    modified = _date_value(_first_property_value(item.properties, "dateModified"))
    if published is None or modified is None or modified >= published:
        return None
    return (
        f"dateModified={modified.isoformat()} precedes "
        f"datePublished={published.isoformat()}"
    )


def _has_relevant_page_evidence(
    page: PageEvidence,
    *,
    claim_type: str,
    property_name: str,
) -> bool:
    if claim_type == "navigation":
        return page.link_evidence_available
    if property_name == "item" and not page.link_evidence_available:
        return False
    if claim_type in {"url", "image", "social_profile"}:
        return bool(
            claim_type == "url"
            or page.canonical_url is not None
            or (property_name != "item" and page.internal_links)
            or (property_name != "item" and page.outbound_links)
            or (claim_type == "image" and page.images)
        )
    if claim_type == "identity":
        return False
    return bool(
        page.main_content_available
        or page.page_title
        or page.headings
        or page.meta_description
        or page.content_blocks
    )


def _normalize_claim_text(value: str, *, digits_only: bool = False) -> str:
    normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if digits_only:
        return "".join(character for character in normalized if character.isalnum())
    return normalized


def _normalized_http_identity(value: str) -> str | None:
    if not _valid_http_url(value):
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if (parsed.scheme.lower(), port) in {("http", 80), ("https", 443)}:
        port = None
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit(
        (
            parsed.scheme.lower(),
            netloc,
            parsed.path or "/",
            parsed.query,
            "",
        )
    )


def _matches_page_identity(reference: str, page: PageEvidence) -> bool:
    normalized = _normalized_http_identity(reference)
    page_identities = {
        _normalized_http_identity(str(value))
        for value in (page.final_url, page.requested_url, page.canonical_url)
        if value is not None
    }
    return normalized is not None and normalized in page_identities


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


def _conflicting_identifier_declarations(
    entities: list[ParsedEntity],
) -> dict[str, list[ParsedEntity]]:
    declarations: dict[str, list[ParsedEntity]] = {}
    for item in entities:
        identifier = _normalized_identifier(item.identifier, item.page_url)
        if identifier is not None:
            declarations.setdefault(identifier, []).append(item)
    return {
        identifier: group
        for identifier, group in declarations.items()
        if len(
            {
                (
                    tuple(item.types),
                    json.dumps(item.properties, sort_keys=True, ensure_ascii=True),
                )
                for item in group
            }
        )
        > 1
    }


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
            if normalized is None or normalized in identifiers:
                continue
            target_base = _normalized_http_identity(normalized)
            source_base = _normalized_http_identity(item.page_url)
            try:
                has_fragment = bool(urlsplit(normalized).fragment)
            except ValueError:
                has_fragment = False
            if target_base == source_base and has_fragment:
                _add_finding(
                    findings,
                    rule_id="ENTITY_REFERENCE_UNRESOLVED",
                    category="vocabulary_warning",
                    status="advisory",
                    affected_url=item.page_url,
                    title="Structured-data entity reference is unresolved",
                    observed=f"Same-page fragment reference {reference[:500]} has no declaration in the supplied page evidence.",
                    evidence_refs=[item.source_ref],
                    recommendation="Confirm the same-page fragment target exists in the supplied markup; external or cross-page entity references are not required to resolve in this audit.",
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
