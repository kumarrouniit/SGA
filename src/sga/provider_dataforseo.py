"""Bounded DataForSEO adapters. Paid requests require explicit local opt-in."""

import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx

from sga.automatic_sources import SourceUnavailable
from sga.backlink_audit.schemas import BacklinkAuditRequest, BacklinkEvidence
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorBusinessProfile,
    CompetitorCandidate,
    CompetitorPageEvidence,
)
from sga.crawler.errors import CrawlError
from sga.crawler.schemas import CrawlRequest
from sga.crawler.urls import ALLOWED_HOSTS, active_hosts, provider_crawl_host
from sga.search_markets import EUROPEAN_MARKETS


class DataForSEO:
    def __init__(self, settings, transport=None):
        self.settings = settings
        self.transport = transport
        self.recorded_costs = []
        self.backlink_collection = {}
        self.competitor_collection = {}

    async def _items(self, path, task):
        settings = self.settings
        if not settings.dataforseo_login or not settings.dataforseo_password:
            raise SourceUnavailable(
                "DataForSEO API credentials are not configured. Connect a provider in the private terminal."
            )
        if not settings.dataforseo_paid_requests_enabled:
            raise SourceUnavailable(
                "DataForSEO paid requests are disabled. Explicit local opt-in is required before provider charges can occur."
            )
        auth = (
            settings.dataforseo_login.get_secret_value(),
            settings.dataforseo_password.get_secret_value(),
        )
        async with httpx.AsyncClient(
            timeout=60,
            trust_env=False,
            follow_redirects=False,
            transport=self.transport,
            auth=auth,
        ) as client:
            try:
                async with client.stream(
                    "POST", "https://api.dataforseo.com/v3/" + path, json=[task]
                ) as response:
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 8_000_000:
                            raise SourceUnavailable(
                                "DataForSEO response exceeded the collection limit."
                            )
            except httpx.HTTPError:
                raise SourceUnavailable(
                    "DataForSEO request failed. No automatic paid retry was made."
                ) from None
        try:
            result = json.loads(body)
            if not isinstance(result, dict):
                raise TypeError("Invalid provider envelope")
            if result.get("status_code") == 40104:
                raise SourceUnavailable(
                    "DataForSEO account verification is required (40104). Complete verification at https://app.dataforseo.com/ before requesting data."
                )
            if response.status_code != 200:
                raise SourceUnavailable(
                    f"DataForSEO returned HTTP {response.status_code} (provider status {result.get('status_code') if isinstance(result.get('status_code'), int) else 'unknown'}). Check provider access and account readiness."
                )
            self.recorded_costs.append(result.get("cost"))
            tasks = result["tasks"]
            if (
                result["status_code"] != 20000
                or len(tasks) != 1
                or tasks[0]["status_code"] != 20000
            ):
                code = (
                    tasks[0].get("status_code")
                    if len(tasks) == 1
                    else result.get("status_code")
                )
                self.competitor_collection["provider_status"] = (
                    code if isinstance(code, int) else None
                )
                if code == 40101:
                    raise SourceUnavailable(
                        "DataForSEO search-engine processing failed (provider status 40101). No search results were returned; no automatic paid retry was made."
                    )
                raise SourceUnavailable(
                    f"DataForSEO rejected the task (provider status {tasks[0].get('status_code') if len(tasks) == 1 else result.get('status_code')}). Check credentials, balance and endpoint access."
                )
            results = tasks[0]["result"]
            if not results:
                raise SourceUnavailable(
                    "DataForSEO returned no result set; collection is unavailable, not evidence of no issues."
                )
            items = results[0].get("items") or []
            if (
                not isinstance(items, list)
                or len(items) > task.get("limit", 100)
                or not all(isinstance(item, dict) for item in items)
            ):
                raise SourceUnavailable(
                    "DataForSEO returned invalid or excessive records."
                )
            return items
        except (KeyError, TypeError, ValueError):
            reason = (
                f"DataForSEO returned HTTP {response.status_code} with an invalid result envelope."
                if response.status_code != 200
                else "DataForSEO returned an invalid result envelope."
            )
            raise SourceUnavailable(reason) from None

    async def backlink_rows(self, target, *, limit=100):
        return await self._items(
            "backlinks/backlinks/live",
            {"target": target, "limit": limit, "mode": "one_per_domain"},
        )

    async def backlinks(self, url):
        rows = await self.backlink_rows(urlsplit(url).hostname)
        now = datetime.now(UTC)
        observations = []
        excluded = 0
        unsupported = 0
        for item in rows:
            try:
                destination = urlsplit(str(item.get("url_to", "")))
                if destination.hostname not in active_hosts():
                    excluded += 1
                    continue
                supported = (
                    destination.scheme == "https"
                    and destination.port in (None, 443)
                    and destination.username is None
                    and destination.password is None
                )
            except ValueError:
                supported = False
            if not supported:
                unsupported += 1
                continue
            try:
                # Provider timestamps are not independent verification.
                last = (
                    datetime.fromisoformat(item["last_seen"])
                    if item.get("last_seen")
                    else now
                )
                if last.tzinfo is None:
                    last = last.replace(tzinfo=UTC)
                observations.append(
                    BacklinkEvidence(
                        source_page_url=item["url_from"],
                        destination_url=item["url_to"],
                        anchor_text=item.get("anchor"),
                        rel_attributes=item.get("attributes") or [],
                        observation_timestamp=last,
                        provider_name="DataForSEO",
                        data_origin="provider_export",
                        import_timestamp=now,
                        verification_status="provider_reported",
                    )
                )
            except (KeyError, ValueError, TypeError):
                raise SourceUnavailable(
                    "DataForSEO backlink records failed evidence validation; they were not treated as absent links."
                ) from None
        self.backlink_collection = {
            "provider_records": len(rows),
            "excluded_out_of_property_records": excluded,
            "unsupported_destination_records": unsupported,
            "accepted_records": len(observations),
        }
        if not observations:
            raise SourceUnavailable(
                f"DataForSEO returned {len(rows)} backlink records. {excluded} were outside the assigned property and {unsupported} had unsupported destinations. No in-scope observations were available for analysis. This does not establish that the website has no backlinks."
            )
        return BacklinkAuditRequest(audited_at=now, observations=observations)

    async def competitors(
        self, url, evidence, crawler, *, location_code=None, discovery=None
    ):
        location_code = location_code or self.settings.dataforseo_location_code
        if not location_code:
            raise SourceUnavailable(
                "Choose the DataForSEO search location code before competitor discovery; the target market is not inferred from your Mac location."
            )
        host = urlsplit(url).hostname
        use_serp = location_code in EUROPEAN_MARKETS
        if discovery is not None:
            rows = [
                {"domain": item["domain"]}
                for item in discovery.get("homepages", [])
                if item.get("domain")
            ]
        elif use_serp:
            rows = []
        else:
            rows = await self._items(
                "dataforseo_labs/google/competitors_domain/live",
                {
                    "target": host,
                    "location_code": location_code,
                    "language_code": "en",
                    "limit": 3,
                },
            )
        self.competitor_collection = {
            "provider_candidates": len(rows),
            "homepages": [],
            "discovery_source": (
                "DataForSEO live organic search"
                if use_serp
                else "DataForSEO domain overlap"
            ),
            "location_code": location_code,
        }
        candidates = (
            []
            if discovery is not None
            else await self._competitor_homepages(rows, crawler, host)
        )
        if discovery is not None:
            self.competitor_collection.update(
                provider_candidates=discovery.get("provider_candidates", len(rows)),
                homepages=list(discovery.get("homepages", [])),
                discovery_reused=True,
            )
        if not candidates:
            query = _homepage_search_query(evidence, host)
            if (
                discovery is not None
                and discovery.get("serp_results")
                and discovery.get("search_query") == query
            ):
                serp_rows = discovery["serp_results"]
                self.competitor_collection["serp_reused"] = True
            else:
                serp_rows = await self._items(
                    "serp/google/organic/live/advanced",
                    {
                        "keyword": query,
                        "location_code": location_code,
                        "language_code": "en",
                        "device": "desktop",
                        "depth": 10,
                    },
                )
            self.competitor_collection["serp_observed_at"] = (discovery.get("serp_observed_at") if self.competitor_collection.get("serp_reused") else datetime.now(UTC).isoformat())
            self.competitor_collection["serp_results"] = [
                {k: row.get(k) for k in ("type", "domain", "url", "breadcrumb", "title", "description", "rank_group")}
                for row in serp_rows[:100]
            ]
            organic = _organic_discovery_rows(serp_rows)
            self.competitor_collection.update(
                search_query=query,
                fallback_source="DataForSEO live organic search",
                fallback_candidates=len(organic),
                fallback_domains=[str(r["domain"]) for r in organic[:10]],
            )
            candidates = await self._competitor_homepages(organic, crawler, host)
        if not candidates:
            raise SourceUnavailable(
                "No discovered competitor homepage could be safely collected. Review provider coverage, robots rules and redirects."
            )
        if not evidence.pages:
            raise SourceUnavailable(
                "First-party page evidence is required before competitor comparison."
            )
        primary = evidence.pages[:10]
        scoped = evidence.model_copy(
            update={
                "requested_url": str(primary[0].requested_url or primary[0].final_url),
                "pages": primary,
            }
        )
        topic = (primary[0].page_title or "Observed website content")[:100]
        return CompetitorAuditRequest(
            homepage_comparison_only=True,
            audited_at=datetime.now(UTC),
            guava_crawl_evidence=scoped,
            guava_service_page_urls=[p.final_url for p in primary],
            target_services=[topic],
            target_audiences=["Not supplied; requires business-context review"],
            target_markets=[
                "Not supplied; provider location is a discovery filter only"
            ],
            candidates=candidates,
        )

    async def _competitor_homepages(self, rows, crawler, host):
        candidates = []
        collected = self.competitor_collection["homepages"]
        seen = set()
        for item in rows[:10]:
            if len(candidates) == 3:
                break
            domain = str(item.get("domain", "")).lower()
            normalized = domain.removeprefix("www.")
            if normalized in seen:
                continue
            seen.add(normalized)
            if (
                domain in ALLOWED_HOSTS
                or domain in active_hosts()
                or domain.removeprefix("www.") == host.removeprefix("www.")
            ):
                continue
            try:
                with provider_crawl_host(domain):
                    crawled = await crawler.crawl(
                        CrawlRequest(
                            url="https://" + domain + "/", max_pages=1, max_depth=0
                        )
                    )
                base_host = domain.removeprefix("www.")
                allowed = {base_host, "www." + base_host}
                # A sitemap/auxiliary failure does not invalidate a fetched homepage.
                # The crawler still enforces robots, public DNS pinning and TLS.
                page = next(
                    (
                        p
                        for p in crawled.pages
                        if 200 <= p.http_status < 300
                        and urlsplit(str(p.final_url)).hostname in allowed
                        and p.main_text.strip()
                    ),
                    None,
                )
                if page is None:
                    collected.append(
                        {
                            "domain": domain,
                            "status": "unavailable",
                            "page_responses": len(crawled.pages),
                            "auxiliary_failures": len(crawled.failures),
                            "reason": "No successful in-scope page with extracted text.",
                        }
                    )
                    continue
                candidates.append(
                    CompetitorCandidate(
                        candidate_id="provider-"
                        + hashlib.sha256(domain.encode()).hexdigest()[:16],
                        name=domain,
                        homepage_url="https://"
                        + urlsplit(str(page.final_url)).hostname
                        + "/",
                        profile=CompetitorBusinessProfile(),
                        pages=[
                            CompetitorPageEvidence(
                                evidence_id="homepage-"
                                + hashlib.sha256(domain.encode()).hexdigest()[:16],
                                url=page.final_url,
                                observed_at=page.fetched_at,
                                source_name="DataForSEO discovery + SGA public robots-respecting crawl",
                                page_type="unknown",
                                title=page.page_title or "",
                                headings=page.headings,
                                main_text=page.main_text,
                                extraction_complete=False,
                            )
                        ],
                    )
                )
                collected.append(
                    {
                        "domain": domain,
                        "status": "collected",
                        "url": str(page.final_url),
                        "http_status": page.http_status,
                        "auxiliary_failures": len(crawled.failures),
                        "extraction_complete": False,
                    }
                )
            except (CrawlError, ValueError, StopIteration):
                collected.append(
                    {
                        "domain": domain,
                        "status": "unavailable",
                        "reason": "Public crawl or typed evidence validation did not complete.",
                    }
                )
                continue
        return candidates


