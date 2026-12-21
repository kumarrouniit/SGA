import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import AnyHttpUrl, ValidationError

from sga.crawler.schemas import CrawlFailure, CrawlResponse, PageEvidence
from sga.technical_audit.schemas import (
    FindingEvidence,
    TechnicalAuditResponse,
    TechnicalFinding,
    UnavailableCheck,
)

logger = logging.getLogger(__name__)
NO_TIMESTAMP = datetime(1970, 1, 1, tzinfo=UTC)
GENERIC_ANCHORS = frozenset({"click here", "read more", "learn more", "here"})
TITLE_SHORT = 15
TITLE_LONG = 60
DESCRIPTION_SHORT = 50
DESCRIPTION_LONG = 160
FindingStatus = Literal["verified", "advisory", "unverified"]
FindingPriority = Literal["critical", "high", "medium", "low", "info"]


def _google_robots_header_rules(headers: list[str]) -> set[str]:
    rules = set()
    for header in headers:
        agent = ""
        for entry in header.lower().split(","):
            directive = entry.strip()
            prefix, separator, value = directive.partition(":")
            prefix = prefix.strip()
            if separator and re.fullmatch(r"[a-z][a-z0-9_-]*", prefix):
                if prefix in {
                    "max-snippet",
                    "max-image-preview",
                    "max-video-preview",
                    "unavailable_after",
                }:
                    continue
                agent = prefix
                directive = value.strip()
            if agent in {"", "googlebot"} and directive in {
                "index",
                "all",
                "noindex",
                "nofollow",
                "none",
            }:
                rules.add(directive)
    return rules


HTTP_REVIEW = {
    403: (
        "Access denied. Google treats a persistent 403 as unavailable content and may drop the URL over time.",
        "Confirm intended access and inspect authorization or firewall rules. Keep private resources protected",
    ),
    429: (
        "Rate limited. Google can slow crawling and retain previously indexed URLs temporarily. Persistent errors may lead to removal.",
        "Respect Retry-After, reduce request rate and review capacity before an authorized retry",
    ),
}


