"""Versioned offline Schema.org vocabulary subset.

This registry is intentionally incomplete. Unknown Schema.org terms and terms
from extension vocabularies are never treated as invalid solely because they
are absent here.
"""

import re
from dataclasses import dataclass
from datetime import date

SCHEMA_ORG_NAMESPACES = ("https://schema.org/", "http://schema.org/")
SCHEMA_ORG_RELEASE_VERSION = "V30.1"
VOCABULARY_VERSION = "schema.org-v30.1-supported-subset.3"
VOCABULARY_REVIEWED_AT = date(2026, 10, 19)
SCHEMA_ORG_RELEASES_URL = "https://schema.org/docs/releases.html"
SCHEMA_ORG_CURRENT_DATA_URL = (
    "https://schema.org/version/latest/schemaorg-current-https.jsonld"
)
_SCHEMA_TERM = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")

# The current Schema.org term page explicitly marks this property superseded.
DEPRECATED_TERMS: dict[str, str] = {"employees": "employee"}
DEPRECATED_TYPES: dict[str, str] = {}


@dataclass(frozen=True)
class TypeDefinition:
    parents: tuple[str, ...] = ()


@dataclass(frozen=True)
class PropertyDefinition:
    domains: tuple[str, ...]
    ranges: tuple[str, ...]


TYPE_REGISTRY: dict[str, TypeDefinition] = {
    "Thing": TypeDefinition(),
    "Intangible": TypeDefinition(("Thing",)),
    "StructuredValue": TypeDefinition(("Intangible",)),
    "CreativeWork": TypeDefinition(("Thing",)),
    "Article": TypeDefinition(("CreativeWork",)),
    "BlogPosting": TypeDefinition(("Article",)),
    "NewsArticle": TypeDefinition(("Article",)),
    "WebPage": TypeDefinition(("CreativeWork",)),
    "WebSite": TypeDefinition(("CreativeWork",)),
    "Organization": TypeDefinition(("Thing",)),
    "LocalBusiness": TypeDefinition(("Organization",)),
    "HomeAndConstructionBusiness": TypeDefinition(("LocalBusiness",)),
    "ProfessionalService": TypeDefinition(("LocalBusiness",)),
    "GeneralContractor": TypeDefinition(("HomeAndConstructionBusiness",)),
    "Electrician": TypeDefinition(("HomeAndConstructionBusiness",)),
    "Plumber": TypeDefinition(("HomeAndConstructionBusiness",)),
    "Restaurant": TypeDefinition(("FoodEstablishment",)),
    "FoodEstablishment": TypeDefinition(("LocalBusiness",)),
    "Store": TypeDefinition(("LocalBusiness",)),
    "AutomotiveBusiness": TypeDefinition(("LocalBusiness",)),
    "MedicalBusiness": TypeDefinition(("LocalBusiness",)),
    "HealthAndBeautyBusiness": TypeDefinition(("LocalBusiness",)),
    "Person": TypeDefinition(("Thing",)),
    "Place": TypeDefinition(("Thing",)),
    "AdministrativeArea": TypeDefinition(("Place",)),
    "GeoShape": TypeDefinition(("StructuredValue",)),
    "PostalAddress": TypeDefinition(("ContactPoint",)),
    "ContactPoint": TypeDefinition(("StructuredValue",)),
    "ImageObject": TypeDefinition(("MediaObject",)),
    "MediaObject": TypeDefinition(("CreativeWork",)),
    "Service": TypeDefinition(("Intangible",)),
    "Offer": TypeDefinition(("Intangible",)),
    "AggregateOffer": TypeDefinition(("Offer",)),
    "Demand": TypeDefinition(("Intangible",)),
    "Product": TypeDefinition(("Thing",)),
    "ItemList": TypeDefinition(("Intangible",)),
    "BreadcrumbList": TypeDefinition(("ItemList",)),
    "ListItem": TypeDefinition(("Intangible",)),
    "FAQPage": TypeDefinition(("WebPage",)),
    "Question": TypeDefinition(("CreativeWork",)),
    "Answer": TypeDefinition(("CreativeWork",)),
    "HowTo": TypeDefinition(("CreativeWork",)),
    "HowToStep": TypeDefinition(("CreativeWork", "ItemList", "ListItem")),
    "HowToSection": TypeDefinition(("CreativeWork",)),
    "HowToItem": TypeDefinition(("Intangible",)),
    "HowToSupply": TypeDefinition(("HowToItem",)),
    "HowToTool": TypeDefinition(("HowToItem",)),
    "Review": TypeDefinition(("CreativeWork",)),
    "Rating": TypeDefinition(("Intangible",)),
    "AggregateRating": TypeDefinition(("Rating",)),
    "Country": TypeDefinition(("AdministrativeArea",)),
    "PropertyValue": TypeDefinition(("StructuredValue",)),
    "GeoCoordinates": TypeDefinition(("StructuredValue",)),
    "Duration": TypeDefinition(("Quantity",)),
    "DayOfWeek": TypeDefinition(("Enumeration",)),
    "Enumeration": TypeDefinition(("Intangible",)),
    "Quantity": TypeDefinition(("Intangible",)),
    "MonetaryAmount": TypeDefinition(("StructuredValue",)),
    "OpeningHoursSpecification": TypeDefinition(("StructuredValue",)),
    "OrganizationRole": TypeDefinition(("Role",)),
    "Role": TypeDefinition(("Intangible",)),
}


