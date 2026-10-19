import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from sga.crawler.errors import UrlRejected
from sga.crawler.schemas import CrawlResponse
from sga.crawler.urls import canonicalize_url
from sga.structured_data.extractor import (
    ParsedEntity,
    extract_structured_entities,
)
from sga.structured_data.schemas import (
    StructuredDataAuditResponse,
    StructuredDataEntity,
    StructuredDataEvidenceSufficiency,
    StructuredDataFinding,
    StructuredDataUnavailableCheck,
)

logger = logging.getLogger(__name__)
SUPPORTED_PROPERTY_SHAPES: dict[str, dict[str, str]] = {
    "Article": {
        "headline": "text",
        "name": "text",
        "datePublished": "text",
        "dateModified": "text",
        "author": "entity",
        "publisher": "entity",
        "url": "url",
    },
    "BreadcrumbList": {"itemListElement": "entity"},
    "LocalBusiness": {
        "name": "text",
        "url": "url",
        "telephone": "text",
        "email": "text",
        "address": "entity",
        "openingHours": "text",
        "sameAs": "url_list",
    },
    "Offer": {"price": "text", "priceCurrency": "text", "url": "url"},
    "Organization": {
        "name": "text",
        "url": "url",
        "telephone": "text",
        "email": "text",
        "sameAs": "url_list",
    },
    "Person": {"name": "text", "url": "url", "sameAs": "url_list"},
    "PostalAddress": {
        "streetAddress": "text",
        "addressLocality": "text",
        "addressRegion": "text",
        "postalCode": "text",
        "addressCountry": "text",
    },
    "Product": {"name": "text", "description": "text", "sku": "text", "url": "url"},
    "Service": {
        "name": "text",
        "serviceType": "text",
        "provider": "entity",
        "areaServed": "entity",
        "url": "url",
    },
    "WebPage": {"name": "text", "url": "url", "mainEntity": "entity"},
    "WebSite": {"name": "text", "url": "url", "publisher": "entity"},
}
SUPPORTED_VOCABULARY_VERSION = "schema.org-m8-foundation-1"
MAX_FINDINGS = 5000
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class StructuredDataEngine:
    """Analyze only bounded structured-data fragments in validated crawl evidence."""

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
            (
                page.fetched_at
                for page in crawl.pages
            ),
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

        for item in parsed:
            _validate_entity(item, findings, item.observed_at)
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
            if page.structured_data_extraction_available
            and page.structured_data_markup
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
            _add_finding(
                findings,
                rule_id="GOOGLE_FEATURE_ELIGIBILITY_NOT_ASSESSED",
                category="google_feature",
                status="unavailable",
                affected_url=page_url,
                title="Google feature eligibility not assessed",
                observed="M8.0 does not implement feature-specific Google rich-result eligibility checks.",
                evidence_refs=(
                    [
                        block.source_ref
                        for block in page.structured_data_markup[:20]
                    ]
                    or ["page.structured_data_extraction_available"]
                ),
                recommendation="Review current official feature-specific requirements separately; no eligibility or display claim is made.",
                timestamp=page.fetched_at,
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
                    page.structured_data_extraction_available
                    for page in crawl.pages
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
        property_evidence_refs={
            key: [item.source_ref] for key in item.properties
        },
    )


