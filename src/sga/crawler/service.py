import asyncio
import hashlib
import logging
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError
from selectolax.lexbor import LexborHTMLParser

from sga.config import Settings
from sga.crawler.errors import CrawlRequestError, DnsRejected, UrlRejected
from sga.crawler.schemas import (
    ContentBlockEvidence,
    CrawlFailure,
    CrawlFailureCode,
    CrawlRequest,
    CrawlResponse,
    HeadingEvidence,
    HeadingTag,
    ImageEvidence,
    LinkEvidence,
    PageEvidence,
    RedirectEvidence,
    StructuredMarkupEvidence,
    StructuredMarkupFormat,
)
from sga.crawler.transport import PinnedHttpxTransport
from sga.crawler.urls import (
    ALLOWED_HOSTS,
    AddressResolver,
    canonicalize_url,
    parse_authorized_url,
    resolve_public_addresses,
    system_resolve,
)

logger = logging.getLogger(__name__)
HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)
HEADING_TAGS: dict[str, HeadingTag] = {
    "h1": "h1",
    "h2": "h2",
    "h3": "h3",
    "h4": "h4",
    "h5": "h5",
    "h6": "h6",
}
MAX_REDIRECTS = 5
MAX_LINKS = 200
MAX_IMAGES = 100
MAX_HEADINGS = 100
MAX_TEXT_CHARS = 20_000
ROBOTS_MAX_BYTES = 64_000
MAX_SITEMAP_FILES = 5
MAX_SITEMAP_URLS = 2_000
MAX_CACHE_ENTRIES = 32
ROBOTS_DIRECTIVES = {
    "allow",
    "crawl-delay",
    "disallow",
    "request-rate",
    "sitemap",
    "user-agent",
}
HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
HIDDEN_STYLE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FetchedPage:
    requested_url: str
    url: str
    status: int
    headers: httpx.Headers
    body: bytes
    redirects: list[RedirectEvidence]