def _property(
    domains: tuple[str, ...],
    *ranges: str,
) -> PropertyDefinition:
    return PropertyDefinition(domains=domains, ranges=tuple(ranges))


PROPERTY_REGISTRY: dict[str, PropertyDefinition] = {
    "name": _property(("Thing",), "Text"),
    "description": _property(("Thing",), "Text"),
    "url": _property(("Thing",), "URL"),
    "identifier": _property(("Thing",), "Text", "URL", "PropertyValue"),
    "image": _property(("Thing",), "URL", "Text", "ImageObject"),
    "sameAs": _property(("Thing",), "URL"),
    "logo": _property(("Organization", "Place"), "URL", "Text", "ImageObject"),
    "email": _property(("Person", "Organization", "ContactPoint"), "Text"),
    "telephone": _property(("Person", "Organization", "ContactPoint", "Place"), "Text"),
    "contactType": _property(("ContactPoint",), "Text"),
    "address": _property(("Person", "Organization", "Place"), "Text", "PostalAddress"),
    "contactPoint": _property(("Person", "Organization"), "ContactPoint"),
    "taxID": _property(("Person", "Organization"), "Text"),
    "vatID": _property(("Organization",), "Text"),
    "iso6523Code": _property(("Organization",), "Text"),
    "leiCode": _property(("Organization",), "Text"),
    "duns": _property(("Organization",), "Text"),
    "naics": _property(("Organization",), "Text"),
    "legalName": _property(("Organization",), "Text"),
    "employee": _property(("Organization",), "Person"),
    "employees": _property(("Organization",), "Person"),
    "foundingDate": _property(("Organization",), "Date"),
    "headline": _property(("Article",), "Text"),
    "author": _property(("CreativeWork",), "Text", "Person", "Organization"),
    "datePublished": _property(("CreativeWork",), "Date"),
    "dateModified": _property(("CreativeWork",), "Date"),
    "dateCreated": _property(("CreativeWork",), "Date"),
    "publisher": _property(("CreativeWork",), "Person", "Organization"),
    "mainEntityOfPage": _property(("CreativeWork",), "URL", "WebPage"),
    "mainEntity": _property(("CreativeWork",), "Thing"),
    "isPartOf": _property(("CreativeWork",), "CreativeWork"),
    "provider": _property(("Service", "CreativeWork"), "Person", "Organization"),
    "serviceType": _property(("Service",), "Text"),
    "areaServed": _property(
        ("Service", "Organization", "ContactPoint", "Demand", "Offer"),
        "Text", "Place", "GeoShape",
    ),
    "serviceOutput": _property(("Service",), "Thing"),
    "offers": _property(
        ("AggregateOffer", "CreativeWork", "Event", "MenuItem", "Product", "Service", "Trip"),
        "Offer", "Demand",
    ),
    "price": _property(("Offer",), "Text", "Number"),
    "priceCurrency": _property(("Offer",), "Text"),
    "itemListElement": _property(("ItemList",), "ListItem", "Text"),
    "itemListOrder": _property(("ItemList",), "Text"),
    "numberOfItems": _property(("ItemList",), "Integer"),
    "position": _property(("ListItem",), "Integer", "Text"),
    "item": _property(("ListItem",), "URL", "Thing"),
    "itemReviewed": _property(("Review", "Rating"), "Thing"),
    "aggregateRating": _property(
        ("Organization", "Product", "Service", "CreativeWork"),
        "AggregateRating",
    ),
    "review": _property(("CreativeWork", "Organization", "Product"), "Review"),
    "reviewRating": _property(("Review",), "Rating"),
    "reviewBody": _property(("Review",), "Text"),
    "reviewCount": _property(("AggregateRating",), "Integer"),
    "ratingCount": _property(("AggregateRating",), "Integer"),
    "contentUrl": _property(("ImageObject",), "URL"),
    "caption": _property(("ImageObject",), "Text"),
    "ratingValue": _property(("Rating",), "Number", "Text"),
    "bestRating": _property(("Rating",), "Number", "Text"),
    "worstRating": _property(("Rating",), "Number", "Text"),
    "streetAddress": _property(("PostalAddress",), "Text"),
    "addressLocality": _property(("PostalAddress",), "Text"),
    "addressRegion": _property(("PostalAddress",), "Text"),
    "postalCode": _property(("PostalAddress",), "Text"),
    "addressCountry": _property(("PostalAddress",), "Text", "Country"),
    "geo": _property(("Place",), "GeoShape", "GeoCoordinates"),
    "openingHoursSpecification": _property(("Place",), "OpeningHoursSpecification"),
    "opens": _property(("OpeningHoursSpecification",), "Time"),
    "closes": _property(("OpeningHoursSpecification",), "Time"),
    "dayOfWeek": _property(("OpeningHoursSpecification",), "DayOfWeek", "Text"),
    "priceRange": _property(("LocalBusiness",), "Text"),
    "question": _property(("Question",), "Text"),
    "acceptedAnswer": _property(("Question",), "Answer"),
    "text": _property(("Answer", "HowToStep", "HowToSection"), "Text"),
    "step": _property(("HowTo", "HowToSection"), "Text", "HowToStep", "HowToSection"),
    "tool": _property(("HowTo", "HowToStep"), "Text", "HowToTool"),
    "supply": _property(("HowTo", "HowToStep"), "Text", "HowToSupply"),
    "totalTime": _property(("HowTo",), "Duration"),
    "estimatedCost": _property(("HowTo",), "MonetaryAmount", "Text"),
}


