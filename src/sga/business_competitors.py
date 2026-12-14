"""Qualify service providers from observed business, audience and market evidence."""

import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sga.automatic_sources import SourceUnavailable
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorBusinessProfile,
    CompetitorCandidate,
    CompetitorPageEvidence,
)
from sga.crawler.errors import CrawlError
from sga.crawler.schemas import CrawlRequest
from sga.crawler.urls import active_hosts, provider_crawl_host
from sga.search_markets import EUROPEAN_MARKETS

MARKETS = {
    2840: ("United States", ["United States", "USA"]),
    2356: ("India", ["India"]),
    2784: ("United Arab Emirates", ["United Arab Emirates", "UAE", "Dubai"]),
    2682: ("Saudi Arabia", ["Saudi Arabia", "Riyadh"]),
    **{code: (name, [name]) for code, name in EUROPEAN_MARKETS.items()},
}
SERVICES = [
    "custom software development",
    "software development",
    "enterprise application development",
    "mobile application development",
    "API development",
]
AUDIENCES = [
    "businesses",
    "enterprises",
    "startups",
    "companies",
    "business",
    "enterprise",
    "startup",
]
REFERENCES = {
    "youtube.com",
    "medium.com",
    "linkedin.com",
    "facebook.com",
    "reddit.com",
    "clutch.co",
    "goodfirms.co",
    "designrush.com",
    "einforma.com",
    "websitemagazine.com",
    "zaubacorp.com",
    "justdial.com",
    "wikipedia.org",
    "techbehemoths.com",
    "gulftalent.com",
    "molecularcloud.org",
}


def contains(text, phrase):
    return (
        re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, re.IGNORECASE)
        is not None
    )


def text(page):
    return " ".join([page.page_title or "", *page.headings, page.main_text])


def usable(crawl):
    return [
        p for p in crawl.pages if 200 <= p.http_status < 300 and p.main_text.strip()
    ]


def service_url(url):
    parsed = urlsplit(url)
    path = parsed.path.lower()
    if parsed.scheme != "https" or parsed.query or parsed.fragment or path in {"", "/"}:
        return False
    if any(
        t in path
        for t in [
            "/blog",
            "/news",
            "/career",
            "/case-stud",
            "/author",
            "/tag/",
            "marketing",
            "advertis",
            "lead-generation",
            "top-software-developers",
            "top-software-companies",
            "best-software-companies",
        ]
    ):
        return False
    return "software" in path and "develop" in path


def is_service_page(page):
    primary = " ".join([page.page_title or "", *page.headings[:2]])
    if not service_url(str(page.final_url)):
        return False
    if re.search(
        r"marketing|advertising|lead generation|(?:top|best)\s+(?:\d+\s+)?software\s+(?:developers|companies)",
        primary,
        re.IGNORECASE,
    ):
        return False
    return any(contains(primary, s) for s in SERVICES) or bool(
        re.search(r"software\s+develop(?:ment|er)", primary, re.IGNORECASE)
    )


def delivery_evidence(pages, brand=None):
    pattern = re.compile(
        r"\b(?:we|our(?:\s+\w+){0,3}\s+(?:team|developers|engineers))\b.{0,160}\b(?:build|develop|deliver|design|create|provide|offer)\b.{0,100}\b(?:software(?!\s+(?:development\s+)?(?:companies|businesses|firms|agencies|developers))|applications|apps)\b",
        re.IGNORECASE,
    )
    for p in pages:
        if p.page_type != "service":
            continue
        match = pattern.search(p.main_text)
        if not match and brand:
            name = re.escape(brand).replace(r"\-", "[ -]")
            identity = re.compile(
                r"(?:software development company|software development services).{0,80}\b"
                + name
                + r"\b.{0,80}(?:speciali[sz]|provid|offer|deliver|develop)",
                re.IGNORECASE,
            )
            match = identity.search(p.main_text)
        if match:
            return {
                "url": str(p.url),
                "evidence_id": p.evidence_id,
                "observed_at": p.observed_at.isoformat(),
                "excerpt": p.main_text[max(0, match.start() - 50) : match.end() + 100],
            }
    return None


