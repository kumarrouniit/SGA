import hashlib
import json
import logging
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

from sga.crawler.schemas import CrawlResponse, LinkEvidence, PageEvidence
from sga.crawler.urls import active_hosts
from sga.link_audit.schemas import (
    AnchorClass,
    AnchorClassification,
    DestinationStatus,
    EvidenceProvenance,
    LinkAuditRequest,
    LinkAuditResponse,
    LinkEvidenceReference,
    LinkFinding,
    LinkGraphSummary,
    LinkObservation,
    LinkRecommendation,
    PageLinkStatistics,
    Priority,
    UnavailableLinkCheck,
)
from sga.technical_audit.engine import TechnicalAuditEngine
from sga.technical_audit.schemas import TechnicalFinding

logger = logging.getLogger(__name__)
NO_TIMESTAMP = datetime(1970, 1, 1, tzinfo=UTC)
GENERIC_ANCHORS = frozenset(
    {"click here", "here", "learn more", "read more", "more", "this page"}
)
ANCHOR_CLASSES: tuple[AnchorClass, ...] = (
    "branded",
    "exact_match",
    "partial_match",
    "generic",
    "naked_url",
    "image_alt_text",
    "empty",
    "other_descriptive",
)
STOPWORDS = frozenset(
    {
        "a",
        "about",
        "after",
        "all",
        "also",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "best",
        "by",
        "for",
        "from",
        "get",
        "how",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "with",
        "your",
    }
)
WORD_PATTERN = re.compile(r"[\w]+(?:['’][\w]+)*", re.UNICODE)
M3_LINK_RULES = {
    "INTERNAL_LINK_EMPTY_ANCHOR",
    "INTERNAL_LINK_GENERIC_ANCHOR",
    "INTERNAL_LINK_TO_REDIRECT",
    "INTERNAL_LINK_TO_CONFIRMED_4XX",
}