def schema_term_name(term: str) -> str | None:
    """Return a recognized Schema.org local name without suffix guessing."""
    for namespace in SCHEMA_ORG_NAMESPACES:
        if term.startswith(namespace):
            local_name = term.removeprefix(namespace)
            return local_name if _SCHEMA_TERM.fullmatch(local_name) else None
    if term.startswith(("http://", "https://")) or ":" in term:
        prefix, separator, local_name = term.partition(":")
        if separator and prefix.casefold() == "schema":
            return local_name or None
        return None
    return term if _SCHEMA_TERM.fullmatch(term) else None


def is_schema_namespace(term: str) -> bool:
    return term.startswith(SCHEMA_ORG_NAMESPACES)


def is_subtype(type_name: str, expected_parent: str) -> bool:
    pending = [type_name]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current == expected_parent:
            return True
        if current in visited:
            continue
        visited.add(current)
        definition = TYPE_REGISTRY.get(current)
        if definition is not None:
            pending.extend(definition.parents)
    return False


def value_matches_range(value: object, expected: str) -> bool:
    if expected == "Text":
        return isinstance(value, str)
    if expected == "URL":
        return isinstance(value, str) and bool(value)
    if expected == "Date":
        return _valid_iso_date(value)
    if expected == "Time":
        return isinstance(value, str) and bool(value)
    if expected == "Integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "Number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "Boolean":
        return isinstance(value, bool)
    if expected in {
        "Thing",
        "PropertyValue",
        "Country",
        "GeoCoordinates",
        "Duration",
        "MonetaryAmount",
        "DayOfWeek",
    }:
        return isinstance(value, (str, dict))
    if not isinstance(value, dict):
        return False
    raw_types = value.get("@type")
    if not isinstance(raw_types, (str, list)):
        return isinstance(value.get("@id"), str)
    names = [raw_types] if isinstance(raw_types, str) else raw_types
    return any(
        isinstance(name, str)
        and (canonical := schema_term_name(name)) is not None
        and is_subtype(canonical, expected)
        for name in names
    )


def _valid_iso_date(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    from datetime import date, datetime

    try:
        if "T" in value:
            datetime.fromisoformat(value)
        else:
            date.fromisoformat(value)
    except ValueError:
        return False
    return True