def service_links(page, host):
    scored = []
    for link in page.internal_links:
        url = str(link.url)
        parsed = urlsplit(url)
        path = parsed.path.lower()
        label = link.anchor_text.lower()
        if (
            parsed.hostname
            not in {host.removeprefix("www."), "www." + host.removeprefix("www.")}
            or parsed.query
            or parsed.fragment
            or parsed.scheme != "https"
        ):
            continue
        if not service_url(url):
            continue
        if "software" in path and ("develop" in path or "develop" in label):
            scored.append(
                (
                    0
                    if path.rstrip("/").endswith("/custom-software-development")
                    else 1
                    if "custom" in path
                    else 2,
                    url,
                )
            )
    return list(dict.fromkeys(url for _, url in sorted(scored)))


def page_record(page, kind):
    return CompetitorPageEvidence(
        evidence_id="business-"
        + hashlib.sha256(str(page.final_url).encode()).hexdigest()[:16],
        url=page.final_url,
        observed_at=page.fetched_at,
        source_name="SGA public robots-respecting business evidence crawl",
        page_type=kind,
        title=page.page_title or "",
        headings=page.headings,
        main_text=page.main_text,
        extraction_complete=False,
    )


def evidence_fact(pages, phrase):
    for page in pages:
        source = " ".join([page.title, *page.headings, page.main_text])
        found = re.search(
            r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", source, re.IGNORECASE
        )
        if found:
            return {
                "attribute": phrase,
                "url": str(page.url),
                "evidence_id": page.evidence_id,
                "observed_at": page.observed_at.isoformat(),
                "excerpt": source[max(0, found.start() - 100) : found.end() + 150],
            }
    return None


