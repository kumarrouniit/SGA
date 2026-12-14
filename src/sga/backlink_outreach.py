"""Collect bounded, evidence-backed backlink leads for human review."""

import re
from urllib.parse import urldefrag, urlsplit

from publicsuffix2 import get_sld

from sga.automatic_sources import SourceUnavailable
from sga.crawler.errors import CrawlError, UrlRejected
from sga.crawler.schemas import CrawlRequest
from sga.crawler.urls import active_hosts, parse_public_url, provider_crawl_host
from sga.provider_dataforseo import _organic_discovery_rows


def _https_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        return parse_public_url(urldefrag(value)[0]).geturl()
    except (ValueError, UrlRejected):
        return None


def _domain(url):
    host = urlsplit(url).hostname or ""
    return get_sld(host, strict=True) or host.removeprefix("www.")


def _route(url):
    parsed = urlsplit(url)
    return parsed.hostname, parsed.path.rstrip("/"), parsed.query


def _phrase(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def _competitor_targets(report, own_domains):
    seen = set()
    for batch in (report.get("competitors") or {}).get("batches", []):
        collection = batch.get("homepage_collection", {})
        target = next(
            (
                url
                for value in collection.get("first_party_service_urls", [])
                if (url := _https_url(value))
                and urlsplit(url).hostname in active_hosts()
            ),
            None,
        )
        if not target:
            continue
        for company in collection.get("qualified_businesses", []):
            pages = [
                page_url
                for page in company.get("service_pages", [])
                if (page_url := _https_url(page.get("url")))
            ]
            if not pages:
                continue
            domain = _domain(pages[0])
            if domain in seen or domain in own_domains:
                continue
            service_routes = {_route(page) for page in pages if _domain(page) == domain}
            terms = collection.get("first_party_services", [])
            company_terms = {
                _phrase(term) for term in company.get("profile", {}).get("services", [])
            }
            if company_terms:
                terms = [term for term in terms if _phrase(term) in company_terms]
            if terms:
                seen.add(domain)
                yield domain, service_routes, target, terms


async def collect_outreach(report, provider, crawler, crawl, brand, location):
    own_domains = {_domain(f"https://{host}/") for host in active_hosts()}
    observed = (report.get("backlinks") or {}).get("observations", [])
    linked_sources = {
        _route(url)
        for item in observed
        if (url := _https_url(item.get("source_page_url")))
    }
    existing_domains = {
        _domain(url)
        for item in observed
        if (url := _https_url(item.get("source_page_url")))
    }
    replacements = {
        _route(old): target
        for change in report.get("broken_link_changes") or []
        if change.get("status") in {404, 410}
        and (old := _https_url(change.get("url")))
        and (target := _https_url(change.get("candidate")))
        and urlsplit(target).hostname in active_hosts()
    }
    leads = []
    for item in observed:
        source = _https_url(item.get("source_page_url"))
        old = _https_url(item.get("destination_url"))
        if source and old and (target := replacements.get(_route(old))):
            leads.append(
                {
                    "type": "Link update",
                    "priority": "High",
                    "source": source,
                    "target": target,
                    "evidence": f"Provider reported a link to {old}, which SGA observed as HTTP 404 or 410. The audit found a candidate replacement.",
                    "observed_at": item.get("observation_timestamp"),
                    "outreach": "Confirm the link still appears and the replacement serves the same purpose. Ask the publisher to update the existing citation.",
                }
            )

    coverage = {
        "Link updates": "Compared recorded backlinks with confirmed broken URLs and candidate replacements."
    }
    competitors = list(_competitor_targets(report, own_domains))[:2]
    completed = 0
    for competitor, service_routes, target, terms in competitors:
        try:
            rows = await provider.backlink_rows(competitor, limit=40)
        except SourceUnavailable:
            continue
        completed += 1
        for row in rows:
            source = _https_url(row.get("url_from"))
            destination = _https_url(row.get("url_to"))
            if (
                not source
                or not destination
                or _domain(destination) != competitor
                or (
                    urlsplit(destination).path not in {"", "/"}
                    and _route(destination) not in service_routes
                )
                or _domain(source) in own_domains | existing_domains | {competitor}
                or any(
                    row.get(key) is True
                    for key in ("is_lost", "is_broken", "is_indirect_link")
                )
                or row.get("item_type") not in (None, "anchor")
                or row.get("page_from_status_code") not in (None, 200)
                or {"sponsored", "ugc"}.intersection(row.get("attributes") or [])
            ):
                continue
            context = " ".join(
                str(row.get(key) or "")[:250]
                for key in ("page_from_title", "anchor", "text_pre", "text_post")
            ).strip()
            normalized = f" {_phrase(context)} "
            matched = next(
                (
                    term
                    for term in terms
                    if _phrase(term) and f" {_phrase(term)} " in normalized
                ),
                None,
            )
            if matched:
                leads.append(
                    {
                        "type": "Competitor citation",
                        "priority": "Medium",
                        "source": source,
                        "target": target,
                        "evidence": f"DataForSEO reported a link to {destination}. Its source context mentions {matched}: {context}",
                        "observed_at": row.get("last_seen"),
                        "outreach": "Check the page is editorial and serves the same audience. Offer the suggested page as an additional resource if it adds something useful.",
                    }
                )
    coverage["Competitor citations"] = (
        f"{completed} of {len(competitors)} qualified competitor domains queried successfully. Leads must cite the homepage or a reviewed service page and show shared topical context."
        if competitors
        else "Unavailable. No qualified competitor service pages with a corresponding first-party page were recorded."
    )

    home = next(
        (
            page
            for page in (crawl.pages if crawl else [])
            if page.http_status == 200
            and urlsplit(str(page.final_url)).path in {"", "/"}
            and urlsplit(str(page.final_url)).hostname in active_hosts()
        ),
        None,
    )
    brand = " ".join((brand or "").split())
    if home and 4 <= len(brand) <= 100 and location:
        mention = re.compile(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", re.IGNORECASE)
        if mention.search(f"{home.page_title or ''} {home.main_text}"):
            await _find_mentions(
                provider,
                crawler,
                brand,
                location,
                mention,
                str(home.final_url),
                own_domains,
                linked_sources,
                leads,
                coverage,
            )
    coverage.setdefault(
        "Unlinked brand mentions",
        "Unavailable. Requires a configured search market and a property name confirmed on the crawled homepage.",
    )
    unique = {}
    for lead in sorted(leads, key=lambda item: item["priority"] != "High"):
        unique.setdefault(
            (lead["type"], _route(lead["source"]), _route(lead["target"])), lead
        )
    return {
        "coverage": coverage,
        "leads": list(unique.values())[:20],
        "total_leads": len(unique),
    }


async def _find_mentions(
    provider,
    crawler,
    brand,
    location,
    mention,
    target,
    own_domains,
    linked_sources,
    leads,
    coverage,
):
    try:
        rows = await provider._items(
            "serp/google/organic/live/advanced",
            {
                "keyword": f'"{brand}"',
                "location_code": location,
                "language_code": "en",
                "device": "desktop",
                "depth": 10,
            },
        )
    except SourceUnavailable:
        coverage["Unlinked brand mentions"] = (
            "Unavailable. The search provider did not return evidence."
        )
        return
    verified = 0
    candidates = {}
    for row in _organic_discovery_rows(rows):
        source = _https_url(row.get("url"))
        if (
            source
            and _domain(source) not in own_domains
            and _route(source) not in linked_sources
        ):
            candidates.setdefault(_route(source), source)
    for source in list(candidates.values())[:3]:
        try:
            with provider_crawl_host(urlsplit(source).hostname):
                result = await crawler.crawl(
                    CrawlRequest(url=source, max_pages=1, max_depth=0)
                )
        except (CrawlError, UrlRejected):
            continue
        for page in result.pages:
            live_url = str(page.final_url)
            if (
                page.http_status != 200
                or not page.link_evidence_complete
                or _domain(live_url) in own_domains
                or _route(live_url) in linked_sources
            ):
                continue
            verified += 1
            match = mention.search(page.main_text)
            if match and not any(
                _domain(str(link.url)) in own_domains
                for link in [*page.internal_links, *page.outbound_links]
            ):
                leads.append(
                    {
                        "type": "Unlinked brand mention",
                        "priority": "High",
                        "source": live_url,
                        "target": target,
                        "evidence": "Brand found in collected main text with no link to the property in the captured HTML: "
                        + page.main_text[max(0, match.start() - 90) : match.end() + 90],
                        "observed_at": page.fetched_at.isoformat(),
                        "outreach": "Confirm the article refers to your business. If a citation would help readers, ask the editor to link the existing mention.",
                    }
                )
    coverage["Unlinked brand mentions"] = (
        f"{verified} of {min(len(candidates), 3)} sampled search pages could be checked with complete HTML link evidence."
    )