class LinkIntelligenceEngine:
    """Analyze crawler evidence only; this engine performs no I/O or model calls."""

    def analyze(
        self,
        crawl: CrawlResponse,
        options: LinkAuditRequest,
    ) -> LinkAuditResponse:
        started = time.perf_counter()
        pages = _unique_pages(crawl.pages)
        timestamp = _crawl_timestamp(crawl, pages)
        page_by_url = _page_lookup(pages)
        failure_by_url = _failure_lookup(crawl)
        redirect_by_url = _redirect_lookup(pages)
        topics = _topic_lookup(options)
        destination_facts = {
            url: _destination_facts(url, page_by_url, topics)
            for url in set(page_by_url).union(topics)
        }
        m3_findings = TechnicalAuditEngine().analyze(crawl).findings
        m3_by_link = _m3_link_lookup(m3_findings, pages)

        observations: list[LinkObservation] = []
        verified_observations: list[LinkObservation] = []
        unavailable: dict[str, UnavailableLinkCheck] = {}
        signature_counts: Counter[tuple[str, str]] = Counter()
        per_signature_ordinals: Counter[str] = Counter()

        for page in pages:
            source = _normalize_url(str(page.final_url))
            if source is None or not _is_allowed_internal_url(source):
                _put_unavailable(
                    unavailable,
                    "LINK_SOURCE_URLS",
                    "Some page URLs are not valid authorized-site HTTP(S) URLs; their links are excluded.",
                )
                continue
            for link in page.internal_links:
                destination = _normalize_url(str(link.url))
                if destination is None or not _is_allowed_internal_url(destination):
                    _put_unavailable(
                        unavailable,
                        "LINK_DESTINATION_URLS",
                        "An internal-link entry had an invalid or non-site destination and was excluded.",
                    )
                    continue
                signature_counts[(source, destination)] += 1

        for page in pages:
            source = _normalize_url(str(page.final_url))
            if source is None or not _is_allowed_internal_url(source):
                continue
            page_verified = (
                page.link_evidence_available and 200 <= page.http_status < 300
            )
            for index, link in enumerate(page.internal_links):
                destination = _normalize_url(str(link.url))
                if destination is None or not _is_allowed_internal_url(destination):
                    continue
                raw_destination = link.raw_destination or str(link.url)
                rel = _normalize_rel(link.rel)
                effective_label = _effective_label(link)
                anchor = _classify_anchor(
                    effective_label,
                    link.anchor_text,
                    link.image_alt_text,
                    link.aria_label,
                    link.title_text,
                    destination,
                    topics,
                    options.brand_names,
                    destination_facts,
                )
                destination_status, http_status, trace = _destination_status(
                    destination,
                    page_by_url,
                    failure_by_url,
                    redirect_by_url,
                )
                related_m3_ids = _related_m3_ids(
                    m3_by_link,
                    source,
                    destination,
                    anchor.classification,
                    destination_status,
                )
                key_payload = [
                    source,
                    destination,
                    raw_destination,
                    link.anchor_text,
                    rel,
                    link.target,
                    link.image_alt_text,
                    link.aria_label,
                    link.title_text,
                    link.context,
                ]
                signature = _json(key_payload)
                ordinal = per_signature_ordinals[signature]
                per_signature_ordinals[signature] += 1
                observation = LinkObservation(
                    observation_id=_stable_id("LINK", _json([key_payload, ordinal])),
                    source_url=source,
                    destination_url=str(link.url),
                    raw_destination=raw_destination,
                    normalized_destination=destination,
                    anchor_text=link.anchor_text,
                    link_attributes=rel,
                    target=link.target,
                    context=link.context,
                    image_alt_text=link.image_alt_text,
                    aria_label=link.aria_label,
                    title_text=link.title_text,
                    anchor=anchor,
                    destination_status=destination_status,
                    destination_http_status=http_status,
                    redirect_trace=trace,
                    duplicate_count=signature_counts[(source, destination)],
                    is_duplicate=signature_counts[(source, destination)] > 1,
                    is_self_referencing=source == destination,
                    verification_status=(
                        "verified" if page_verified else "source_unverified"
                    ),
                    related_m3_finding_ids=related_m3_ids,
                    provenance=EvidenceProvenance(
                        source_page_url=source,
                        page_fetched_at=page.fetched_at,
                        crawl_timestamp=timestamp,
                        link_index=index,
                    ),
                )
                observations.append(observation)
                if page_verified:
                    verified_observations.append(observation)

        observations.sort(
            key=lambda item: (item.source_url, item.provenance.link_index)
        )
        verified_observations.sort(
            key=lambda item: (item.source_url, item.provenance.link_index)
        )
        if not verified_observations:
            _put_unavailable(
                unavailable,
                "LINK_EVIDENCE",
                "No links came from pages with verified successful link extraction.",
            )
        if len(verified_observations) != len(observations):
            _put_unavailable(
                unavailable,
                "LINK_SOURCE_VERIFICATION",
                "Some supplied link entries lack successful, explicitly available M2 extraction evidence.",
            )

        findings: dict[str, LinkFinding] = {}
        _analyze_anchors(verified_observations, findings, timestamp)
        _analyze_repeated_anchors(verified_observations, findings, timestamp)
        page_statistics, orphan_candidates, confirmed_orphans = _page_stats(
            pages, verified_observations, crawl
        )
        _analyze_orphan_candidates(
            orphan_candidates, confirmed_orphans, findings, timestamp
        )
        for observation in verified_observations:
            if observation.destination_status == "unverified":
                _put_unavailable(
                    unavailable,
                    "LINK_DESTINATIONS",
                    "One or more internal destinations were not fetched or otherwise verified; no HTTP request was made by this audit.",
                )
        if any(
            item.destination_status == "redirect_observed"
            for item in verified_observations
        ):
            _put_unavailable(
                unavailable,
                "LINK_REDIRECT_TRACE",
                "Redirect observations are based only on traces present in the supplied crawl evidence.",
            )

        ordered_findings = sorted(
            findings.values(),
            key=lambda item: (item.rule_id, item.affected_urls, item.finding_id),
        )
        recommendations = [_recommendation(finding) for finding in ordered_findings]
        counts = Counter(dict.fromkeys(ANCHOR_CLASSES, 0))
        counts.update(item.anchor.classification for item in verified_observations)
        verified_pair_counts = Counter(
            (item.source_url, item.normalized_destination)
            for item in verified_observations
        )
        graph = LinkGraphSummary(
            pages_analyzed=len(pages),
            verified_internal_links=len(verified_observations),
            source_unverified_links=len(observations) - len(verified_observations),
            duplicate_links=sum(
                count - 1 for count in verified_pair_counts.values() if count > 1
            ),
            self_referencing_links=sum(
                item.is_self_referencing for item in verified_observations
            ),
            unverified_destinations=len(
                {
                    item.normalized_destination
                    for item in verified_observations
                    if item.destination_status == "unverified"
                }
            ),
            confirmed_failure_destinations=len(
                {
                    item.normalized_destination
                    for item in verified_observations
                    if item.destination_status == "confirmed_failure"
                }
            ),
            redirected_destinations=len(
                {
                    item.normalized_destination
                    for item in verified_observations
                    if item.destination_status == "redirect_observed"
                }
            ),
            ambiguous_anchors=sum(
                item.anchor.ambiguous for item in verified_observations
            ),
            potentially_misleading_anchors=sum(
                item.anchor.potentially_misleading for item in verified_observations
            ),
            anchors_not_assessed_for_relevance=sum(
                item.anchor.relevance == "not_assessed"
                for item in verified_observations
            ),
            orphan_candidates=len(orphan_candidates),
            confirmed_orphans=len(confirmed_orphans),
            page_statistics=page_statistics,
            anchor_class_counts=dict(counts),
        )
        evidence_fingerprint = _evidence_fingerprint(crawl, options, observations)
        response = LinkAuditResponse(
            audit_id=_stable_id("LINK-AUDIT", evidence_fingerprint),
            audited_at=timestamp,
            requested_url=crawl.requested_url,
            graph=graph,
            observations=observations,
            findings=ordered_findings,
            unavailable_checks=sorted(
                unavailable.values(), key=lambda item: item.check_id
            ),
            recommendations=recommendations,
            summary=(
                f"Analyzed {len(pages)} unique page(s) and "
                f"{len(verified_observations)} verified internal link(s); "
                f"produced {len(ordered_findings)} link recommendation finding(s). "
                f"{len(unavailable)} check(s) lack sufficient evidence."
            ),
        )
        logger.info(
            "internal_link_audit_completed",
            extra={
                "event": "internal_link_audit_completed",
                "page_count": len(pages),
                "link_count": len(verified_observations),
                "finding_count": len(ordered_findings),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response


def _normalize_url(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        port = parsed.port
        hostname = parsed.hostname.lower()
        netloc = f"[{hostname}]" if ":" in hostname else hostname
        if (
            port is not None
            and not (parsed.scheme.lower() == "https" and port == 443)
            and not (parsed.scheme.lower() == "http" and port == 80)
        ):
            netloc = f"{netloc}:{port}"
        return urlunsplit(
            (
                parsed.scheme.lower(),
                netloc,
                parsed.path or "/",
                parsed.query,
                "",
            )
        )
    except ValueError:
        return None


def _is_allowed_internal_url(value: str) -> bool:
    try:
        return urlsplit(value).hostname in active_hosts()
    except ValueError:
        return False


def _unique_pages(pages: list[PageEvidence]) -> list[PageEvidence]:
    selected: dict[str, PageEvidence] = {}
    for page in sorted(
        pages,
        key=lambda item: (
            _normalize_url(str(item.final_url)) or str(item.final_url),
            item.content_fingerprint,
            item.model_dump_json(),
        ),
    ):
        key = _normalize_url(str(page.final_url)) or str(page.final_url)
        if not _is_allowed_internal_url(key):
            continue
        selected.setdefault(key, page)
    return [selected[key] for key in sorted(selected)]


def _page_lookup(
    pages: list[PageEvidence],
) -> dict[str, PageEvidence]:
    result: dict[str, PageEvidence] = {}
    for page in pages:
        aliases = [str(page.final_url)]
        if page.requested_url is not None:
            aliases.append(str(page.requested_url))
        for redirect in page.redirects:
            aliases.append(str(redirect.source_url))
            aliases.append(str(redirect.destination_url))
        for alias in aliases:
            normalized = _normalize_url(alias)
            if normalized is not None and _is_allowed_internal_url(normalized):
                result.setdefault(normalized, page)
    return result


def _failure_lookup(crawl: CrawlResponse) -> dict[str, int | None]:
    result: dict[str, int | None] = {}
    for failure in crawl.failures:
        url = _normalize_url(failure.url)
        if url is not None and _is_allowed_internal_url(url):
            current = result.get(url)
            if failure.http_status is not None and (
                current is None or failure.http_status < current
            ):
                result[url] = failure.http_status
            else:
                result.setdefault(url, None)
    return result


def _redirect_lookup(
    pages: list[PageEvidence],
) -> dict[str, tuple[list[str], int | None]]:
    result: dict[str, tuple[list[str], int | None]] = {}
    for page in pages:
        redirects = page.redirects
        for index, item in enumerate(redirects):
            source = _normalize_url(str(item.source_url))
            if source is None or not _is_allowed_internal_url(source):
                continue
            trace = [
                f"HTTP {step.status_code}: "
                f"{_normalize_url(str(step.source_url)) or str(step.source_url)} -> "
                f"{_normalize_url(str(step.destination_url)) or str(step.destination_url)}"
                for step in redirects[index:]
            ]
            result.setdefault(source, (trace, item.status_code))
    return result


def _destination_status(
    destination: str,
    pages: dict[str, PageEvidence],
    failures: dict[str, int | None],
    redirects: dict[str, tuple[list[str], int | None]],
) -> tuple[DestinationStatus, int | None, list[str]]:
    if destination in redirects:
        trace, status = redirects[destination]
        return "redirect_observed", status, trace
    page = pages.get(destination)
    if page is not None and 300 <= page.http_status < 400:
        return "redirect_observed", page.http_status, []
    if page is not None and (400 <= page.http_status < 500 or page.http_status >= 500):
        return "confirmed_failure", page.http_status, []
    failure_status = failures.get(destination)
    if failure_status is not None and (
        400 <= failure_status < 500 or failure_status >= 500
    ):
        return "confirmed_failure", failure_status, []
    if page is not None and 200 <= page.http_status < 300:
        return "verified_success", page.http_status, []
    return "unverified", None, []


def _normalize_rel(values: list[str]) -> list[str]:
    return sorted(
        {
            token.casefold()
            for value in values
            for token in value.split()
            if token.strip()
        }
    )


def _effective_label(link: LinkEvidence) -> str:
    for value in (
        link.anchor_text,
        link.image_alt_text,
        link.aria_label,
        link.title_text,
    ):
        if value and value.strip():
            return " ".join(value.split())
    return ""


def _tokens(value: str) -> set[str]:
    return {
        match.group().casefold()
        for match in WORD_PATTERN.finditer(value)
        if match.group().casefold() not in STOPWORDS
    }


def _phrase(value: str) -> str:
    return " ".join(_tokens_in_order(value))


def _tokens_in_order(value: str) -> list[str]:
    return [
        match.group().casefold()
        for match in WORD_PATTERN.finditer(value)
        if match.group().casefold() not in STOPWORDS
    ]


def _topic_lookup(
    options: LinkAuditRequest,
) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for mapping in options.target_topic_mappings:
        normalized = _normalize_url(str(mapping.url))
        if normalized is not None:
            result[normalized].update(_phrase(keyword) for keyword in mapping.keywords)
    return result


def _destination_facts(
    destination: str,
    pages: dict[str, PageEvidence],
    topics: dict[str, set[str]],
) -> tuple[set[str], list[str], bool]:
    page = pages.get(destination)
    if page is None:
        terms = _tokens(urlsplit(destination).path)
        basis = ["url_path"] if terms else []
        if topics.get(destination):
            terms.update(
                token for phrase in topics[destination] for token in phrase.split()
            )
            basis.append("explicit_topic_mapping")
        return terms, basis, bool(terms)
    pieces = [
        page.page_title or "",
        *page.headings,
        *(item.text for item in page.heading_elements),
        page.main_text if page.main_content_available else "",
        *(block.excerpt for block in page.content_blocks),
        urlsplit(destination).path,
    ]
    evidence_tokens = _tokens(" ".join(pieces))
    basis = []
    if page.page_title:
        basis.append("page_title")
    if page.headings or page.heading_elements:
        basis.append("h1_or_heading")
    if _tokens(urlsplit(destination).path):
        basis.append("url_path")
    if page.main_content_available and page.main_text:
        basis.append("verified_page_content")
    if topics.get(destination):
        evidence_tokens.update(
            token for phrase in topics[destination] for token in phrase.split()
        )
        basis.append("explicit_topic_mapping")
    return evidence_tokens, basis, bool(evidence_tokens)


def _classify_anchor(
    label: str,
    anchor_text: str,
    image_alt: str | None,
    aria_label: str | None,
    title_text: str | None,
    destination: str,
    topics: dict[str, set[str]],
    brand_names: list[str],
    destination_facts: dict[str, tuple[set[str], list[str], bool]],
) -> AnchorClassification:
    visible_label = " ".join(anchor_text.split())
    if visible_label:
        label_source = "visible_text"
        accessible_label_status = "present"
    elif image_alt and image_alt.strip():
        label_source = "image_alt_text"
        accessible_label_status = "present"
    elif aria_label and aria_label.strip():
        label_source = "aria_label"
        accessible_label_status = "present"
    elif title_text and title_text.strip():
        label_source = "title_attribute"
        accessible_label_status = "title_only"
    else:
        label_source = "none"
        accessible_label_status = "missing"

    if label_source == "none":
        classification: AnchorClass = "empty"
    elif label_source == "image_alt_text":
        classification = "image_alt_text"
    elif label_source in {"aria_label", "title_attribute"}:
        classification = "other_descriptive"
    elif _is_naked_url(label):
        classification = "naked_url"
    elif any(_phrase(name) and _phrase(name) in _phrase(label) for name in brand_names):
        classification = "branded"
    elif _phrase(label) in GENERIC_ANCHORS:
        classification = "generic"
    else:
        mapped_topics = topics.get(destination, set())
        label_phrase = _phrase(label)
        label_tokens = set(label_phrase.split())
        if label_phrase and label_phrase in mapped_topics:
            classification = "exact_match"
        elif any(
            phrase
            and (
                phrase in label_phrase
                or bool(label_tokens.intersection(phrase.split()))
            )
            for phrase in mapped_topics
        ):
            classification = "partial_match"
        else:
            classification = "other_descriptive"

    label_terms = _tokens(label)
    destination_terms, basis, has_destination_evidence = destination_facts.get(
        destination,
        (
            _tokens(urlsplit(destination).path),
            [],
            bool(_tokens(urlsplit(destination).path)),
        ),
    )
    ambiguous = classification == "generic"
    misleading = False
    relevance = "not_assessed"
    phrase = _phrase(label)
    for other_url, keywords in topics.items():
        if other_url != destination and phrase in keywords and topics.get(destination):
            misleading = True
            break
    if misleading:
        relevance = "potentially_misleading"
    elif label_terms and not ambiguous and has_destination_evidence:
        if label_terms.intersection(destination_terms):
            relevance = "aligned"
        else:
            relevance = "weak_alignment"
    return AnchorClassification(
        classification=classification,
        label_source=label_source,
        label=label,
        accessible_label_status=accessible_label_status,
        relevance=relevance,
        relevance_basis=basis,
        ambiguous=ambiguous,
        potentially_misleading=misleading,
    )


def _is_naked_url(value: str) -> bool:
    candidate = value.strip()
    if candidate.casefold().startswith("www."):
        candidate = "https://" + candidate
    try:
        parsed = urlsplit(candidate)
        return parsed.scheme in {"http", "https"} and parsed.hostname is not None
    except ValueError:
        return False


def _m3_link_lookup(
    findings: list[TechnicalFinding],
    pages: list[PageEvidence],
) -> dict[tuple[str, str], list[tuple[str, str]]]:
    source_aliases: dict[str, str] = {}
    for page in pages:
        final = _normalize_url(str(page.final_url))
        if final is None:
            continue
        for alias in (str(page.final_url), str(page.requested_url or page.final_url)):
            normalized = _normalize_url(alias)
            if normalized:
                source_aliases[normalized] = final
    result: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for finding in findings:
        source_alias = _normalize_url(finding.affected_url)
        source = source_aliases.get(source_alias or "", source_alias)
        destination_values = [
            _normalize_url(item.observed)
            for item in finding.evidence
            if item.source == "link.url"
        ]
        if finding.rule_id in M3_LINK_RULES:
            for destination in destination_values:
                if source and destination:
                    result[(source, destination)].append(
                        (finding.issue_id, finding.rule_id)
                    )
        if finding.rule_id in {"HTTP_4XX_OBSERVED", "HTTP_5XX_OBSERVED"} and source:
            result[("*", source)].append((finding.issue_id, finding.rule_id))
    return result


def _related_m3_ids(
    m3: dict[tuple[str, str], list[tuple[str, str]]],
    source: str,
    destination: str,
    anchor_class: AnchorClass,
    destination_status: DestinationStatus,
) -> list[str]:
    references = [
        *m3.get((source, destination), []),
        *m3.get(("*", destination), []),
    ]
    return sorted(
        {
            identifier
            for identifier, rule in references
            if (rule != "INTERNAL_LINK_EMPTY_ANCHOR" or anchor_class == "empty")
            and (rule != "INTERNAL_LINK_GENERIC_ANCHOR" or anchor_class == "generic")
            and (
                rule
                not in {
                    "INTERNAL_LINK_TO_REDIRECT",
                    "INTERNAL_LINK_TO_CONFIRMED_4XX",
                    "HTTP_4XX_OBSERVED",
                    "HTTP_5XX_OBSERVED",
                }
                or destination_status in {"redirect_observed", "confirmed_failure"}
            )
        }
    )


def _analyze_anchors(
    observations: list[LinkObservation],
    findings: dict[str, LinkFinding],
    timestamp: datetime,
) -> None:
    for item in observations:
        if item.anchor.potentially_misleading:
            _add_finding(
                findings,
                "LINK_ANCHOR_POTENTIALLY_MISLEADING",
                item,
                "Anchor text exactly matches a verified topic mapping for another destination.",
                "Compare the anchor with the approved destination topic and use an accurate descriptive label.",
                "A mapping indicates a possible mismatch; a human must confirm link intent.",
                "Assert the rendered anchor accurately describes the approved target page.",
                timestamp,
                "medium",
            )
        elif item.anchor.relevance == "weak_alignment":
            _add_finding(
                findings,
                "LINK_ANCHOR_RELEVANCE_REVIEW",
                item,
                "The anchor has no meaningful token overlap with available destination-topic evidence.",
                "Review the link in context and use a clear, accurate label if the current text does not explain its destination.",
                "Token overlap is a limited deterministic signal and does not establish user intent.",
                "A reviewer confirms the link label is accurate, understandable, and relevant to the destination.",
                timestamp,
                "info",
            )
        elif (
            item.anchor.accessible_label_status in {"missing", "title_only"}
            and not item.related_m3_finding_ids
        ):
            _add_finding(
                findings,
                "LINK_ACCESSIBLE_LABEL_REVIEW",
                item,
                (
                    "The supplied link evidence contains only a title attribute, "
                    "which may not provide a reliably accessible link name."
                    if item.anchor.accessible_label_status == "title_only"
                    else "No text, image alternative text, or ARIA label was present in the supplied link evidence."
                ),
                "Review the source markup and provide an accessible name through visible text, image alternative text, or an appropriate ARIA label.",
                "Only crawler-extracted text, image alt, ARIA label, and title evidence is available.",
                "Automated accessibility checks and a manual screen-reader review confirm a meaningful accessible link name.",
                timestamp,
                "low",
            )


def _analyze_repeated_anchors(
    observations: list[LinkObservation],
    findings: dict[str, LinkFinding],
    timestamp: datetime,
) -> None:
    groups: dict[str, list[LinkObservation]] = defaultdict(list)
    for item in observations:
        normalized = _phrase(item.anchor.label)
        if normalized and item.anchor.classification != "generic":
            groups[normalized].append(item)
    for label, items in sorted(groups.items()):
        destinations = {item.normalized_destination for item in items}
        if len(destinations) > 1:
            _add_finding(
                findings,
                "LINK_AMBIGUOUS_REPEATED_ANCHOR",
                items[0],
                f"The same anchor label is observed for {len(destinations)} distinct destinations.",
                "Review each occurrence in its surrounding context and clarify labels where readers cannot distinguish the destinations.",
                "Repeated anchor wording can be intentional; the audit cannot infer user confusion.",
                "A human confirms that each repeated label is distinguishable in context or intentionally equivalent.",
                timestamp,
                "info",
                observations=items,
                affected_urls=sorted(destinations),
            )
        elif len({item.source_url for item in items}) > 1:
            _add_finding(
                findings,
                "LINK_ANCHOR_NATURAL_VARIATION_REVIEW",
                items[0],
                "The same non-generic anchor label is observed from multiple source pages to one destination.",
                "Review whether natural, useful label variation would improve clarity; do not change anchors to meet a numeric distribution.",
                "Repeated labels may be intentional navigation and are not inherently problematic.",
                "A content owner confirms repeated labels are clear in context and any variation is user-focused.",
                timestamp,
                "info",
                observations=items,
            )


def _page_stats(
    pages: list[PageEvidence],
    observations: list[LinkObservation],
    crawl: CrawlResponse,
) -> tuple[list[PageLinkStatistics], list[str], list[str]]:
    outgoing: Counter[str] = Counter()
    incoming: Counter[str] = Counter()
    sources_by_target: dict[str, set[str]] = defaultdict(set)
    aliases_by_page: dict[str, set[str]] = {}
    page_by_final: dict[str, PageEvidence] = {}
    page_urls: set[str] = set()
    for page in pages:
        final = _normalize_url(str(page.final_url))
        if final is None:
            continue
        page_urls.add(final)
        page_by_final[final] = page
        aliases = {final}
        if page.requested_url:
            alias = _normalize_url(str(page.requested_url))
            if alias:
                aliases.add(alias)
        aliases_by_page[final] = aliases
    unverified_outgoing: Counter[str] = Counter()
    for page in pages:
        final = _normalize_url(str(page.final_url))
        if final is not None and not (
            page.link_evidence_available and 200 <= page.http_status < 300
        ):
            unverified_outgoing[final] = len(page.internal_links)
    target_to_final = {
        alias: final for final, aliases in aliases_by_page.items() for alias in aliases
    }
    for item in observations:
        outgoing[item.source_url] += 1
        final_target = target_to_final.get(item.normalized_destination)
        if final_target is not None:
            incoming[final_target] += 1
            sources_by_target[final_target].add(item.source_url)

    discovery = {
        normalized
        for item in crawl.site_discovery_urls
        if (normalized := _normalize_url(str(item))) is not None
        and _is_allowed_internal_url(normalized)
    }
    discovery_is_internal = all(
        (normalized := _normalize_url(str(item))) is not None
        and _is_allowed_internal_url(normalized)
        for item in crawl.site_discovery_urls
    )
    coverage_is_verified = (
        crawl.site_discovery_complete
        and crawl.crawl_coverage_complete
        and discovery_is_internal
        and bool(discovery)
        and discovery.issubset(page_urls)
        and all(
            page.link_evidence_available
            and page.link_evidence_complete
            and 200 <= page.http_status < 300
            for page in pages
            if _normalize_url(str(page.final_url)) in discovery
        )
    )
    candidates: list[str] = []
    confirmed: list[str] = []
    stats: list[PageLinkStatistics] = []
    for page in pages:
        url = _normalize_url(str(page.final_url))
        if url is None:
            continue
        no_incoming = incoming[url] == 0
        page_evidence = page_by_final.get(url)
        is_candidate = (
            no_incoming
            and url in page_urls
            and page_evidence is not None
            and 200 <= page_evidence.http_status < 300
        )
        is_confirmed = is_candidate and coverage_is_verified and url in discovery
        if is_candidate:
            candidates.append(url)
        if is_confirmed:
            confirmed.append(url)
        stats.append(
            PageLinkStatistics(
                url=url,
                outgoing_internal_links=outgoing[url],
                source_unverified_outgoing_links=unverified_outgoing[url],
                observed_incoming_links=incoming[url],
                unique_linking_source_pages=len(sources_by_target[url]),
                receives_no_observed_internal_links=no_incoming,
                orphan_assessment=(
                    "confirmed_orphan"
                    if is_confirmed
                    else ("orphan_candidate" if is_candidate else "not_candidate")
                ),
            )
        )
    return stats, sorted(candidates), sorted(confirmed)


def _analyze_orphan_candidates(
    candidates: list[str],
    confirmed: list[str],
    findings: dict[str, LinkFinding],
    timestamp: datetime,
) -> None:
    confirmed_set = set(confirmed)
    for url in candidates:
        confirmed_orphan = url in confirmed_set
        rule = "LINK_CONFIRMED_ORPHAN" if confirmed_orphan else "LINK_ORPHAN_CANDIDATE"
        _add_finding(
            findings,
            rule,
            None,
            (
                "Complete supplied discovery and successful link-extraction coverage show no observed internal link to this page."
                if confirmed_orphan
                else "The crawled evidence contains no incoming internal link to this page, but site-wide discovery or crawl coverage is incomplete."
            ),
            "Review navigation and relevant source pages; add links only where useful to users and approved by the content owner.",
            (
                "Confirmation is limited to the explicitly supplied discovery set and fully observed successful pages."
                if confirmed_orphan
                else "This is an orphan candidate, not a confirmed orphan; uncrawled pages may link to it."
            ),
            "With approved full discovery/crawl evidence, assert at least one relevant incoming internal link or confirm the page is intentionally isolated.",
            timestamp,
            "medium" if confirmed_orphan else "info",
            source_urls=[url],
            affected_urls=[url],
            evidence_page_urls=[url],
        )


def _add_finding(
    findings: dict[str, LinkFinding],
    rule_id: str,
    observation: LinkObservation | None,
    observed: str,
    action: str,
    limitation: str,
    acceptance: str,
    timestamp: datetime,
    priority: Priority,
    *,
    observations: list[LinkObservation] | None = None,
    source_urls: list[str] | None = None,
    affected_urls: list[str] | None = None,
    evidence_page_urls: list[str] | None = None,
) -> None:
    evidence = observations or ([observation] if observation is not None else [])
    ids = sorted({item.observation_id for item in evidence})
    if evidence:
        sources = [item.source_url for item in evidence]
        affected = [item.normalized_destination for item in evidence]
    elif observation is not None:
        sources = [observation.source_url]
        affected = [observation.normalized_destination]
    else:
        sources = source_urls or []
        affected = affected_urls or sources
    sources = sorted(set(source_urls or sources))
    affected = sorted(set(affected_urls or affected))
    m3_ids = sorted(
        {identifier for item in evidence for identifier in item.related_m3_finding_ids}
    )
    stable_material = _json([rule_id, sources, affected, ids, observed])
    finding_id = _stable_id("LINK", stable_material)
    item = LinkFinding(
        finding_id=finding_id,
        rule_id=rule_id,
        source_urls=sources,
        affected_urls=affected,
        evidence_references=LinkEvidenceReference(
            observation_ids=ids,
            page_statistics_urls=evidence_page_urls or [],
            related_m3_finding_ids=m3_ids,
        ),
        evidence_sufficiency="high" if ids else "medium",
        confidence=0.95 if "CONFIRMED" in rule_id else (0.8 if ids else 0.75),
        priority=priority,
        priority_justification=(
            "The priority reflects the observed accessibility or link-navigation concern; "
            "no ranking or traffic impact is inferred."
        ),
        title=rule_id.replace("_", " ").title(),
        observed=observed,
        recommended_action=action,
        limitations=[limitation],
        acceptance_test=acceptance,
        timestamp=timestamp,
    )
    findings.setdefault(finding_id, item)


def _recommendation(finding: LinkFinding) -> LinkRecommendation:
    action = finding.recommended_action
    material = _json([finding.finding_id, action])
    return LinkRecommendation(
        recommendation_id=_stable_id("LINKREC", material),
        finding_id=finding.finding_id,
        affected_urls=finding.affected_urls,
        action=action,
        priority_rationale=finding.priority_justification,
        coding_guidance=(
            "Inspect the local template or content source that renders the cited link. "
            "Make no live-site or CMS change; preserve approved URLs, rel attributes, and "
            "accessible naming behavior."
        ),
        tests=[finding.acceptance_test],
        human_approval_required=True,
    )


def _put_unavailable(
    items: dict[str, UnavailableLinkCheck], check_id: str, reason: str
) -> None:
    items.setdefault(check_id, UnavailableLinkCheck(check_id=check_id, reason=reason))


def _crawl_timestamp(crawl: CrawlResponse, pages: list[PageEvidence]) -> datetime:
    if crawl.completed_at is not None:
        return crawl.completed_at
    timestamps = [page.fetched_at for page in pages]
    return max(timestamps, default=NO_TIMESTAMP)


def _evidence_fingerprint(
    crawl: CrawlResponse,
    options: LinkAuditRequest,
    observations: list[LinkObservation],
) -> str:
    material = {
        "requested_url": _normalize_url(crawl.requested_url) or crawl.requested_url,
        "observations": [
            [
                item.source_url,
                item.normalized_destination,
                item.raw_destination,
                item.anchor_text,
                item.link_attributes,
                item.anchor.classification,
            ]
            for item in observations
        ],
        "topics": options.model_dump(
            mode="json",
            exclude={"crawl_evidence", "crawl_request"},
        ),
    }
    return _json(material)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _stable_id(prefix: str, value: str) -> str:
    return f"{prefix}-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]}"