async def qualify_business_competitors(
    provider, url, evidence, crawler, *, location_code, discovery=None
):
    from sga.provider_dataforseo import _organic_discovery_rows

    if location_code not in MARKETS:
        raise SourceUnavailable(
            "Business comparison requires a supported, explicit search market."
        )
    if not evidence.pages:
        raise SourceUnavailable("First-party business evidence is missing.")
    market_name, market_aliases = MARKETS[location_code]
    homepage = evidence.pages[0]
    first_host = urlsplit(str(homepage.final_url)).hostname
    first_links = service_links(homepage, first_host)
    if not first_links:
        raise SourceUnavailable(
            "No first-party software development service page could be identified from public links."
        )
    first_crawl = await crawler.crawl(
        CrawlRequest(url=first_links[0], max_pages=1, max_depth=0)
    )
    first_pages = usable(first_crawl)
    if not first_pages:
        raise SourceUnavailable(
            "The first-party software development service page could not be safely collected."
        )
    first_page = first_pages[0]
    first_text = text(first_page)
    target_services = [s for s in SERVICES if contains(first_text, s)]
    target_audiences = [
        a for a in AUDIENCES if contains(first_text + " " + text(homepage), a)
    ]
    if not target_services or not target_audiences:
        raise SourceUnavailable(
            "Observed first-party service or customer evidence is insufficient for business qualification."
        )
    search_service = (
        "software development"
        if location_code == 2682 and "software development" in target_services
        else target_services[0]
    )
    if (
        discovery
        and (
            discovery.get("provider_status") == 40101
            or "provider status 40101" in discovery.get("provider_error", "")
        )
        and len(target_services) > 1
    ):
        search_service = target_services[1]
    search_kind = "services" if location_code == 2840 else "company"
    query = f"{search_service} {search_kind} {market_name}"
    if (
        discovery
        and discovery.get("serp_results")
        and discovery.get("search_query")
        in {
            f"{s} {kind} {market_name}"
            for s in target_services
            for kind in ["company", "services"]
        }
    ):
        query = discovery["search_query"]
    if discovery and discovery.get("expand_service_search"):
        query = f"{target_services[0]} services {market_name}"
        if discovery.get("search_query") == query:
            alternate_service = (
                target_services[1]
                if search_kind == "company" and len(target_services) > 1
                else target_services[0]
            )
            query = f"{alternate_service} company {market_name}"
    manifest = {
        "comparison_mode": "business_service_pages",
        "search_query": query,
        "location_code": location_code,
        "first_party_service_urls": [str(first_page.final_url)],
        "first_party_services": target_services,
        "first_party_audiences": target_audiences,
        "qualified_businesses": [],
        "rejected_candidates": [],
    }
    provider.competitor_collection = manifest
    if (
        discovery
        and discovery.get("search_query") == query
        and discovery.get("serp_results")
    ):
        rows = discovery["serp_results"]
        manifest["serp_reused"] = True
    else:
        rows = await provider._items(
            "serp/google/organic/live/advanced",
            {
                "keyword": query,
                "location_code": location_code,
                "language_code": "en",
                "device": "desktop",
                "depth": 10,
            },
        )
    manifest["stage"] = "candidate_collection"
    manifest["serp_observed_at"] = (discovery.get("serp_observed_at") if manifest.get("serp_reused") else datetime.now(UTC).isoformat())
    manifest["serp_results"] = [
        {k: r.get(k) for k in ("type", "domain", "url", "breadcrumb", "title", "description", "rank_group")}
        for r in rows[:100]
    ]
    candidates, seen = [], set()
    organic = _organic_discovery_rows(rows)[:10]
    prior_qualified = {
        q["name"] for q in (discovery or {}).get("qualified_businesses", [])
    }
    if manifest.get("serp_reused") and prior_qualified:
        organic.sort(
            key=lambda r: r["domain"].removeprefix("www.") not in prior_qualified
        )
    target_count = (
        min(2, len(prior_qualified))
        if manifest.get("serp_reused") and prior_qualified
        else 2
    )
    for row in organic:
        if len(candidates) >= target_count:
            break
        domain = row["domain"].lower().removeprefix("www.")
        if (
            domain in seen
            or domain in active_hosts()
            or domain == first_host.removeprefix("www.")
        ):
            continue
        seen.add(domain)
        rejection = {"domain": domain}
        if any(domain == r or domain.endswith("." + r) for r in REFERENCES):
            manifest["rejected_candidates"].append(
                {
                    **rejection,
                    "reason": "Publisher, directory, social platform or reference; not accepted as a service provider.",
                }
            )
            continue
        try:
            with provider_crawl_host(domain):
                home_crawl = await crawler.crawl(
                    CrawlRequest(
                        url="https://" + domain + "/", max_pages=1, max_depth=0
                    )
                )
                homes = usable(home_crawl)
                result_url = str(row.get("url") or "")
                parsed = urlsplit(result_url)
                direct_service = service_url(result_url) and parsed.hostname in {
                    domain,
                    "www." + domain,
                }
                if not homes and direct_service:
                    entry_crawl = await crawler.crawl(
                        CrawlRequest(url=result_url, max_pages=1, max_depth=0)
                    )
                    homes = usable(entry_crawl)
                if not homes:
                    manifest["rejected_candidates"].append(
                        {
                            **rejection,
                            "reason": "Homepage and available direct service entry unavailable under public DNS, robots, TLS and response requirements.",
                        }
                    )
                    continue
                home = homes[0]
                identity = " ".join([home.page_title or "", *home.headings[:5]])
                if re.search(
                    r"marketing\s+agency|branding\s+agency|lead\s+generation\s+agency",
                    identity,
                    re.IGNORECASE,
                ):
                    manifest["rejected_candidates"].append(
                        {
                            **rejection,
                            "reason": "Primary business identifies as a marketing/branding/lead-generation agency, not the target software development provider.",
                        }
                    )
                    continue
                service_urls = service_links(home, domain)
                sitemap_pages = [
                    str(u)
                    for u in home_crawl.site_discovery_urls
                    if urlsplit(str(u)).hostname in {domain, "www." + domain}
                    and service_url(str(u))
                ]
                service_urls = list(
                    dict.fromkeys(
                        ([result_url] if direct_service else [])
                        + service_urls
                        + sitemap_pages
                    )
                )
                regional_terms = [
                    m.lower().replace(" ", "-") for m in market_aliases
                ] + [m.lower().replace(" ", "") for m in market_aliases]
                service_urls.sort(
                    key=lambda u: (
                        not any(t in urlsplit(u).path.lower() for t in regional_terms)
                    )
                )
                entry_is_service = is_service_page(home)
                pages = [page_record(home, "service" if entry_is_service else "other")]
                for target_service_url in service_urls[:2]:
                    if target_service_url in {str(x.url) for x in pages}:
                        continue
                    crawled = await crawler.crawl(
                        CrawlRequest(url=target_service_url, max_pages=1, max_depth=0)
                    )
                    for p in usable(crawled):
                        if str(p.final_url) not in {
                            str(x.url) for x in pages
                        } and is_service_page(p):
                            pages.append(page_record(p, "service"))
                # Market/audience evidence can appear on an about or contact page.
                combined = " ".join(
                    " ".join([p.title, *p.headings, p.main_text]) for p in pages
                )
                if not any(contains(combined, m) for m in market_aliases):
                    context_urls = list(
                        dict.fromkeys(
                            str(l.url)
                            for l in home.internal_links
                            if any(
                                k in urlsplit(str(l.url)).path.lower()
                                for k in ["/about", "/contact"]
                            )
                            and urlsplit(str(l.url)).hostname
                            in {domain, "www." + domain}
                        )
                    )[:2]
                    for context_url in context_urls:
                        context = await crawler.crawl(
                            CrawlRequest(url=context_url, max_pages=1, max_depth=0)
                        )
                        for p in usable(context):
                            if str(p.final_url) not in {str(x.url) for x in pages}:
                                pages.append(page_record(p, "other"))
            services = [
                s
                for s in target_services
                if any(
                    p.page_type == "service"
                    and contains(" ".join([p.title, *p.headings, p.main_text]), s)
                    for p in pages
                )
            ]
            audiences = [a for a in target_audiences if evidence_fact(pages, a)]
            markets = [m for m in market_aliases if evidence_fact(pages, m)]
            delivery = delivery_evidence(pages, domain.split(".")[-2])
            if not services or not audiences or not markets or not delivery:
                manifest["rejected_candidates"].append(
                    {
                        **rejection,
                        "reason": "Insufficient cited service-page, customer, market or delivery evidence.",
                        "services_observed": services,
                        "audiences_observed": audiences,
                        "markets_observed": markets,
                    }
                )
                continue
            profile = CompetitorBusinessProfile(
                services=services,
                audiences=audiences,
                markets=markets,
                business_type="service_provider",
                evidence_ids=[p.evidence_id for p in pages],
            )
            candidate = CompetitorCandidate(
                candidate_id="business-"
                + hashlib.sha256(domain.encode()).hexdigest()[:16],
                name=domain,
                homepage_url="https://" + urlsplit(str(home.final_url)).hostname + "/",
                profile=profile,
                pages=pages,
            )
            candidates.append(candidate)
            manifest["qualified_businesses"].append(
                {
                    "candidate_id": candidate.candidate_id,
                    "name": domain,
                    "profile": profile.model_dump(mode="json"),
                    "facts": [
                        evidence_fact(pages, p)
                        for p in [*services, *audiences, *markets]
                    ],
                    "service_pages": [
                        {
                            "url": str(p.url),
                            "title": p.title,
                            "observed_at": p.observed_at.isoformat(),
                            "evidence_id": p.evidence_id,
                        }
                        for p in pages
                        if p.page_type == "service"
                    ],
                    "delivery_evidence": delivery,
                    "qualification_basis": "Observed service offering, shared customer terms, and explicit market mention or operating presence. Website claims are not independently verified.",
                }
            )
        except (CrawlError, ValueError):
            manifest["rejected_candidates"].append(
                {
                    **rejection,
                    "reason": "Public crawl or typed business evidence validation failed.",
                }
            )
    if not candidates:
        raise SourceUnavailable(
            "No candidate met all business qualification requirements in this market. Inspect rejected_candidates; no directory or homepage sample was promoted to a competitor."
        )
    scoped = evidence.model_copy(
        update={
            "pages": list(
                {str(p.final_url): p for p in [homepage, first_page]}.values()
            ),
            "requested_url": str(homepage.requested_url or homepage.final_url),
            "completed_at": max(
                t
                for t in [
                    evidence.completed_at,
                    first_crawl.completed_at,
                    homepage.fetched_at,
                    first_page.fetched_at,
                ]
                if t is not None
            ),
            "crawl_coverage_complete": False,
            "site_discovery_complete": False,
            "request_count": evidence.request_count + first_crawl.request_count,
        }
    )
    manifest["stage"] = "request_validation"
    return CompetitorAuditRequest(
        audited_at=datetime.now(UTC),
        guava_crawl_evidence=scoped,
        guava_service_page_urls=[first_page.final_url],
        target_services=target_services,
        target_audiences=target_audiences,
        target_markets=market_aliases,
        candidates=candidates,
    )