class TechnicalAuditEngine:
    """Runs bounded, deterministic checks over validated crawler evidence."""

    def analyze(self, crawl: CrawlResponse) -> TechnicalAuditResponse:
        started = time.perf_counter()
        pages = _unique_pages(crawl.pages)
        evidence_timestamp = _crawl_timestamp(crawl, pages)
        findings: dict[str, TechnicalFinding] = {}
        unavailable: dict[str, UnavailableCheck] = {}

        title_groups: dict[str, list[PageEvidence]] = defaultdict(list)
        description_groups: dict[str, list[PageEvidence]] = defaultdict(list)
        failed_urls: dict[str, list[CrawlFailure]] = defaultdict(list)
        redirected_urls: dict[str, list[PageEvidence]] = defaultdict(list)
        for failure in crawl.failures:
            normalized = _normalize_url(failure.url)
            if normalized:
                failed_urls[normalized].append(failure)
        for page in pages:
            for redirect in page.redirects:
                normalized = _normalize_url(str(redirect.source_url))
                if normalized:
                    redirected_urls[normalized].append(page)
            if 200 <= page.http_status < 300:
                title = _primary_title(page)
                description = _primary_description(page)
                if title:
                    title_groups[title.casefold()].append(page)
                if description:
                    description_groups[description.casefold()].append(page)

        for page in pages:
            self._analyze_page(
                page,
                findings,
                unavailable,
                evidence_timestamp,
            )
            self._analyze_duplicate_metadata(
                page, title_groups, description_groups, findings
            )
        self._analyze_failures(crawl.failures, findings, evidence_timestamp)
        self._analyze_sitemap_responses(
            crawl.sitemap_urls,
            pages,
            crawl.failures,
            findings,
            evidence_timestamp,
        )
        self._analyze_links(
            pages,
            failed_urls,
            redirected_urls,
            findings,
            unavailable,
            evidence_timestamp,
        )
        if not pages:
            _unavailable(
                unavailable,
                "PAGE_EVIDENCE",
                "No page evidence was supplied for page-level rules.",
            )
        if not crawl.robots_evidence:
            _unavailable(
                unavailable,
                "ROBOTS_TXT_POLICY",
                "The crawl response does not include robots.txt response content or parsed policy evidence.",
            )
        if not crawl.sitemap_documents:
            _unavailable(
                unavailable,
                "SITEMAP_COVERAGE",
                "No fetched, parsed sitemap documents are supplied; URL observations alone mean sitemap contents and consistency cannot be verified.",
            )
        else:
            _unavailable(
                unavailable,
                "SITEMAP_INDEX_COVERAGE",
                "Fetched sitemap declarations are available. Search-engine indexing and submission status require Search Console evidence and are not inferred from discovery.",
            )

        ordered_findings = sorted(
            findings.values(),
            key=lambda finding: (
                finding.rule_id,
                finding.affected_url,
                finding.issue_id,
            ),
        )
        unavailable_checks = sorted(
            unavailable.values(), key=lambda item: item.check_id
        )
        audited_at = evidence_timestamp
        response = TechnicalAuditResponse(
            audit_id=_stable_id(
                "AUDIT",
                _audit_evidence_digest(crawl),
            ),
            audited_at=audited_at,
            requested_url=crawl.requested_url,
            pages_audited=len(pages),
            findings=ordered_findings,
            unavailable_checks=unavailable_checks,
            summary=(
                f"Analyzed {len(pages)} unique page(s); found "
                f"{len(ordered_findings)} evidence-backed or advisory finding(s). "
                f"{len(unavailable_checks)} check(s) lack required evidence."
            ),
        )
        logger.info(
            "technical_seo_audit_completed",
            extra={
                "event": "technical_seo_audit_completed",
                "page_count": len(pages),
                "finding_count": len(ordered_findings),
                "unavailable_check_count": len(unavailable_checks),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response

    @staticmethod
    def _analyze_sitemap_responses(
        sitemap_urls: list[AnyHttpUrl],
        pages: list[PageEvidence],
        failures: list[CrawlFailure],
        findings: dict[str, TechnicalFinding],
        timestamp: datetime,
    ) -> None:
        observed_statuses: dict[str, int] = {}
        for page in pages:
            if 400 <= page.http_status < 600:
                for url in (page.requested_url, page.final_url):
                    normalized = _normalize_url(str(url)) if url else None
                    if normalized:
                        observed_statuses[normalized] = page.http_status
        for failure in failures:
            normalized = _normalize_url(failure.url)
            if (
                normalized
                and failure.code == "http_error"
                and failure.http_status is not None
            ):
                observed_statuses[normalized] = failure.http_status

        for sitemap_url in sitemap_urls:
            url = str(sitemap_url)
            normalized = _normalize_url(url)
            status = observed_statuses.get(normalized or "")
            if status is None:
                continue
            _add_finding(
                findings,
                rule_id="SITEMAP_URL_HTTP_ERROR_OBSERVED",
                url=url,
                status="verified",
                priority="medium" if status < 500 else "high",
                justification=(
                    "The sitemap lists this URL, and the same crawl contains "
                    f"direct evidence of HTTP {status}."
                ),
                title=f"Sitemap URL returned HTTP {status}",
                evidence=[
                    ("sitemap.url", url),
                    ("crawl.http_status", str(status)),
                ],
                recommendation=HTTP_REVIEW[status][1]
                if status in HTTP_REVIEW
                else (
                    "Verify whether the sitemap entry is intended to resolve; "
                    "update the sitemap or URL behavior only after confirming intent."
                ),
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "A single observed response does not establish whether the URL or status is intentional."
                ],
                acceptance=(
                    "Confirm the intended sitemap entry and verify its expected "
                    f"HTTP response; HTTP {status} was observed."
                ),
                discriminator=str(status),
            )

    def _analyze_page(
        self,
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        unavailable: dict[str, UnavailableCheck],
        timestamp: datetime,
    ) -> None:
        url = _affected_url(page)
        page_timestamp = page.fetched_at or timestamp
        status = page.http_status
        if status == 404:
            _add_finding(
                findings,
                rule_id="HTTP_404_OBSERVED",
                url=url,
                status="verified",
                priority="medium",
                justification=(
                    "A 404 is directly observed, but evidence does not establish "
                    "whether the URL is intended to exist."
                ),
                title="Observed HTTP 404",
                evidence=[("page.http_status", str(status))],
                recommendation=(
                    "Verify the intended URL and content owner before deciding "
                    "whether to restore, redirect, or retain this response."
                ),
                confidence=1.0,
                timestamp=page_timestamp,
                limitations=[
                    "HTTP 404 alone does not establish URL intent or SEO severity."
                ],
                acceptance="Confirm the intended URL behavior and test the final HTTP response.",
                discriminator=str(status),
            )
        elif 400 <= status < 500:
            _add_finding(
                findings,
                rule_id="HTTP_4XX_OBSERVED",
                url=url,
                status="verified",
                priority="medium",
                justification=HTTP_REVIEW[status][0]
                if status in HTTP_REVIEW
                else "The supplied crawl evidence records a client-error response.",
                title=f"Observed HTTP {status}",
                evidence=[("page.http_status", str(status))],
                recommendation=HTTP_REVIEW[status][1]
                if status in HTTP_REVIEW
                else (
                    "Review the requested resource and intended response; do not "
                    "change it without confirming the URL's purpose."
                ),
                confidence=1.0,
                timestamp=page_timestamp,
                limitations=[
                    "The audit cannot infer whether this response is intentional."
                ],
                acceptance=f"Verify the expected behavior and assert the intended HTTP status ({status} was observed).",
                discriminator=str(status),
            )
        elif 500 <= status < 600:
            _add_finding(
                findings,
                rule_id="HTTP_5XX_OBSERVED",
                url=url,
                status="verified",
                priority="high",
                justification="The supplied crawl evidence records a server-error response.",
                title=f"Observed HTTP {status}",
                evidence=[("page.http_status", str(status))],
                recommendation="Investigate server logs and reproduce the response before changing application behavior.",
                confidence=1.0,
                timestamp=page_timestamp,
                limitations=[
                    "A single observation does not establish duration or affected users."
                ],
                acceptance=f"Repeat the authorized request and assert a successful intended response instead of HTTP {status}.",
                discriminator=str(status),
            )

        self._analyze_redirects(page, findings, page_timestamp)
        self._analyze_metadata(page, findings, unavailable, page_timestamp)
        self._analyze_headings(page, findings, unavailable, page_timestamp)
        self._analyze_canonical(page, findings, page_timestamp)
        self._analyze_robots(page, findings, page_timestamp)
        _add_anchor_findings(page, findings, page_timestamp)

    @staticmethod
    def _analyze_redirects(
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        timestamp: datetime,
    ) -> None:
        if not page.redirects:
            if page.requested_url and _normalize_url(
                str(page.requested_url)
            ) != _normalize_url(str(page.final_url)):
                _add_finding(
                    findings,
                    rule_id="URL_CHANGED_WITHOUT_REDIRECT_TRACE",
                    url=str(page.requested_url),
                    status="unverified",
                    priority="low",
                    justification="Requested and final URLs differ, but no redirect-hop evidence was provided.",
                    title="URL changed without a redirect trace",
                    evidence=[
                        ("page.requested_url", str(page.requested_url)),
                        ("page.final_url", str(page.final_url)),
                    ],
                    recommendation="Collect the redirect response chain before assessing the URL change.",
                    confidence=0.5,
                    timestamp=timestamp,
                    limitations=[
                        "The provided evidence does not include redirect status codes or intermediate URLs."
                    ],
                    acceptance="Record each redirect source, destination, and response status during collection.",
                    discriminator="missing_redirects",
                )
            return
        expected_source = str(page.requested_url or page.redirects[0].source_url)
        chain_is_consistent = (
            _normalize_url(str(page.redirects[0].source_url))
            == _normalize_url(expected_source)
            and _normalize_url(str(page.redirects[-1].destination_url))
            == _normalize_url(str(page.final_url))
            and all(
                _normalize_url(str(previous.destination_url))
                == _normalize_url(str(current.source_url))
                for previous, current in pairwise(page.redirects)
            )
        )
        chain = [
            f"{redirect.status_code} {redirect.source_url} -> {redirect.destination_url}"
            for redirect in page.redirects
        ]
        if not chain_is_consistent:
            _add_finding(
                findings,
                rule_id="REDIRECT_TRACE_INCOMPLETE",
                url=expected_source,
                status="unverified",
                priority="low",
                justification="The supplied redirect hops do not form a complete trace from the requested to the final URL.",
                title="Redirect trace is incomplete or inconsistent",
                evidence=[
                    ("page.requested_url", expected_source),
                    ("page.final_url", str(page.final_url)),
                    ("page.redirects", " | ".join(chain)),
                ],
                recommendation="Collect and verify each redirect source, destination, and status before assessing the URL change.",
                confidence=0.5,
                timestamp=timestamp,
                limitations=[
                    "The evidence does not support a complete redirect-path conclusion."
                ],
                acceptance="Assert that captured redirect hops are contiguous and terminate at the observed final URL.",
                discriminator="|".join(chain),
            )
        _add_finding(
            findings,
            rule_id="URL_REDIRECT_OBSERVED",
            url=str(page.requested_url or page.redirects[0].source_url),
            status="advisory",
            priority="low",
            justification="Redirect behavior is observed; appropriateness depends on intended URL behavior.",
            title="Redirect destination observed",
            evidence=[("page.redirects", " | ".join(chain))],
            recommendation="Review whether each destination is intentional and preserves the requested resource.",
            confidence=1.0,
            timestamp=timestamp,
            limitations=[
                "Redirect evidence does not establish whether the destination is preferred."
            ],
            acceptance="Test each redirect response, destination, and final response against the approved URL map.",
            discriminator="|".join(chain),
        )
        if len(page.redirects) > 1:
            _add_finding(
                findings,
                rule_id="REDIRECT_CHAIN_OBSERVED",
                url=str(page.requested_url or page.redirects[0].source_url),
                status="verified",
                priority="low",
                justification="More than one redirect hop is directly present in the crawl trace.",
                title="Multiple redirect hops observed",
                evidence=[("page.redirects", " | ".join(chain))],
                recommendation="Review whether the chain can be safely shortened without changing intended behavior.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit does not determine whether the chain is intentional."
                ],
                acceptance="Verify that the approved source reaches its intended destination with the expected number of hops.",
                discriminator="|".join(chain),
            )

    @staticmethod
    def _analyze_metadata(
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        unavailable: dict[str, UnavailableCheck],
        timestamp: datetime,
    ) -> None:
        title_values = page.title_declarations or (
            [page.page_title] if page.page_title is not None else []
        )
        nonempty_titles = [value.strip() for value in title_values if value.strip()]
        if not nonempty_titles:
            _add_finding(
                findings,
                rule_id="TITLE_MISSING_OR_EMPTY",
                url=_affected_url(page),
                status="verified",
                priority="medium",
                justification="No non-empty title value is present in the page evidence.",
                title="Missing or empty title",
                evidence=[("page.title_declarations", _json_value(title_values))],
                recommendation="Review the page purpose and add one concise, descriptive title if appropriate.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit does not prescribe a keyword or guarantee ranking impact."
                ],
                acceptance="Verify the rendered HTML has one non-empty title that accurately describes the page.",
                discriminator="missing",
            )
        if any(not value.strip() for value in title_values) and nonempty_titles:
            _add_finding(
                findings,
                rule_id="TITLE_EMPTY_DECLARATION",
                url=_affected_url(page),
                status="verified",
                priority="low",
                justification="At least one title declaration is empty while another has content.",
                title="Empty title declaration observed",
                evidence=[("page.title_declarations", _json_value(title_values))],
                recommendation="Review the title elements and retain only the intended non-empty declaration.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The evidence does not identify browser or search-engine title selection."
                ],
                acceptance="Assert that the document contains one intended, non-empty title element.",
                discriminator=_json_value(title_values),
            )
        if nonempty_titles:
            title = nonempty_titles[0]
            if len(title) < TITLE_SHORT or len(title) > TITLE_LONG:
                _add_finding(
                    findings,
                    rule_id="TITLE_LENGTH_ADVISORY",
                    url=_affected_url(page),
                    status="advisory",
                    priority="info",
                    justification=f"Observed title length is {len(title)} characters; the configured advisory range is {TITLE_SHORT}-{TITLE_LONG}.",
                    title="Title length outside advisory range",
                    evidence=[("page.page_title", title)],
                    recommendation="Review title clarity and preview behavior; do not treat character count as a ranking rule.",
                    confidence=1.0,
                    timestamp=timestamp,
                    limitations=[
                        "Display width varies by characters and search-result layout."
                    ],
                    acceptance="Review the title in the target template and confirm it communicates the page topic.",
                    discriminator=f"{len(title)}:{title}",
                )

        description_values = page.meta_description_declarations or (
            [page.meta_description] if page.meta_description is not None else []
        )
        nonempty_descriptions = [
            value.strip() for value in description_values if value.strip()
        ]
        if not nonempty_descriptions:
            _add_finding(
                findings,
                rule_id="META_DESCRIPTION_MISSING_OR_EMPTY",
                url=_affected_url(page),
                status="advisory",
                priority="low",
                justification="No non-empty meta description value is present in the supplied page evidence.",
                title="Missing or empty meta description",
                evidence=[
                    (
                        "page.meta_description_declarations",
                        _json_value(description_values),
                    )
                ],
                recommendation="Consider a unique, accurate summary if it would help describe this page to visitors.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "A description may be rewritten or omitted in search results and is not a ranking guarantee."
                ],
                acceptance="Verify the page has the approved description, or document why it is intentionally omitted.",
                discriminator="missing",
            )
        if (
            any(not value.strip() for value in description_values)
            and nonempty_descriptions
        ):
            _add_finding(
                findings,
                rule_id="META_DESCRIPTION_EMPTY_DECLARATION",
                url=_affected_url(page),
                status="verified",
                priority="low",
                justification="An empty description declaration was observed alongside non-empty content.",
                title="Empty description declaration observed",
                evidence=[
                    (
                        "page.meta_description_declarations",
                        _json_value(description_values),
                    )
                ],
                recommendation="Review the description declarations and retain only the intended value.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The evidence does not establish which declaration a search engine would use."
                ],
                acceptance="Assert that the template emits only the intended meta description declaration.",
                discriminator=_json_value(description_values),
            )
        if nonempty_descriptions:
            description = nonempty_descriptions[0]
            if (
                len(description) < DESCRIPTION_SHORT
                or len(description) > DESCRIPTION_LONG
            ):
                _add_finding(
                    findings,
                    rule_id="META_DESCRIPTION_LENGTH_ADVISORY",
                    url=_affected_url(page),
                    status="advisory",
                    priority="info",
                    justification=f"Observed description length is {len(description)} characters; the configured advisory range is {DESCRIPTION_SHORT}-{DESCRIPTION_LONG}.",
                    title="Meta description length outside advisory range",
                    evidence=[("page.meta_description", description)],
                    recommendation="Review whether the description is concise and useful; this threshold is advisory only.",
                    confidence=1.0,
                    timestamp=timestamp,
                    limitations=[
                        "Search-result snippets vary and may use page content instead."
                    ],
                    acceptance="Review the summary in context and confirm it accurately describes the page.",
                    discriminator=f"{len(description)}:{description}",
                )
        if not page.metadata_declarations_available:
            _unavailable(
                unavailable,
                "MULTIPLE_METADATA_DECLARATIONS",
                "Legacy page evidence exposes only one title/description value; duplicate declarations within a page cannot be checked.",
            )

    @staticmethod
    def _analyze_headings(
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        unavailable: dict[str, UnavailableCheck],
        timestamp: datetime,
    ) -> None:
        if not page.heading_structure_available:
            _unavailable(
                unavailable,
                "HEADING_STRUCTURE",
                "Evidence does not include structured heading tags; H1 counts, empty headings, and level order are unverified.",
            )
            return
        url = _affected_url(page)
        h1s = [
            heading
            for heading in page.heading_elements
            if heading.tag == "h1" and heading.text.strip()
        ]
        if not h1s:
            _add_finding(
                findings,
                rule_id="H1_MISSING",
                url=url,
                status="verified",
                priority="low",
                justification="No non-empty H1 element is present in the extracted heading evidence.",
                title="No non-empty H1 observed",
                evidence=[("page.heading_elements", _heading_summary(page))],
                recommendation="Review the page structure and add a descriptive primary heading when appropriate.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=["A missing H1 alone does not establish a ranking impact."],
                acceptance="Verify the rendered page has the intended primary heading and semantic heading structure.",
                discriminator="missing",
            )
        if len(h1s) > 1:
            _add_finding(
                findings,
                rule_id="H1_MULTIPLE_REVIEW",
                url=url,
                status="advisory",
                priority="info",
                justification="More than one non-empty H1 element appears in the collected HTML evidence.",
                title="Multiple H1 elements for review",
                evidence=[("page.heading_elements", _heading_summary(page))],
                recommendation="Review whether the multiple primary headings are intentional and semantically clear.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "Multiple H1 elements are not automatically classified as an SEO error."
                ],
                acceptance="Review the document outline and confirm the headings express the intended content hierarchy.",
                discriminator=_heading_summary(page),
            )
        empty_headings = [
            heading.tag for heading in page.heading_elements if not heading.text.strip()
        ]
        if empty_headings:
            _add_finding(
                findings,
                rule_id="EMPTY_HEADING",
                url=url,
                status="verified",
                priority="low",
                justification="One or more heading elements have empty extracted text.",
                title="Empty heading element observed",
                evidence=[("page.heading_elements", _heading_summary(page))],
                recommendation="Review the empty heading elements and remove them or provide meaningful accessible text.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "Text extraction does not evaluate visual rendering or accessible-name computation."
                ],
                acceptance="Assert that each heading in the rendered page has meaningful text for its purpose.",
                discriminator=",".join(empty_headings),
            )
        nonempty = [
            heading for heading in page.heading_elements if heading.text.strip()
        ]
        skipped = [
            f"{previous.tag}->{current.tag}"
            for previous, current in pairwise(nonempty)
            if int(current.tag[1]) - int(previous.tag[1]) > 1
        ]
        if skipped:
            _add_finding(
                findings,
                rule_id="HEADING_HIERARCHY_GAP",
                url=url,
                status="advisory",
                priority="low",
                justification="A heading level jumps over one or more levels in the collected sequence.",
                title="Heading hierarchy gap for review",
                evidence=[("page.heading_elements", _heading_summary(page))],
                recommendation="Review heading levels for a logical document outline; do not change levels solely for visual styling.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "A hierarchy gap is a structural review signal, not a ranking-failure assertion."
                ],
                acceptance="Inspect the rendered document outline and verify a logical heading sequence.",
                discriminator=",".join(skipped),
            )

    @staticmethod
    def _analyze_canonical(
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        timestamp: datetime,
    ) -> None:
        from sga.technical_audit.indexability import _canonical_declarations

        declarations = _canonical_declarations(page)
        unique = list(
            dict.fromkeys(
                row["resolved_target"] for row in declarations if row["resolved_target"]
            )
        )
        invalid = [row["href"] for row in declarations if not row["resolved_target"]]
        if not declarations and page.indexability_declarations_complete:
            _add_finding(
                findings,
                rule_id="CANONICAL_MISSING_ADVISORY",
                url=_affected_url(page),
                status="advisory",
                priority="info",
                justification="No canonical declaration was present in the supplied evidence.",
                title="Canonical declaration not observed",
                evidence=[("page.canonical_url", "not supplied")],
                recommendation="Review canonicalization needs for this page; an explicit canonical is not required in every case.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit cannot infer the preferred canonical URL or Google's selected canonical."
                ],
                acceptance="Verify the intended canonical policy for this page and compare it with the rendered declaration.",
                discriminator="missing",
            )
        if invalid:
            _add_finding(
                findings,
                rule_id="CANONICAL_INVALID_DECLARATION",
                url=_affected_url(page),
                status="verified",
                priority="medium",
                justification="At least one canonical declaration is not a valid absolute HTTP(S) URL after resolution.",
                title="Invalid canonical declaration",
                evidence=[("page.canonical_declarations", _json_value(invalid))],
                recommendation="Review each canonical href and ensure it resolves to the intended absolute HTTP(S) URL.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "This audit validates URL syntax, not canonical selection by a search engine."
                ],
                acceptance="Parse every emitted canonical href as HTTP(S) and verify its resolved destination.",
                discriminator=_json_value(invalid),
            )
        if len(unique) > 1:
            _add_finding(
                findings,
                rule_id="CANONICAL_CONFLICT",
                url=_affected_url(page),
                status="verified",
                priority="medium",
                justification="Multiple distinct canonical destinations are declared in the page evidence.",
                title="Conflicting canonical declarations",
                evidence=[("page.canonical_declarations", _json_value(unique))],
                recommendation="Review the template and select one intentional canonical declaration.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit does not claim which canonical, if any, a search engine selects."
                ],
                acceptance="Assert that the rendered document exposes one approved canonical destination.",
                discriminator=_json_value(unique),
            )

    @staticmethod
    def _analyze_robots(
        page: PageEvidence,
        findings: dict[str, TechnicalFinding],
        timestamp: datetime,
    ) -> None:
        meta_rules = {item.strip().lower() for item in page.meta_robots if item.strip()}
        header_rules = _google_robots_header_rules(page.x_robots_tags or [])
        directives = meta_rules | header_rules
        if "none" in directives:
            directives |= {"noindex", "nofollow"}
        evidence = []
        if meta_rules:
            evidence.append(("page.meta_robots", _json_value(sorted(meta_rules))))
        if header_rules:
            evidence.append(("page.x_robots_tags", _json_value(sorted(header_rules))))
        if "noindex" in directives:
            _add_finding(
                findings,
                rule_id="META_ROBOTS_NOINDEX_OBSERVED",
                url=_affected_url(page),
                status="advisory",
                priority="info",
                justification="The page evidence explicitly contains a noindex directive.",
                title="Noindex directive observed",
                evidence=evidence,
                recommendation="Confirm the exclusion is intentional with the content owner before changing the directive.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "Google must be able to fetch the directive. This observation alone cannot confirm crawl access or indexing status."
                ],
                acceptance="Compare the directive with the approved indexation policy and verify the rendered response.",
                discriminator="noindex",
            )
        if "noindex" in directives and directives & {"index", "all"}:
            _add_finding(
                findings,
                rule_id="META_ROBOTS_INDEX_CONFLICT",
                url=_affected_url(page),
                status="verified",
                priority="medium",
                justification="Permissive and restrictive directives coexist. Google applies noindex if it can fetch this response.",
                title="Conflicting robots index directives",
                evidence=evidence,
                recommendation="Review the page template and specify one intended indexation directive.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit reports conflicting directives in the collected response. Actual indexing requires separate evidence."
                ],
                acceptance="Verify that HTML and response headers express the approved, non-conflicting indexation policy.",
                discriminator=_json_value(sorted(directives)),
            )
        if "nofollow" in directives:
            _add_finding(
                findings,
                rule_id="META_ROBOTS_NOFOLLOW_OBSERVED",
                url=_affected_url(page),
                status="advisory",
                priority="info",
                justification="The page evidence explicitly contains a nofollow directive.",
                title="Nofollow directive observed",
                evidence=evidence,
                recommendation="Confirm the link-following policy is intentional before changing the directive.",
                confidence=1.0,
                timestamp=timestamp,
                limitations=[
                    "The audit does not determine crawler behavior or policy intent."
                ],
                acceptance="Compare the directive with the approved page policy and verify the HTML metadata and HTTP headers.",
                discriminator="nofollow",
            )

    @staticmethod
    def _analyze_duplicate_metadata(
        page: PageEvidence,
        title_groups: dict[str, list[PageEvidence]],
        description_groups: dict[str, list[PageEvidence]],
        findings: dict[str, TechnicalFinding],
    ) -> None:
        url = _affected_url(page)
        title = _primary_title(page)
        if (
            title
            and len({_affected_url(item) for item in title_groups[title.casefold()]})
            > 1
        ):
            urls = sorted(
                {_affected_url(item) for item in title_groups[title.casefold()]}
            )
            _add_finding(
                findings,
                rule_id="TITLE_DUPLICATE",
                url=url,
                status="verified",
                priority="medium",
                justification="The same non-empty title was observed on multiple successfully collected pages.",
                title="Duplicate title across pages",
                evidence=[
                    ("page.page_title", title),
                    ("duplicate_page_urls", _json_value(urls)),
                ],
                recommendation="Review whether each page needs a distinct title that accurately describes its own content.",
                confidence=1.0,
                timestamp=page.fetched_at,
                limitations=[
                    "Duplicate titles are an advisory quality signal, not proof of a ranking penalty."
                ],
                acceptance="For each listed URL, verify the rendered title is intentional and unique where appropriate.",
                discriminator=title.casefold(),
            )
        description = _primary_description(page)
        if (
            description
            and len(
                {
                    _affected_url(item)
                    for item in description_groups[description.casefold()]
                }
            )
            > 1
        ):
            urls = sorted(
                {
                    _affected_url(item)
                    for item in description_groups[description.casefold()]
                }
            )
            _add_finding(
                findings,
                rule_id="META_DESCRIPTION_DUPLICATE",
                url=url,
                status="verified",
                priority="low",
                justification="The same non-empty meta description was observed on multiple successfully collected pages.",
                title="Duplicate meta description across pages",
                evidence=[
                    ("page.meta_description", description),
                    ("duplicate_page_urls", _json_value(urls)),
                ],
                recommendation="Review whether each page should have a distinct summary that reflects its own content.",
                confidence=1.0,
                timestamp=page.fetched_at,
                limitations=[
                    "Search engines may rewrite or omit descriptions; uniqueness does not guarantee display."
                ],
                acceptance="For each listed URL, verify that the description is intentional and relevant to that page.",
                discriminator=description.casefold(),
            )

    @staticmethod
    def _analyze_failures(
        failures: list[CrawlFailure],
        findings: dict[str, TechnicalFinding],
        timestamp: datetime,
    ) -> None:
        for failure in failures:
            if failure.code == "redirect_loop":
                _add_finding(
                    findings,
                    rule_id="REDIRECT_LOOP_OBSERVED",
                    url=failure.url,
                    status="verified",
                    priority="high",
                    justification="The crawler detected a repeated redirect target and stopped following it.",
                    title="Redirect loop observed",
                    evidence=[("crawl.failure", f"{failure.code}: {failure.message}")],
                    recommendation="Review the redirect rules for the affected URL and remove the cycle after confirming the intended destination.",
                    confidence=1.0,
                    timestamp=timestamp,
                    limitations=[
                        "The failure record may not include every hop in the redirect cycle."
                    ],
                    acceptance="Follow the authorized redirect chain and assert it terminates at the approved destination.",
                    discriminator=failure.message,
                )
            elif failure.code == "http_error" and failure.http_status in HTTP_REVIEW:
                reason, check = HTTP_REVIEW[failure.http_status]
                _add_finding(
                    findings,
                    rule_id="HTTP_4XX_OBSERVED",
                    url=failure.final_url or failure.url,
                    status="verified",
                    priority="medium",
                    justification=reason,
                    title=f"Observed HTTP {failure.http_status}",
                    evidence=[("crawl.failure.http_status", str(failure.http_status))],
                    recommendation=check,
                    confidence=1.0,
                    timestamp=timestamp,
                    limitations=[
                        "One response cannot establish persistence or actual indexing."
                    ],
                    acceptance="Confirm intended access and status with fresh authorized evidence.",
                    discriminator=str(failure.http_status),
                )
            elif failure.http_status is not None and failure.http_status >= 500:
                _add_finding(
                    findings,
                    rule_id="HTTP_5XX_OBSERVED",
                    url=failure.url,
                    status="verified",
                    priority="high",
                    justification="A fetch failure includes an observed server-error HTTP status.",
                    title=f"Observed HTTP {failure.http_status}",
                    evidence=[("crawl.failure.http_status", str(failure.http_status))],
                    recommendation="Investigate the server response and reproduce it before changing application behavior.",
                    confidence=1.0,
                    timestamp=timestamp,
                    limitations=[
                        "The evidence does not establish persistence or user impact."
                    ],
                    acceptance=f"Repeat the authorized request and verify the intended response rather than HTTP {failure.http_status}.",
                    discriminator=str(failure.http_status),
                )

    @staticmethod
    def _analyze_links(
        pages: list[PageEvidence],
        failed_urls: dict[str, list[CrawlFailure]],
        redirected_urls: dict[str, list[PageEvidence]],
        findings: dict[str, TechnicalFinding],
        unavailable: dict[str, UnavailableCheck],
        timestamp: datetime,
    ) -> None:
        visited: set[tuple[str, str, str]] = set()
        observed_targets = {
            normalized
            for page in pages
            for normalized in (
                _normalize_url(str(page.requested_url or page.final_url)),
                _normalize_url(str(page.final_url)),
            )
            if normalized
        }
        unverified_link_count = 0
        for page in pages:
            for link in page.internal_links:
                link_url = _normalize_url(str(link.url))
                if not link_url:
                    continue
                if not any(
                    value and value.strip()
                    for value in (
                        link.anchor_text,
                        link.aria_label,
                        link.image_alt_text,
                    )
                ):
                    key = ("INTERNAL_LINK_EMPTY_ANCHOR", _affected_url(page), link_url)
                    if key not in visited:
                        visited.add(key)
                        _add_finding(
                            findings,
                            rule_id=key[0],
                            url=_affected_url(page),
                            status="advisory",
                            priority="low",
                            justification="The collected internal link has no anchor text.",
                            title="Empty internal link anchor",
                            evidence=[
                                ("link.url", str(link.url)),
                                ("link.anchor_text", "empty"),
                            ],
                            recommendation="Review the link and provide an accessible, descriptive label if appropriate.",
                            confidence=1.0,
                            timestamp=page.fetched_at or timestamp,
                            limitations=[
                                "The audit does not calculate an accessible name from surrounding markup."
                            ],
                            acceptance="Verify the rendered link has an accessible name that describes its destination.",
                            discriminator=link_url,
                        )
                elif link.anchor_text.strip().casefold() in GENERIC_ANCHORS:
                    key = (
                        "INTERNAL_LINK_GENERIC_ANCHOR",
                        _affected_url(page),
                        link_url,
                    )
                    if key not in visited:
                        visited.add(key)
                        _add_finding(
                            findings,
                            rule_id=key[0],
                            url=_affected_url(page),
                            status="advisory",
                            priority="info",
                            justification="The anchor exactly matches a generic phrase in the audit's review list.",
                            title="Generic internal link anchor for review",
                            evidence=[
                                ("link.url", str(link.url)),
                                ("link.anchor_text", link.anchor_text),
                            ],
                            recommendation="Review whether a more descriptive link label would help people understand the destination.",
                            confidence=1.0,
                            timestamp=page.fetched_at or timestamp,
                            limitations=[
                                "The fixed phrase match does not determine whether the anchor is misleading in context."
                            ],
                            acceptance="Review the link in surrounding page content and confirm its label is understandable.",
                            discriminator=f"{link_url}:{link.anchor_text.casefold()}",
                        )

                matching_pages = redirected_urls.get(link_url, [])
                if matching_pages:
                    redirect_page = min(
                        matching_pages, key=lambda item: str(item.final_url)
                    )
                    chain = " | ".join(
                        f"{item.status_code} {item.source_url} -> {item.destination_url}"
                        for item in redirect_page.redirects
                    )
                    _add_finding(
                        findings,
                        rule_id="INTERNAL_LINK_TO_REDIRECT",
                        url=_affected_url(page),
                        status="verified",
                        priority="low",
                        justification="A link destination matches the source of an observed redirect.",
                        title="Internal link points to an observed redirect",
                        evidence=[
                            ("link.url", str(link.url)),
                            ("redirect.trace", chain),
                        ],
                        recommendation="Review whether the internal link can point directly to the approved final destination.",
                        confidence=1.0,
                        timestamp=page.fetched_at or timestamp,
                        limitations=[
                            "The current redirect may be intentional; do not alter it without validating the target."
                        ],
                        acceptance="Verify the link target and redirect behavior against the approved URL map.",
                        discriminator=f"{link_url}:{chain}",
                    )

                matching_failures = failed_urls.get(link_url, [])
                confirmed_4xx = sorted(
                    {
                        failure.http_status
                        for failure in matching_failures
                        if failure.code == "http_error"
                        and failure.http_status is not None
                        and 400 <= failure.http_status < 500
                    }
                )
                destination_page = next(
                    (
                        target
                        for target in pages
                        if _normalize_url(str(target.final_url)) == link_url
                        and 400 <= target.http_status < 500
                    ),
                    None,
                )
                status_code = (
                    confirmed_4xx[0]
                    if confirmed_4xx
                    else (
                        destination_page.http_status
                        if destination_page is not None
                        else None
                    )
                )
                if status_code is not None:
                    _add_finding(
                        findings,
                        rule_id="INTERNAL_LINK_TO_CONFIRMED_4XX",
                        url=_affected_url(page),
                        status="verified",
                        priority="medium",
                        justification="The linked URL itself was fetched and returned a 4xx status.",
                        title="Internal link destination returned a 4xx",
                        evidence=[
                            ("link.url", str(link.url)),
                            ("destination.http_status", str(status_code)),
                        ],
                        recommendation=HTTP_REVIEW[status_code][1]
                        if status_code in HTTP_REVIEW
                        else "Confirm the destination's intended behavior and update the link only if a correct replacement is verified.",
                        confidence=1.0,
                        timestamp=page.fetched_at or timestamp,
                        limitations=[
                            "Unvisited links are not treated as broken; a 4xx alone does not establish URL intent."
                        ],
                        acceptance=f"Fetch the destination and verify its intended response; if changed, assert the link targets the approved URL (observed HTTP {status_code}).",
                        discriminator=f"{link_url}:{status_code}",
                    )
                if (
                    link_url not in observed_targets
                    and not matching_failures
                    and not matching_pages
                ):
                    unverified_link_count += 1
        if unverified_link_count:
            _unavailable(
                unavailable,
                "INTERNAL_LINK_DESTINATIONS",
                f"{unverified_link_count} internal link destination(s) were not fetched; their status cannot be confirmed.",
            )


