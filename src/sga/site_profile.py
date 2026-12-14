"""Explainable website classification from observed pages, never hostname guesses."""

import json
import re
from collections import defaultdict
from urllib.parse import urlsplit

# Each family contributes once, so a large blog does not swamp a business homepage.
SIGNALS = {
    "ecommerce": [
        ("schema", r"\b(product|onlinestore)\b", "Product / online-store markup"),
        (
            "path",
            r"/(products?|collections?|catalogue|shop|cart|checkout)(/|$)",
            "Store URL structure",
        ),
        (
            "text",
            r"\b(add to cart|add to basket|buy now|shopping cart)\b",
            "Purchase language",
        ),
    ],
    "saas": [
        (
            "schema",
            r"\b(softwareapplication|webapplication)\b",
            "Software application markup",
        ),
        (
            "path",
            r"/(pricing|integrations|features|signup|sign-up)(/|$)",
            "Software evaluation / signup pages",
        ),
        (
            "text",
            r"\b(saas|software platform|start (?:your )?free trial|software as a service)\b",
            "Software / trial language",
        ),
    ],
    "service_business": [
        ("schema", r"\bservice\b", "Service markup"),
        (
            "path",
            r"/(services?|case-studies|solutions)(/|$)",
            "Service / case-study pages",
        ),
        (
            "text",
            r"\b(our services|book a consultation|request a quote|software development|consulting services)\b",
            "Service / enquiry language",
        ),
    ],
    "local_business": [
        (
            "schema",
            r"\b(localbusiness|restaurant|dentist|plumber|hotel|store|medicalbusiness)\b",
            "Local business markup",
        ),
        (
            "path",
            r"/(locations?|opening-hours|directions)(/|$)",
            "Location / opening-hours pages",
        ),
        (
            "text",
            r"\b(opening hours|visit our (?:store|office)|book a table|serving the local)\b",
            "Local visit language",
        ),
    ],
    "publisher": [
        (
            "schema",
            r"\b(newsarticle|blogposting|article)\b",
            "Editorial article markup",
        ),
        ("path", r"/(blog|news|articles?|magazine)(/|$)", "Editorial sections"),
        (
            "text",
            r"\b(latest news|subscribe to our newsletter|editorial team)\b",
            "Publishing language",
        ),
    ],
    "documentation": [
        ("schema", r"\b(techarticle|apireference)\b", "Technical documentation markup"),
        (
            "path",
            r"/(docs?|documentation|reference|guides)(/|$)",
            "Documentation sections",
        ),
        (
            "text",
            r"\b(api reference|developer documentation|installation guide)\b",
            "Documentation language",
        ),
    ],
    "portfolio": [
        ("path", r"/(portfolio|our-work)(/|$)", "Portfolio section"),
        (
            "text",
            r"\b(my portfolio|selected work|freelance designer|freelance photographer)\b",
            "Portfolio language",
        ),
    ],
    "nonprofit": [
        ("schema", r"\bngo\b", "Nonprofit markup"),
        ("path", r"/(donate|volunteer)(/|$)", "Donation / volunteering pages"),
        (
            "text",
            r"\b(nonprofit|non-profit|registered charity)\b",
            "Nonprofit language",
        ),
    ],
}
PLANS = {
    "ecommerce": (
        "Product discovery and purchases",
        ["products", "collections", "categories", "catalogue", "shop"],
        [
            "Product and category indexability / canonical URLs",
            "Product information, offers and relevant structured data",
            "Internal navigation and measured mobile performance",
        ],
    ),
    "saas": (
        "Product evaluation and qualified signups",
        ["pricing", "features", "integrations", "signup", "docs"],
        [
            "Product, feature and pricing page clarity",
            "Signup paths and supporting documentation",
            "Relevant query intent and measured performance",
        ],
    ),
    "service_business": (
        "Relevant service enquiries",
        ["services", "solutions", "case-studies", "contact"],
        [
            "Service-page intent and internal links",
            "Verifiable case studies, claims and trust evidence",
            "Contact / enquiry paths and measurement readiness",
        ],
    ),
    "local_business": (
        "Local enquiries and visits",
        ["locations", "contact", "services", "directions"],
        [
            "Location, contact and opening-hours consistency",
            "Location / service pages and relevant business markup",
            "Directions and enquiry paths",
        ],
    ),
    "publisher": (
        "Article discovery and engaged readership",
        ["news", "articles", "blog", "authors"],
        [
            "Article discovery, canonical URLs and archives",
            "Author / editorial evidence and article markup",
            "Related content and measured reading experience",
        ],
    ),
    "documentation": (
        "Successful discovery of useful documentation",
        ["docs", "reference", "guides", "documentation"],
        [
            "Documentation navigation and internal link health",
            "Version / duplicate URL management",
            "Clear task-oriented headings and answers",
        ],
    ),
    "portfolio": (
        "Work discovery and relevant enquiries",
        ["portfolio", "our-work", "contact"],
        [
            "Project-page clarity and descriptive images",
            "Navigation between projects and contact",
            "Verifiable project context and authorship",
        ],
    ),
    "nonprofit": (
        "Mission understanding and supporter engagement",
        ["donate", "volunteer", "about", "impact"],
        [
            "Mission, impact evidence and trust",
            "Donation / volunteering information paths",
            "Accessible content and navigation",
        ],
    ),
    "unknown": (
        "Needs owner confirmation",
        [],
        [
            "Crawl / indexing blockers",
            "Page clarity and internal links",
            "Collect more evidence before choosing a business strategy",
        ],
    ),
}


