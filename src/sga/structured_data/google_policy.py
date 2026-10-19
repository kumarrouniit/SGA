"""Versioned, offline Google Search structured-data policy snapshot."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sga.structured_data.vocabulary import is_subtype

GOOGLE_POLICY_VERSION = "google-search-central-snapshot-2026-10-19.1"
GOOGLE_POLICY_REVIEWED_AT = date(2026, 10, 19)
GOOGLE_SEARCH_GALLERY_URL = "https://developers.google.com/search/docs/appearance/structured-data/search-gallery"
GOOGLE_ORGANIZATION_URL = (
    "https://developers.google.com/search/docs/appearance/structured-data/organization"
)
GOOGLE_LOCAL_BUSINESS_URL = "https://developers.google.com/search/docs/appearance/structured-data/local-business"
GOOGLE_ARTICLE_URL = (
    "https://developers.google.com/search/docs/appearance/structured-data/article"
)
GOOGLE_BREADCRUMB_URL = (
    "https://developers.google.com/search/docs/appearance/structured-data/breadcrumb"
)
GOOGLE_FAQ_URL = (
    "https://developers.google.com/search/docs/appearance/structured-data/faqpage"
)
GOOGLE_HOWTO_URL = (
    "https://developers.google.com/search/docs/appearance/structured-data/how-to"
)

Availability = Literal["supported", "not_supported", "policy_review"]


@dataclass(frozen=True)
class GoogleFeaturePolicy:
    policy_id: str
    name: str
    types: tuple[str, ...]
    availability: Availability
    required_properties: tuple[str, ...]
    recommended_properties: tuple[str, ...]
    reference_url: str
    note: str
    minimum_list_items: int = 0


POLICY_REGISTRY: tuple[GoogleFeaturePolicy, ...] = (
    GoogleFeaturePolicy(
        policy_id="GOOGLE_ORGANIZATION",
        name="Organization structured data",
        types=("Organization",),
        availability="supported",
        required_properties=(),
        recommended_properties=(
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
        ),
        reference_url=GOOGLE_ORGANIZATION_URL,
        note="Google documents no required Organization properties; recommendations apply only when accurate and relevant.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_LOCAL_BUSINESS",
        name="Local business rich result",
        types=("LocalBusiness",),
        availability="supported",
        required_properties=("name", "address"),
        recommended_properties=(
            "telephone",
            "url",
            "image",
            "geo",
            "openingHoursSpecification",
            "priceRange",
        ),
        reference_url=GOOGLE_LOCAL_BUSINESS_URL,
        note="Requirements are feature-specific and do not establish that a business is eligible or that its claims are true.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_ARTICLE",
        name="Article structured data",
        types=("Article",),
        availability="supported",
        required_properties=(),
        recommended_properties=(
            "headline",
            "image",
            "datePublished",
            "dateModified",
            "author",
            "publisher",
        ),
        reference_url=GOOGLE_ARTICLE_URL,
        note="Google documents no required Article properties; these are recommendations.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_BREADCRUMB",
        name="Breadcrumb rich result",
        types=("BreadcrumbList",),
        availability="supported",
        required_properties=("itemListElement",),
        recommended_properties=(),
        reference_url=GOOGLE_BREADCRUMB_URL,
        note="Google documents at least two ordered ListItem entries; the final item's item URL may be omitted.",
        minimum_list_items=2,
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_FAQ",
        name="FAQ rich result",
        types=("FAQPage",),
        availability="policy_review",
        required_properties=(),
        recommended_properties=(),
        reference_url=GOOGLE_FAQ_URL,
        note="The current feature page redirects; a 2023 announcement limited display to well-known authoritative government and health sites. Current eligibility is not asserted.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_HOWTO",
        name="How-To rich result",
        types=("HowTo",),
        availability="policy_review",
        required_properties=(),
        recommended_properties=(),
        reference_url=GOOGLE_HOWTO_URL,
        note="The current feature page redirects; a 2023 announcement described desktop-only display. Current feature availability is not asserted.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_SERVICE_FEATURE",
        name="Service rich result",
        types=("Service",),
        availability="not_supported",
        required_properties=(),
        recommended_properties=(),
        reference_url=GOOGLE_SEARCH_GALLERY_URL,
        note="No Service rich-result feature definition appears in the current Search gallery; Schema.org Service remains valid general markup.",
    ),
    GoogleFeaturePolicy(
        policy_id="GOOGLE_WEBPAGE_FEATURE",
        name="WebPage/WebSite rich result",
        types=("WebPage", "WebSite"),
        availability="not_supported",
        required_properties=(),
        recommended_properties=(),
        reference_url=GOOGLE_SEARCH_GALLERY_URL,
        note="No WebPage or WebSite rich-result feature definition appears in the current Search gallery; this is not a claim that Google ignores the vocabulary.",
    ),
)


def policies_for_types(type_names: set[str]) -> tuple[GoogleFeaturePolicy, ...]:
    matched: list[GoogleFeaturePolicy] = []
    for policy in POLICY_REGISTRY:
        if any(
            is_subtype(type_name, policy_type)
            for type_name in type_names
            for policy_type in policy.types
        ):
            matched.append(policy)
    return tuple(matched)


def policy_is_stale(
    reviewed_at: date,
    *,
    today: date,
    max_age_days: int = 180,
) -> bool:
    if max_age_days < 0:
        raise ValueError("max_age_days must not be negative")
    return today - reviewed_at > timedelta(days=max_age_days)