class WebsiteCrawler:
    def __init__(
        self,
        settings: Settings,
        resolver: AddressResolver = system_resolve,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.resolver = resolver
        self.transport = transport
        self._request_semaphore = asyncio.Semaphore(2)
        self._cache: dict[tuple[str, int, int], tuple[float, CrawlResponse]] = {}
        self._cache_lock = Lock()

    async def crawl(self, request: CrawlRequest) -> CrawlResponse:
        start_time = time.perf_counter()
        start_url = canonicalize_url(request.url)
        cache_key = (start_url, request.max_pages, request.max_depth)
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached.model_copy(update={"cached": True})

        state = _CrawlState()
        robots: dict[str, RobotFileParser] = {}
        sitemap_sources: dict[str, list[str]] = {}
        visited: set[str] = set()
        pages: list[PageEvidence] = []
        failures: list[CrawlFailure] = []
        queue: deque[tuple[str, int]] = deque([(start_url, 0)])
        state.site_discovery_urls.add(start_url)
        transport = self.transport or PinnedHttpxTransport(max_connections=2)
        client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(self.settings.crawler_timeout_seconds),
            trust_env=False,
            follow_redirects=False,
            headers={"User-Agent": self.settings.crawler_user_agent},
        )

        async with client:
            try:
                async with asyncio.timeout(self.settings.crawler_total_timeout_seconds):
                    while queue and len(pages) < request.max_pages:
                        frontier: list[tuple[str, int]] = []
                        while queue and len(frontier) < min(
                            2, request.max_pages - len(pages)
                        ):
                            url, depth = queue.popleft()
                            normalized = canonicalize_url(url)
                            if normalized not in visited:
                                visited.add(normalized)
                                frontier.append((normalized, depth))
                        results = await asyncio.gather(
                            *(
                                self._crawl_one(
                                    client,
                                    self._request_semaphore,
                                    state,
                                    url,
                                    robots,
                                    sitemap_sources,
                                    failures,
                                )
                                for url, _ in frontier
                            )
                        )
                        for (url, depth), result in zip(frontier, results, strict=True):
                            if result is None:
                                continue
                            page, discovered = result
                            pages.append(page)
                            state.site_discovery_urls.update(discovered)
                            state.site_discovery_urls.update(state.sitemap_urls)
                            if depth < request.max_depth:
                                for target in [
                                    *state.sitemap_urls,
                                    *discovered,
                                ]:
                                    if (
                                        target not in visited
                                        and len(visited) < request.max_pages
                                    ):
                                        queue.append((target, depth + 1))
            except TimeoutError:
                failures.append(
                    CrawlFailure(
                        url=start_url,
                        code="timeout",
                        message="Maximum crawl duration exceeded; partial results returned.",
                    )
                )

        state.site_discovery_urls.update(state.sitemap_urls)
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        result = CrawlResponse(
            requested_url=start_url,
            pages=pages,
            failures=failures,
            sitemap_urls=[
                HTTP_URL_ADAPTER.validate_python(url)
                for url in sorted(set(state.sitemap_urls))[:MAX_SITEMAP_URLS]
            ],
            site_discovery_urls=[
                HTTP_URL_ADAPTER.validate_python(url)
                for url in sorted(state.site_discovery_urls)[:MAX_SITEMAP_URLS]
            ],
            request_count=state.request_count,
            elapsed_ms=elapsed_ms,
            completed_at=datetime.now(UTC),
        )
        self._log_result(result)
        if not failures and pages:
            self._set_cache(cache_key, result)
        return result

    async def _crawl_one(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        state: "_CrawlState",
        url: str,
        robots: dict[str, RobotFileParser],
        sitemap_sources: dict[str, list[str]],
        failures: list[CrawlFailure],
    ) -> tuple[PageEvidence, list[str]] | None:
        try:
            page_url = parse_authorized_url(url)
            host = page_url.hostname
            if host is None:
                raise UrlRejected("URL has no hostname")
            parser = await self._robots_parser(
                client,
                semaphore,
                state,
                host,
                robots,
                sitemap_sources,
            )
            if not parser.can_fetch(self.settings.crawler_user_agent, url):
                raise _KnownCrawlFailure(
                    "robots_disallowed",
                    "Access is disallowed by robots.txt.",
                )
            async with state.sitemap_lock:
                if host not in state.sitemap_hosts_processed:
                    state.sitemap_hosts_processed.add(host)
                    state.sitemap_urls.extend(
                        await self._read_sitemaps(
                            client,
                            semaphore,
                            state,
                            sitemap_sources.get(host, []),
                            parser,
                            failures,
                        )
                    )
            fetched = await self._fetch(
                client,
                semaphore,
                state,
                url,
                max_bytes=self.settings.crawler_max_response_bytes,
            )
            content_type = fetched.headers.get("content-type", "").split(";", 1)[0]
            if content_type.lower() not in HTML_CONTENT_TYPES:
                raise _KnownCrawlFailure(
                    "unsupported_content_type",
                    "Response is not HTML or XHTML.",
                )
            if fetched.status < 200 or fetched.status >= 500:
                raise _KnownCrawlFailure(
                    "http_error",
                    f"Page returned HTTP {fetched.status}.",
                    http_status=fetched.status,
                )
            page, links = self._extract(fetched)
            return page, links
        except UrlRejected as exc:
            failures.append(_failure(url, "url_rejected", str(exc)))
        except DnsRejected:
            failures.append(
                _failure(url, "dns_rejected", "Destination DNS address was rejected.")
            )
        except _KnownCrawlFailure as exc:
            failures.append(
                _failure(url, exc.code, exc.message, http_status=exc.http_status)
            )
        except httpx.TimeoutException:
            failures.append(_failure(url, "timeout", "Request timed out."))
        except httpx.RequestError:
            failures.append(_failure(url, "request_failed", "HTTP request failed."))
        except CrawlRequestError as exc:
            failures.append(_failure(url, "response_too_large", str(exc)))
        except (ValueError, ValidationError):
            failures.append(
                _failure(url, "parse_error", "HTML evidence could not be parsed.")
            )
        return None

    async def _robots_parser(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        state: "_CrawlState",
        hostname: str,
        cache: dict[str, RobotFileParser],
        sitemap_sources: dict[str, list[str]],
    ) -> RobotFileParser:
        existing = cache.get(hostname)
        if existing is not None:
            return existing

        robots_url = f"https://{hostname}/robots.txt"
        try:
            fetched = await self._fetch(
                client,
                semaphore,
                state,
                robots_url,
                max_bytes=ROBOTS_MAX_BYTES,
            )
        except (httpx.RequestError, DnsRejected, UrlRejected, CrawlRequestError) as exc:
            raise _KnownCrawlFailure(
                "robots_unavailable",
                "robots.txt could not be verified; access is denied.",
            ) from exc

        parser = RobotFileParser(robots_url)
        if fetched.status == 404:
            parser.parse([])
            sitemap_sources[hostname] = []
        elif 200 <= fetched.status < 300:
            try:
                content = fetched.body.decode("utf-8")
                _validate_robots_content(content)
            except UnicodeDecodeError as exc:
                raise _KnownCrawlFailure(
                    "robots_unavailable",
                    "robots.txt is not valid UTF-8; access is denied.",
                ) from exc
            except ValueError as exc:
                raise _KnownCrawlFailure(
                    "robots_unavailable",
                    "robots.txt could not be parsed; access is denied.",
                ) from exc
            parser.parse(content.splitlines())
            _prefer_specific_robots_rules(parser)
            sitemap_sources[hostname] = _robots_sitemap_locations(content)
        else:
            raise _KnownCrawlFailure(
                "robots_unavailable",
                "robots.txt could not be verified; access is denied.",
            )
        cache[hostname] = parser
        return parser

    async def _read_sitemaps(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        state: "_CrawlState",
        sitemap_sources: list[str],
        robots: RobotFileParser,
        failures: list[CrawlFailure],
    ) -> list[str]:
        pending = deque(dict.fromkeys(sitemap_sources))
        visited_sitemaps = state.sitemap_files_processed
        discovered_urls: list[str] = []
        file_limit_source: str | None = None
        while pending:
            source = pending.popleft()
            try:
                sitemap_url = canonicalize_url(source)
                if sitemap_url in visited_sitemaps:
                    continue
                if not robots.can_fetch(self.settings.crawler_user_agent, sitemap_url):
                    failures.append(
                        _failure(
                            sitemap_url,
                            "sitemap_unavailable",
                            "Sitemap access is disallowed by robots.txt.",
                        )
                    )
                    continue
                if len(visited_sitemaps) >= MAX_SITEMAP_FILES:
                    file_limit_source = source
                    break
                visited_sitemaps.add(sitemap_url)
                fetched = await self._fetch(
                    client,
                    semaphore,
                    state,
                    sitemap_url,
                    max_bytes=ROBOTS_MAX_BYTES,
                )
                if not 200 <= fetched.status < 300:
                    raise ValueError("Sitemap returned a non-success status")
                locations, child_sitemaps = _parse_sitemap(fetched.body)
                total_urls = len(set(state.sitemap_urls + discovered_urls + locations))
                if total_urls > MAX_SITEMAP_URLS:
                    raise ValueError("Sitemap URL limit exceeded")
                discovered_urls.extend(locations)
                for child in child_sitemaps:
                    if child not in visited_sitemaps and child not in pending:
                        pending.append(child)
            except (
                ValueError,
                ET.ParseError,
                CrawlRequestError,
                DnsRejected,
                UrlRejected,
                httpx.RequestError,
            ):
                failures.append(
                    _failure(
                        source,
                        "sitemap_unavailable",
                        "Sitemap could not be safely fetched or parsed.",
                    )
                )
        if file_limit_source is not None:
            failures.append(
                _failure(
                    file_limit_source,
                    "sitemap_unavailable",
                    "Sitemap file limit exceeded; discovery is incomplete.",
                )
            )
        return list(dict.fromkeys(discovered_urls))

    async def _fetch(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        state: "_CrawlState",
        url: str,
        *,
        max_bytes: int,
    ) -> FetchedPage:
        current = canonicalize_url(url)
        requested_url = current
        redirects: list[RedirectEvidence] = []
        redirect_targets = {current}
        for redirect_count in range(MAX_REDIRECTS + 1):
            parsed = parse_authorized_url(current)
            hostname = parsed.hostname
            if hostname is None:
                raise UrlRejected("URL has no hostname")
            addresses = await resolve_public_addresses(hostname, self.resolver)
            transport = client._transport
            pinned_backend = getattr(transport, "pinned_backend", None)
            if pinned_backend is not None:
                pinned_backend.set_pins(hostname, addresses)

            async with semaphore:
                state.request_count += 1
                async with client.stream(
                    "GET",
                    current,
                    headers={"Cookie": ""},
                ) as response:
                    if response.status_code in REDIRECT_STATUSES:
                        if redirect_count == MAX_REDIRECTS:
                            raise _KnownCrawlFailure(
                                "redirect_limit",
                                "Redirect limit exceeded.",
                            )
                        location = response.headers.get("location")
                        if not location:
                            raise _KnownCrawlFailure(
                                "redirect_missing_location",
                                "Redirect response omitted its target.",
                            )
                        target = canonicalize_url(urljoin(current, location))
                        if target in redirect_targets:
                            raise _KnownCrawlFailure(
                                "redirect_loop",
                                "Redirect loop detected.",
                            )
                        redirect_targets.add(target)
                        redirects.append(
                            RedirectEvidence(
                                source_url=HTTP_URL_ADAPTER.validate_python(current),
                                destination_url=HTTP_URL_ADAPTER.validate_python(
                                    target
                                ),
                                status_code=response.status_code,
                            )
                        )
                        current = target
                        continue

                    content_length = response.headers.get("content-length")
                    if content_length:
                        try:
                            if int(content_length) > max_bytes:
                                raise CrawlRequestError(
                                    "Response exceeded the configured byte limit."
                                )
                        except ValueError:
                            pass
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise CrawlRequestError(
                                "Response exceeded the configured byte limit."
                            )
                    return FetchedPage(
                        requested_url=requested_url,
                        url=current,
                        status=response.status_code,
                        headers=response.headers,
                        body=bytes(body),
                        redirects=redirects,
                    )
        raise _KnownCrawlFailure("redirect_limit", "Redirect limit exceeded.")

    def _extract(self, fetched: FetchedPage) -> tuple[PageEvidence, list[str]]:
        parser = LexborHTMLParser(fetched.body.decode("utf-8", errors="replace"))
        structured_data_markup, structured_data_markup_truncated = (
            _extract_structured_markup(parser, fetched.url)
        )
        for node in parser.css(
            "script, style, noscript, template, svg, iframe, canvas"
        ):
            node.decompose()

        title_nodes = parser.css("title")[:10]
        title_declarations = [_compact_text(node.text(), 500) for node in title_nodes]
        page_title = title_declarations[0] if title_declarations else None
        description_nodes = parser.css('meta[name="description" i]')[:10]
        meta_description_declarations = [
            _compact_text(node.attributes.get("content", ""), 2000)
            for node in description_nodes
        ]
        meta_description = (
            meta_description_declarations[0] if meta_description_declarations else None
        )
        canonical_nodes = parser.css('link[rel~="canonical" i]')[:10]
        canonical_declarations = [
            (node.attributes.get("href") or "")[:2048] for node in canonical_nodes
        ]
        canonical_node = canonical_nodes[0] if canonical_nodes else None
        canonical_url = _optional_http_url(
            urljoin(
                fetched.url,
                (canonical_node.attributes.get("href") or ""),
            )
            if canonical_node
            else None
        )
        meta_robots: list[str] = []
        for node in parser.css('meta[name="robots" i], meta[name="googlebot" i]'):
            content = node.attributes.get("content") or ""
            for match in re.finditer(r"[^,]+", content):
                cleaned = match.group().strip()
                if cleaned:
                    meta_robots.append(cleaned.lower()[:100])
                if len(meta_robots) == 40:
                    break
            if len(meta_robots) >= 40:
                break

        heading_nodes = parser.css("h1, h2, h3, h4, h5, h6")[:MAX_HEADINGS]
        heading_elements: list[HeadingEvidence] = []
        for node in heading_nodes:
            tag = HEADING_TAGS.get(node.tag or "")
            if tag is None:
                continue
            heading_elements.append(
                HeadingEvidence(
                    tag=tag,
                    text=_compact_text(node.text(), 500),
                )
            )
        headings = [heading.text for heading in heading_elements if heading.text]
        links: list[LinkEvidence] = []
        discovered: list[str] = []
        link_nodes = parser.css("a[href]")
        context_cache: dict[int, str] = {}
        for node in link_nodes[:MAX_LINKS]:
            href = node.attributes.get("href") or ""
            absolute = _safe_http_url(urljoin(fetched.url, href))
            if absolute is None:
                continue
            parent = node.parent
            context = ""
            if parent is not None and parent.tag in {"p", "li", "figcaption"}:
                context_key = id(parent)
                if context_key not in context_cache:
                    context_cache[context_key] = _compact_text(
                        parent.text(separator=" ", strip=True), 1000
                    )
                context = context_cache[context_key]
            destination = (
                "internal"
                if urlsplit(str(absolute)).hostname in ALLOWED_HOSTS
                else "outbound"
            )
            link = LinkEvidence(
                url=absolute,
                anchor_text=_compact_text(node.text(), 1000),
                destination=destination,
                rel=_tokens(node.attributes.get("rel") or ""),
                target=(node.attributes.get("target") or "")[:50] or None,
                raw_destination=href[:2048],
                image_alt_text=_image_alt_text(node) or None,
                aria_label=_compact_text(node.attributes.get("aria-label") or "", 1000)
                or None,
                title_text=_compact_text(node.attributes.get("title") or "", 1000)
                or None,
                context=context or None,
            )
            links.append(link)
            if destination == "internal" and urlsplit(str(absolute)).scheme == "https":
                try:
                    target = canonicalize_url(str(absolute))
                except UrlRejected:
                    continue
                if target != canonicalize_url(fetched.url):
                    discovered.append(target)

        images: list[ImageEvidence] = []
        for node in parser.css("img[src]")[:MAX_IMAGES]:
            src = node.attributes.get("src") or ""
            absolute = _safe_http_url(urljoin(fetched.url, src))
            if absolute is not None:
                alt = node.attributes.get("alt")
                images.append(
                    ImageEvidence(
                        url=absolute,
                        alt=_compact_text(alt, 1000) if alt is not None else None,
                    )
                )

        main_node = parser.css_first("main")
        main_content_source = "main"
        if main_node is None:
            main_node = parser.css_first("article")
            main_content_source = "article"
        if main_node is None:
            main_node = parser.css_first('[role="main"]')
            main_content_source = "role_main"
        if main_node is None:
            main_node = parser.body
            main_content_source = "body"
        content_blocks: list[ContentBlockEvidence] = []
        if main_node is not None:
            for node in main_node.css("[hidden], [aria-hidden='true']"):
                node.decompose()
            for node in main_node.css("[style]"):
                if HIDDEN_STYLE.search(node.attributes.get("style") or ""):
                    node.decompose()
            main_text = _compact_text(
                main_node.text(separator=" ", strip=True), MAX_TEXT_CHARS
            )
            for node in main_node.css("p")[:30]:
                text = _compact_text(node.text(), MAX_TEXT_CHARS)
                if text:
                    normalized_block = " ".join(
                        unicodedata.normalize("NFKC", text).casefold().split()
                    )
                    content_blocks.append(
                        ContentBlockEvidence(
                            kind="paragraph",
                            fingerprint=hashlib.sha256(
                                normalized_block.encode("utf-8")
                            ).hexdigest(),
                            excerpt=text[:180],
                            word_count=len(text.split()),
                        )
                    )
        else:
            main_text = ""
            main_content_source = "body"

        page = PageEvidence(
            final_url=HTTP_URL_ADAPTER.validate_python(fetched.url),
            http_status=fetched.status,
            requested_url=HTTP_URL_ADAPTER.validate_python(fetched.requested_url),
            redirects=fetched.redirects,
            page_title=page_title or None,
            meta_description=meta_description or None,
            title_declarations=title_declarations,
            meta_description_declarations=meta_description_declarations,
            metadata_declarations_available=True,
            headings=headings,
            heading_elements=heading_elements,
            heading_structure_available=True,
            canonical_url=canonical_url,
            canonical_declarations=canonical_declarations,
            meta_robots=meta_robots,
            internal_links=[link for link in links if link.destination == "internal"],
            outbound_links=[link for link in links if link.destination == "outbound"],
            images=images,
            main_text=main_text,
            word_count=len(main_text.split()),
            main_content_available=main_node is not None,
            main_content_source=main_content_source,
            content_blocks=content_blocks,
            content_blocks_available=main_node is not None,
            structured_data_markup=structured_data_markup,
            structured_data_extraction_available=True,
            structured_data_markup_truncated=structured_data_markup_truncated,
            link_evidence_available=True,
            link_evidence_complete=len(link_nodes) <= MAX_LINKS,
            fetched_at=datetime.now(UTC),
            content_fingerprint=hashlib.sha256(fetched.body).hexdigest(),
        )
        return page, list(dict.fromkeys(discovered))

    def _get_cache(self, key: tuple[str, int, int]) -> CrawlResponse | None:
        if self.settings.crawler_cache_ttl_seconds <= 0:
            return None
        now = time.monotonic()
        with self._cache_lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            expires_at, response = entry
            if expires_at <= now:
                del self._cache[key]
                return None
            return deepcopy(response)

    def _set_cache(self, key: tuple[str, int, int], response: CrawlResponse) -> None:
        if self.settings.crawler_cache_ttl_seconds <= 0:
            return
        with self._cache_lock:
            now = time.monotonic()
            expired_keys = [
                cache_key
                for cache_key, (expires_at, _) in self._cache.items()
                if expires_at <= now
            ]
            for cache_key in expired_keys:
                del self._cache[cache_key]
            if key not in self._cache and len(self._cache) >= MAX_CACHE_ENTRIES:
                oldest_key = min(
                    self._cache,
                    key=lambda cache_key: self._cache[cache_key][0],
                )
                del self._cache[oldest_key]
            self._cache[key] = (
                now + self.settings.crawler_cache_ttl_seconds,
                deepcopy(response),
            )

    @staticmethod
    def _log_result(result: CrawlResponse) -> None:
        logger.info(
            "website_crawl_completed",
            extra={
                "event": "website_crawl_completed",
                "request_count": result.request_count,
                "page_count": len(result.pages),
                "failure_count": len(result.failures),
                "elapsed_ms": round(result.elapsed_ms, 2),
            },
        )