def _homepage_search_query(evidence, host):
    if not evidence.pages:
        raise SourceUnavailable(
            "First-party homepage evidence is required for market search."
        )
    page = evidence.pages[0]
    # Brand-only title segments are common; consider every segment and heading.
    topics = [*re.split(r"[|—–]", page.page_title or ""), *page.headings]
    for topic in topics:
        topic = re.sub(
            r"(?i)guava\s*trees|\b(?:usa|india|dubai|uae|saudi|arabia)\b", " ", topic
        )
        words = re.findall(r"[\w]+", topic, re.UNICODE)[:12]
        if len(words) >= 2:
            return " ".join(words)[:160]
    raise SourceUnavailable(
        "Homepage did not provide a usable service phrase for market discovery."
    )


def _organic_discovery_rows(rows):
    organic = []
    for row in rows:
        if row.get("type") != "organic" or not row.get("domain"):
            continue
        domain = str(row["domain"]).lower()
        url = row.get("url")
        if domain.removeprefix("www.") == "google.com":
            try:
                query = parse_qs(urlsplit(str(url or "")).query)
            except ValueError:
                continue
            breadcrumb = str(row.get("breadcrumb") or "").split(" › ", 1)[0].split()
            targets = [
                *query.get("q", []),
                *query.get("url", []),
                *breadcrumb[:1],
            ]
            domain = ""
            for target in targets:
                try:
                    parsed = urlsplit(target if "://" in target else "https://" + target)
                except ValueError:
                    continue
                if (
                    parsed.scheme in {"http", "https"}
                    and parsed.hostname
                    and "." in parsed.hostname
                    and parsed.hostname.removeprefix("www.") != "google.com"
                    and not parsed.username
                    and not parsed.password
                ):
                    domain = parsed.hostname.lower()
                    url = parsed.geturl()
                    break
        if domain:
            organic.append({**row, "domain": domain, "url": url})
    return organic