def _schema_types(value):
    if isinstance(value, dict):
        raw = value.get("@type", [])
        yield from (
            [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        )
        for child in value.values():
            yield from _schema_types(child)
    elif isinstance(value, list):
        for child in value:
            yield from _schema_types(child)


def detect_site(pages):
    families = defaultdict(set)
    homepage_families = defaultdict(set)
    evidence = defaultdict(list)
    for page in pages:
        if not 200 <= page.http_status < 300:
            continue
        url = str(page.final_url)
        types = []
        for block in page.structured_data_markup:
            if block.format != "json_ld":
                continue
            try:
                types.extend(
                    t
                    for t in _schema_types(json.loads(block.markup))
                    if isinstance(t, str)
                )
            except (ValueError, RecursionError):
                continue
        fields = {
            "schema": " ".join(types),
            "path": "\n".join(
                [
                    urlsplit(url).path.lower(),
                    *[
                        urlsplit(str(link.url)).path.lower()
                        for link in page.internal_links
                    ],
                ]
            ),
            "text": " ".join(
                [page.page_title or "", *page.headings, page.main_text[:8000]]
            ).lower(),
        }
        for kind, signals in SIGNALS.items():
            for family, pattern, reason in signals:
                match = re.search(pattern, fields[family], re.IGNORECASE | re.MULTILINE)
                if match and not urlsplit(url).path.strip("/"):
                    homepage_families[kind].add(family)
                if match and family not in families[kind]:
                    families[kind].add(family)
                    evidence[kind].append(
                        {"url": url, "signal": reason, "observed": match.group(0)[:160]}
                    )
    ranked = sorted(families, key=lambda k: (-len(families[k]), k))
    eligible = [k for k in ranked if len(families[k]) >= 2]
    # A company's article archive is a secondary purpose, not its main business.
    business = [
        k
        for k in eligible
        if k in {"ecommerce", "saas", "service_business", "local_business", "nonprofit"}
    ]
    # A homepage with two independent signals describes the site's purpose more
    # directly than a blog discussing another industry or a product case study.
    homepage_candidates = sorted(
        (k for k in eligible if len(homepage_families[k]) >= 2),
        key=lambda k: (-len(homepage_families[k]), -len(families[k]), k),
    )
    candidates = homepage_candidates or business or eligible or ["unknown"]
    chosen = candidates[0]
    selection_families = homepage_families if homepage_candidates else families
    competing = [
        k
        for k in candidates
        if k != chosen and len(selection_families[k]) == len(selection_families[chosen])
    ]
    confidence = (
        "low"
        if chosen == "unknown" or competing
        else "high"
        if len(families[chosen]) == 3
        else "medium"
    )
    goal, paths, checks = PLANS[chosen]
    return {
        "version": "2",
        "website_type": chosen,
        "confidence": confidence,
        "selection_basis": "homepage_signals_supported_by_crawl"
        if homepage_candidates
        else "collected_page_signals",
        "secondary_types": [k for k in eligible if k != chosen],
        "evidence": evidence[chosen],
        "candidate_signals": [
            {
                "website_type": k,
                "signal_families": len(families[k]),
                "homepage_signal_families": len(homepage_families[k]),
            }
            for k in ranked
        ],
        "assumed_goal": goal,
        "priority_paths": paths,
        "recommended_focus": checks,
        "limitations": [
            "Type and goal are inferred from collected public content, not confirmed business objectives.",
            "Mixed-purpose and JavaScript-only websites may need owner review. These focus areas are not proof that a check succeeded.",
            "Purchases, form submissions, rankings and conversions are not tested or inferred.",
        ],
    }


def crawl_priority(url, profile):
    parts = set(urlsplit(url).path.lower().split("/"))
    return 0 if parts.intersection(profile.get("priority_paths", [])) else 1


def prioritize_action(action, profile):
    """Change review order only; never promote an advisory's evidence or severity."""
    rule = str(action["rule_id"]).upper()
    blocker = (
        action["evidence_label"] == "confirmed_issue"
        and action["module"] == "technical"
        and any(x in rule for x in ("HTTP_", "BROKEN", "ROBOTS", "CANONICAL", "INDEX"))
    )
    relevant = any(crawl_priority(url, profile) == 0 for url in action["affected_urls"])
    action["priority_reason"] = (
        "Confirmed crawl / indexing issue takes precedence across website types."
        if blocker
        else f"Affects pages relevant to the inferred {profile['website_type']} goal: {profile['assumed_goal']}."
        if relevant
        else "Ordered by recorded severity, evidence strength and affected-page coverage."
    )
    action["site_relevance"] = "core_pages" if relevant else "general"
    return (0 if blocker else 1, 0 if relevant else 1)