class _KnownCrawlFailure(Exception):
    def __init__(
        self,
        code: CrawlFailureCode,
        message: str,
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code: CrawlFailureCode = code
        self.message = message
        self.http_status = http_status


class _CrawlState:
    def __init__(self) -> None:
        self.request_count = 0
        self.sitemap_hosts_processed: set[str] = set()
        self.sitemap_files_processed: set[str] = set()
        self.sitemap_urls: list[str] = []
        self.site_discovery_urls: set[str] = set()
        self.sitemap_lock = asyncio.Lock()


def _failure(
    url: str,
    code: CrawlFailureCode,
    message: str,
    *,
    http_status: int | None = None,
) -> CrawlFailure:
    return CrawlFailure(
        url=url,
        code=code,
        message=message[:300],
        http_status=http_status,
    )


def _extract_structured_markup(
    parser: LexborHTMLParser,
    source_page_url: str,
) -> tuple[list[StructuredMarkupEvidence], bool]:
    result: list[StructuredMarkupEvidence] = []
    total_bytes = 0
    truncated = False

    def append_candidate(format_name: StructuredMarkupFormat, markup: str) -> None:
        nonlocal total_bytes, truncated
        encoded = markup.encode("utf-8")
        if (
            len(result) >= 40
            or len(markup) > 20_000
            or total_bytes + len(encoded) > 100_000
        ):
            truncated = True
            return
        block_index = len(result)
        digest = hashlib.sha256(
            (f"{format_name}\0{block_index}\0{source_page_url}\0{markup}").encode()
        ).hexdigest()[:16]
        result.append(
            StructuredMarkupEvidence(
                format=format_name,
                block_index=block_index,
                source_page_url=HTTP_URL_ADAPTER.validate_python(source_page_url),
                source_ref=f"markup-{digest}",
                markup=markup,
            )
        )
        total_bytes += len(encoded)

    for node in parser.css("script[type]"):
        content_type = (node.attributes.get("type") or "").split(";", 1)[0]
        if content_type.strip().casefold() == "application/ld+json":
            if len(result) >= 40:
                truncated = True
            else:
                append_candidate("json_ld", node.text())

    selectors: tuple[tuple[StructuredMarkupFormat, str, str], ...] = (
        ("microdata", "[itemscope]", "itemscope"),
        ("rdfa", "[typeof]", "typeof"),
    )
    for format_name, selector, marker in selectors:
        for node in parser.css(selector):
            parent = node.parent
            nested = False
            while parent is not None:
                if marker in parent.attributes:
                    nested = True
                    break
                parent = parent.parent
            if not nested:
                if len(result) >= 40:
                    truncated = True
                    continue
                fragment = node.html
                if fragment is not None:
                    append_candidate(format_name, fragment)
    return result, truncated


def _image_alt_text(node: Any) -> str:
    values: list[str] = []
    for image in node.css("img"):
        alt = image.attributes.get("alt")
        if alt is not None:
            values.append(alt)
    return _compact_text(" ".join(values), 1000)


def _compact_text(value: str | None, max_chars: int = 1000) -> str:
    if not value:
        return ""
    return " ".join(value.split())[:max_chars]


def _tokens(value: str) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\S+", value):
        token = match.group().lower()[:50]
        if token not in seen:
            tokens.append(token)
            seen.add(token)
        if len(tokens) == 20:
            break
    return tokens


def _validate_robots_content(content: str) -> None:
    group_has_user_agent = False
    for line in content.splitlines():
        directive_line = line.partition("#")[0].strip()
        if not directive_line:
            continue
        name, separator, value = directive_line.partition(":")
        directive = name.strip().lower()
        if not separator or directive not in ROBOTS_DIRECTIVES:
            raise ValueError("Unrecognized robots directive")
        if directive == "user-agent":
            if not value.strip():
                raise ValueError("Robots user-agent cannot be empty")
            group_has_user_agent = True
        elif directive in {"allow", "disallow"} and not group_has_user_agent:
            raise ValueError("Robots rules must follow a user-agent")


def _robots_sitemap_locations(content: str) -> list[str]:
    locations: list[str] = []
    for line in content.splitlines():
        directive_line = line.partition("#")[0].strip()
        name, separator, value = directive_line.partition(":")
        if separator and name.strip().lower() == "sitemap" and value.strip():
            locations.append(value.strip())
    return list(dict.fromkeys(locations))


def _prefer_specific_robots_rules(parser: RobotFileParser) -> None:
    entries = [*parser.entries]
    if parser.default_entry is not None:
        entries.append(parser.default_entry)
    for entry in entries:
        entry.rulelines.sort(
            key=lambda rule: (
                len((rule.path or "").replace("*", "").rstrip("$")),
                rule.allowance,
            ),
            reverse=True,
        )


def _parse_sitemap(content: bytes) -> tuple[list[str], list[str]]:
    if len(content) > ROBOTS_MAX_BYTES:
        raise ValueError("Sitemap exceeded the configured byte limit")
    try:
        xml_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Sitemap must be UTF-8 encoded") from exc
    upper_content = xml_content.upper()
    if "<!DOCTYPE" in upper_content or "<!ENTITY" in upper_content:
        raise ValueError("Sitemap document types and entities are not permitted")

    root = ET.fromstring(xml_content)
    root_name = root.tag.rsplit("}", 1)[-1].lower()
    if root_name not in {"urlset", "sitemapindex"}:
        raise ValueError("Sitemap root element is unsupported")

    locations: list[str] = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() != "loc" or not element.text:
            continue
        location = element.text.strip()
        if not location:
            continue
        try:
            normalized = canonicalize_url(location)
        except UrlRejected:
            continue
        locations.append(normalized)
        if len(locations) > MAX_SITEMAP_URLS:
            raise ValueError("Sitemap URL limit exceeded")

    if root_name == "urlset":
        return list(dict.fromkeys(locations)), []
    return [], list(dict.fromkeys(locations))


def _safe_http_url(value: str) -> AnyHttpUrl | None:
    if len(value) > 2048:
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        return HTTP_URL_ADAPTER.validate_python(value)
    except (ValueError, ValidationError):
        return None


def _optional_http_url(value: str | None) -> AnyHttpUrl | None:
    if value is None:
        return None
    return _safe_http_url(value)