def _add_anchor_findings(
    page: PageEvidence,
    findings: dict[str, TechnicalFinding],
    timestamp: datetime,
) -> None:
    for link in page.outbound_links:
        if link.anchor_text.strip().casefold() not in GENERIC_ANCHORS:
            continue
        destination = _normalize_url(str(link.url))
        _add_finding(
            findings,
            rule_id="LINK_GENERIC_ANCHOR_REVIEW",
            url=_affected_url(page),
            status="advisory",
            priority="info",
            justification="The anchor exactly matches a generic phrase in the audit's review list.",
            title="Generic link anchor for review",
            evidence=[
                ("link.url", str(link.url)),
                ("link.anchor_text", link.anchor_text),
            ],
            recommendation="Review whether a more descriptive link label would help people understand the destination.",
            confidence=1.0,
            timestamp=page.fetched_at or timestamp,
            limitations=[
                "The fixed phrase match does not determine whether the anchor is misleading in context."
            ],
            acceptance="Review the link in surrounding page content and confirm its label is understandable.",
            discriminator=f"{destination}:{link.anchor_text.casefold()}",
        )


def _unique_pages(pages: list[PageEvidence]) -> list[PageEvidence]:
    ordered = sorted(
        pages,
        key=lambda page: (
            _normalize_url(str(page.requested_url or page.final_url)) or "",
            page.fetched_at.isoformat(),
            page.content_fingerprint,
            str(page.final_url),
        ),
    )
    unique: dict[str, PageEvidence] = {}
    for page in ordered:
        key = _normalize_url(str(page.requested_url or page.final_url))
        if key:
            unique[key] = page
    return [unique[key] for key in sorted(unique)]