def _validate_entity(
    item: ParsedEntity,
    findings: dict[str, StructuredDataFinding],
    timestamp: datetime,
) -> None:
    if not item.schema_context_supported:
        return
    known_types = [type_name.rsplit("/", 1)[-1].rsplit(":", 1)[-1] for type_name in item.types]
    mapped_types = [
        type_name for type_name in known_types if type_name in SUPPORTED_PROPERTY_SHAPES
    ]
    if not mapped_types:
        _add_finding(
            findings,
            rule_id="SCHEMA_TYPE_MAPPING_UNAVAILABLE",
            category="unavailable",
            status="unavailable",
            affected_url=item.page_url,
            title="Schema.org type mapping unavailable",
            observed=f"No M8.0 validation mapping is available for type(s): {', '.join(known_types)[:500]}.",
            evidence_refs=[item.source_ref],
            recommendation="Validate the type against the current Schema.org vocabulary; unsupported types are not treated as invalid.",
            timestamp=timestamp,
        )
        return
    unsupported_types = [
        type_name for type_name in known_types if type_name not in SUPPORTED_PROPERTY_SHAPES
    ]
    if unsupported_types:
        _add_finding(
            findings,
            rule_id="SCHEMA_TYPE_MAPPING_UNAVAILABLE",
            category="unavailable",
            status="unavailable",
            affected_url=item.page_url,
            title="One or more Schema.org type mappings are unavailable",
            observed=f"M8.0 has no local validation mapping for: {', '.join(unsupported_types)[:500]}.",
            evidence_refs=[item.source_ref],
            recommendation="Review unmapped types against the current Schema.org vocabulary; they are not presumed invalid.",
            timestamp=timestamp,
        )

    for type_name in mapped_types:
        shape_map = SUPPORTED_PROPERTY_SHAPES[type_name]
        for property_name, expected_shape in shape_map.items():
            if property_name not in item.properties:
                continue
            value = item.properties[property_name]
            values = value if isinstance(value, list) else [value]
            if not all(_matches_shape(value_item, expected_shape, item.page_url) for value_item in values):
                _add_finding(
                    findings,
                    rule_id="PROPERTY_VALUE_SHAPE_MISMATCH",
                    category="vocabulary_warning",
                    status="advisory",
                    affected_url=item.page_url,
                    title="Structured-data property value needs review",
                    observed=(
                        f"{type_name}.{property_name} does not match the limited "
                        f"M8.0 expected {expected_shape} value shape."
                    ),
                    evidence_refs=[item.source_ref],
                    recommendation="Review the property value against the current Schema.org definition; this subset is not a complete vocabulary validator.",
                    timestamp=timestamp,
                )
        if type_name == "WebPage" and "url" in item.properties:
            values = item.properties["url"]
            for value in values if isinstance(values, list) else [values]:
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
                        title="WebPage URL differs from observed page URL",
                        observed="The structured WebPage URL does not match the M2 page identity.",
                        evidence_refs=[item.source_ref, "page.final_url"],
                        recommendation="Confirm canonical page identity before changing structured data.",
                        timestamp=timestamp,
                    )


def _matches_shape(value: Any, shape: str, page_url: str) -> bool:
    if shape == "text":
        return isinstance(value, str)
    if shape == "url":
        if not isinstance(value, str):
            return False
        try:
            return _valid_http_url(urljoin(page_url, value))
        except ValueError:
            return False
    if shape == "url_list":
        if not isinstance(value, str):
            return False
        try:
            return _valid_http_url(urljoin(page_url, value))
        except ValueError:
            return False
    if shape == "entity":
        return isinstance(value, (dict, str))
    return True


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
        if (normalized := _normalized_identifier(item.identifier, item.page_url)) is not None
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
        if set(value).issubset({"@id", "@context"}) and isinstance(value.get("@id"), str):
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
        "google_feature",
        "content_inconsistency",
        "unavailable",
    ],
    status: Literal["confirmed", "advisory", "unavailable"],
    affected_url: str,
    title: str,
    observed: str,
    evidence_refs: list[str],
    recommendation: str,
    timestamp: datetime,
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
            title,
            observed,
            ",".join(evidence_refs),
        )
    )
    finding_id = _stable_identifier("SD", material)
    findings[finding_id] = StructuredDataFinding(
        finding_id=finding_id,
        rule_id=rule_id,
        category=category,
        status=status,
        affected_url=affected_url,
        title=title,
        observed=observed[:2000],
        evidence_refs=evidence_refs[:20],
        recommendation=recommendation,
        timestamp=timestamp,
        limitations=[
            "Deterministic M8.0 foundation; human review is required before changes."
        ],
    )


def _stable_identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode()).hexdigest()[:16]
    return f"{prefix}-{digest}"