def _crawl_timestamp(crawl: CrawlResponse, pages: list[PageEvidence]) -> datetime:
    timestamps = [page.fetched_at for page in pages]
    if crawl.completed_at is not None:
        timestamps.append(crawl.completed_at)
    return max(timestamps) if timestamps else NO_TIMESTAMP


def _affected_url(page: PageEvidence) -> str:
    return str(page.requested_url or page.final_url)


def _primary_title(page: PageEvidence) -> str:
    if page.title_declarations:
        return next(
            (value.strip() for value in page.title_declarations if value.strip()), ""
        )
    return (page.page_title or "").strip()


def _primary_description(page: PageEvidence) -> str:
    if page.meta_description_declarations:
        return next(
            (
                value.strip()
                for value in page.meta_description_declarations
                if value.strip()
            ),
            "",
        )
    return (page.meta_description or "").strip()


def _heading_summary(page: PageEvidence) -> str:
    return _json_value(
        [
            {"tag": heading.tag, "text": heading.text}
            for heading in page.heading_elements
        ]
    )


def _resolve_canonical(value: str, base_url: str) -> str:
    from urllib.parse import urljoin

    if not value.strip():
        raise ValueError("Canonical URL is empty")
    absolute = urljoin(base_url, value.strip())
    parsed = urlsplit(absolute)
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Invalid canonical URL")
    return str(AnyHttpUrl(absolute))


def _normalize_url(value: str) -> str | None:
    try:
        parsed = urlsplit(str(AnyHttpUrl(value)))
        if (
            parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        return urlunsplit(
            (
                parsed.scheme.lower(),
                parsed.netloc.lower(),
                parsed.path or "/",
                parsed.query,
                "",
            )
        )
    except (ValueError, ValidationError):
        return None


def _unavailable(
    target: dict[str, UnavailableCheck],
    check_id: str,
    reason: str,
) -> None:
    target.setdefault(check_id, UnavailableCheck(check_id=check_id, reason=reason))


def _json_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _audit_evidence_digest(crawl: CrawlResponse) -> str:
    payload = crawl.model_dump(mode="json", exclude={"elapsed_ms", "cached"})
    payload["pages"] = sorted(
        payload["pages"],
        key=lambda page: (
            page.get("requested_url") or page["final_url"],
            page["content_fingerprint"],
        ),
    )
    payload["failures"] = sorted(
        payload["failures"],
        key=lambda failure: (
            failure["url"],
            failure["code"],
            failure.get("http_status") or 0,
        ),
    )
    return _json_value(payload)


def _add_finding(
    target: dict[str, TechnicalFinding],
    *,
    rule_id: str,
    url: str,
    status: FindingStatus,
    priority: FindingPriority,
    justification: str,
    title: str,
    evidence: list[tuple[str, str]],
    recommendation: str,
    confidence: float,
    timestamp: datetime,
    limitations: list[str],
    acceptance: str,
    discriminator: str,
) -> None:
    stable_material = _json_value([rule_id, _normalize_url(url) or url, discriminator])
    issue_id = _stable_id("SEO", stable_material)
    finding = TechnicalFinding(
        issue_id=issue_id,
        rule_id=rule_id,
        affected_url=url,
        status=status,
        priority=priority,
        priority_justification=justification,
        title=title,
        evidence=[
            FindingEvidence(source=source, observed=value[:2000])
            for source, value in evidence[:20]
        ],
        recommendation=recommendation,
        confidence=confidence,
        timestamp=timestamp,
        limitations=limitations,
        suggested_acceptance_test=acceptance,
    )
    target.setdefault(finding.issue_id, finding)
