import hashlib
import json
import logging
import re
import time
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal

from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.onpage_audit.schemas import (
    IntentAssessment,
    KeywordAssessment,
    OnPageAuditRequest,
    OnPageAuditResponse,
    OnPageEvidence,
    OnPageFinding,
    OnPageUnavailableCheck,
    PageContentStats,
    PlacementMatch,
    SearchIntent,
)

logger = logging.getLogger(__name__)
NO_TIMESTAMP = datetime(1970, 1, 1, tzinfo=UTC)
WORD_PATTERN = re.compile(r"\b[\w]+(?:['’][\w]+)*\b", re.UNICODE)
SENTENCE_PATTERN = re.compile(r"[.!?]+(?:[\s\"')\]]+|$)")
TOPIC_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "also",
        "and",
        "are",
        "best",
        "for",
        "from",
        "get",
        "how",
        "into",
        "more",
        "our",
        "services",
        "that",
        "the",
        "their",
        "this",
        "with",
        "your",
    }
)
INTENT_INDICATORS: dict[SearchIntent, tuple[str, ...]] = {
    "informational": (
        "how to",
        "what is",
        "guide",
        "tips",
        "learn",
        "why",
        "explained",
    ),
    "navigational": (
        "contact",
        "about us",
        "locations",
        "login",
        "hours",
        "directions",
    ),
    "commercial": (
        "best",
        "compare",
        "comparison",
        "review",
        "reviews",
        "top rated",
        "versus",
    ),
    "transactional": (
        "buy",
        "order",
        "book",
        "schedule",
        "pricing",
        "quote",
        "purchase",
        "sign up",
        "add to cart",
    ),
}
CTA_INDICATORS = (
    "contact us",
    "contact",
    "call now",
    "call",
    "book now",
    "book",
    "schedule now",
    "schedule",
    "request a quote",
    "request service",
    "request an appointment",
    "get an estimate",
    "get estimate",
    "get a quote",
    "get started",
    "buy now",
    "buy",
    "shop now",
    "shop",
    "add to cart",
    "sign up",
    "subscribe",
)
WEAK_CTA_INDICATORS = ("learn more", "read more", "click here", "here")
FindingStatus = Literal["verified", "advisory", "unverified"]
FindingPriority = Literal["high", "medium", "low", "info"]
PlacementName = Literal[
    "title", "h1", "headings", "introduction", "body", "internal_link_anchors"
]


class OnPageContentEngine:
    """Analyze validated on-page evidence without network or model calls."""

    def analyze(
        self,
        crawl: CrawlResponse,
        options: OnPageAuditRequest,
    ) -> OnPageAuditResponse:
        started = time.perf_counter()
        pages = _unique_pages(crawl.pages)
        timestamp = _evidence_timestamp(crawl, pages)
        findings: dict[str, OnPageFinding] = {}
        unavailable: dict[str, OnPageUnavailableCheck] = {}
        page_statistics: list[PageContentStats] = []
        keyword_assessments: list[KeywordAssessment] = []
        intent_assessments: list[IntentAssessment] = []

        for page in pages:
            page_statistics.append(_page_statistics(page))
            self._analyze_page(page, options, findings, unavailable, timestamp)
            intent_assessments.append(
                _intent_assessment(page, options.target_intent, findings, timestamp)
            )
            for keyword in options.target_keywords:
                assessment = _keyword_assessment(page, keyword)
                keyword_assessments.append(assessment)
                self._analyze_keyword(
                    page,
                    keyword,
                    assessment,
                    findings,
                    unavailable,
                    timestamp,
                    options.keyword_repetition_review_ratio,
                )

        self._analyze_duplicate_blocks(pages, findings, unavailable, timestamp)
        if not pages:
            _unavailable(
                unavailable,
                "ONPAGE_PAGE_EVIDENCE",
                "No page evidence was supplied for on-page analysis.",
            )
        _unavailable(
            unavailable,
            "ONPAGE_VIEWPORT_EVIDENCE",
            "The crawler does not collect viewport-specific rendering or above-the-fold evidence.",
        )
        _unavailable(
            unavailable,
            "ONPAGE_LIVE_SERP_INTENT",
            "No independently sourced search-result evidence was supplied; this audit does not infer live SERP intent.",
        )

        ordered_findings = sorted(
            findings.values(),
            key=lambda item: (item.rule_id, item.affected_url, item.finding_id),
        )
        ordered_unavailable = sorted(
            unavailable.values(), key=lambda item: item.check_id
        )
        evidence_payload = {
            "crawl": crawl.model_dump(mode="json"),
            "options": options.model_dump(
                mode="json",
                exclude={"crawl_evidence", "crawl_request"},
            ),
        }
        audit_id = _stable_id(
            "ONPAGE-AUDIT",
            json.dumps(evidence_payload, sort_keys=True, separators=(",", ":")),
        )
        response = OnPageAuditResponse(
            audit_id=audit_id,
            audited_at=timestamp,
            requested_url=crawl.requested_url,
            pages_audited=len(pages),
            findings=ordered_findings,
            unavailable_checks=ordered_unavailable,
            page_statistics=page_statistics,
            keyword_assessments=keyword_assessments,
            intent_assessments=intent_assessments,
            summary=(
                f"Analyzed {len(pages)} unique page(s); produced "
                f"{len(ordered_findings)} evidence-backed or advisory finding(s). "
                f"{len(ordered_unavailable)} check(s) lack required evidence."
            ),
        )
        logger.info(
            "onpage_content_audit_completed",
            extra={
                "event": "onpage_content_audit_completed",
                "page_count": len(pages),
                "finding_count": len(ordered_findings),
                "unavailable_count": len(ordered_unavailable),
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response

    @staticmethod
    def _analyze_page(
        page: PageEvidence,
        options: OnPageAuditRequest,
        findings: dict[str, OnPageFinding],
        unavailable: dict[str, OnPageUnavailableCheck],
        timestamp: datetime,
    ) -> None:
        url = str(page.final_url)
        text = page.main_text.strip()
        word_count = len(_words(text))

        if not page.main_content_available and not text:
            _add_finding(
                findings,
                rule_id="ONPAGE_MAIN_CONTENT_EVIDENCE_INSUFFICIENT",
                url=url,
                status="unverified",
                priority="info",
                justification="The evidence does not confirm a successfully extracted content region.",
                title="Insufficient evidence for main-content analysis",
                evidence=[("page.main_content_available", "false")],
                recommendation="Collect a successful authorized page extraction that records the main-content region.",
                confidence=1.0,
                rationale="An empty text field without extraction provenance cannot establish that the page itself is empty.",
                limitations=[
                    "No page quality or content absence is inferred from missing extraction evidence."
                ],
                acceptance="Verify the crawler records a content region and its extracted text for this URL.",
                discriminator="main-content-evidence",
                timestamp=timestamp,
            )
            _unavailable(
                unavailable,
                "ONPAGE_MAIN_CONTENT",
                "Main content text and successful extraction provenance are unavailable.",
            )
        elif page.main_content_available and not text:
            _add_finding(
                findings,
                rule_id="ONPAGE_MAIN_CONTENT_EMPTY",
                url=url,
                status="verified",
                priority="medium",
                justification="The crawler successfully inspected the selected content region and extracted no visible text.",
                title="No visible text extracted from main content",
                evidence=[
                    ("page.main_content_source", page.main_content_source),
                    ("page.main_text", "empty"),
                    ("page.word_count", str(page.word_count)),
                ],
                recommendation="Review the intended page content and extraction result; add or restore visible text only if appropriate for the page goal.",
                confidence=0.98,
                rationale="The finding is limited to the visible text extracted from the recorded content region.",
                limitations=[
                    "Image-only, script-rendered, or otherwise non-text content may not be represented."
                ],
                acceptance="Confirm the intended visible content appears in the authorized rendered page and is represented by extraction.",
                discriminator="main-content-empty",
                timestamp=timestamp,
            )
        elif not page.main_content_available:
            _unavailable(
                unavailable,
                "ONPAGE_MAIN_CONTENT_PROVENANCE",
                "Text exists in legacy evidence, but the selected content-region provenance was not recorded.",
            )

        if page.metadata_declarations_available:
            title = (page.page_title or "").strip()
            if not title:
                _add_finding(
                    findings,
                    rule_id="ONPAGE_TITLE_MISSING",
                    url=url,
                    status="verified",
                    priority="low",
                    justification="Metadata extraction was available and no non-empty title was observed.",
                    title="Page title missing or empty",
                    evidence=[("page.page_title", "missing or empty")],
                    recommendation="Review whether this page should have a concise, accurate title in its document metadata.",
                    confidence=0.98,
                    rationale="This describes observed metadata only and does not predict search ranking.",
                    limitations=[
                        "No ranking outcome or search-result presentation is inferred."
                    ],
                    acceptance="Verify the intended document title is present and accurately describes the page.",
                    discriminator="title-missing",
                    timestamp=timestamp,
                )
        else:
            _unavailable(
                unavailable,
                "ONPAGE_TITLE_EVIDENCE",
                "Title metadata extraction was not marked available.",
            )

        if page.heading_structure_available:
            h1s = [
                item.text.strip()
                for item in page.heading_elements
                if item.tag == "h1" and item.text.strip()
            ]
            if not h1s:
                _add_finding(
                    findings,
                    rule_id="ONPAGE_H1_MISSING",
                    url=url,
                    status="verified",
                    priority="low",
                    justification="Heading-structure extraction was available and no non-empty H1 was observed.",
                    title="No non-empty H1 observed",
                    evidence=[("page.heading_elements", "no non-empty h1")],
                    recommendation="Review the intended page structure and add a descriptive primary heading if appropriate.",
                    confidence=0.98,
                    rationale="This is a structural observation, not a claim of ranking impact.",
                    limitations=[
                        "A missing H1 alone does not establish a ranking problem."
                    ],
                    acceptance="Verify the intended primary heading is visible and represented as an H1.",
                    discriminator="h1-missing",
                    timestamp=timestamp,
                )
            else:
                title = (page.page_title or "").strip()
                title_topics = _topic_tokens(title)
                h1_topics = _topic_tokens(h1s[0])
                if (
                    title
                    and len(title_topics) >= 2
                    and len(h1_topics) >= 2
                    and not title_topics.intersection(h1_topics)
                ):
                    _add_finding(
                        findings,
                        rule_id="ONPAGE_TITLE_H1_TOPIC_MISMATCH_CANDIDATE",
                        url=url,
                        status="advisory",
                        priority="low",
                        justification="The observed title and first H1 have no shared non-generic topic terms.",
                        title="Title and H1 topic mismatch candidate",
                        evidence=[
                            ("page.page_title", title[:300]),
                            ("page.first_h1", h1s[0][:300]),
                        ],
                        recommendation="Manually verify that the title and primary heading describe the same page topic.",
                        confidence=0.62,
                        rationale="A deterministic token comparison found no overlap after generic terms were excluded.",
                        limitations=[
                            "Token overlap is a coarse heuristic; synonyms, brand terms, and language differences can cause false positives."
                        ],
                        acceptance="A reviewer confirms the title and H1 accurately describe the same intended page.",
                        discriminator="title-h1:"
                        + _normalize(title)
                        + ":"
                        + _normalize(h1s[0]),
                        timestamp=timestamp,
                    )
        else:
            _unavailable(
                unavailable,
                "ONPAGE_HEADING_EVIDENCE",
                "Heading structure extraction was not marked available.",
            )

        _analyze_topic_alignment(page, findings, unavailable, timestamp)

        heading_texts = [
            item.text.strip() for item in page.heading_elements if item.text.strip()
        ]
        supporting_headings = [
            item.text.strip()
            for item in page.heading_elements
            if item.tag != "h1" and item.text.strip()
        ]
        body_topics = _topic_tokens(" ".join(_words(text)[:200]))
        if (
            page.heading_structure_available
            and word_count >= options.minimum_word_count
            and len(body_topics) >= 3
            and not any(
                _topic_tokens(item).intersection(body_topics)
                for item in supporting_headings
            )
        ):
            _add_finding(
                findings,
                rule_id="ONPAGE_SUPPORTING_HEADINGS_REVIEW_CANDIDATE",
                url=url,
                status="advisory",
                priority="info",
                justification="No extracted H2-H6 heading shares non-generic topic terms with the visible main-text sample.",
                title="Supporting heading relevance review candidate",
                evidence=[
                    (
                        "page.supporting_headings",
                        json.dumps(supporting_headings[:20], ensure_ascii=True),
                    ),
                    (
                        "page.main_text_topic_sample",
                        " ".join(sorted(body_topics))[:300],
                    ),
                ],
                recommendation="Review whether descriptive subheadings would help readers scan the page's actual content.",
                confidence=0.55,
                rationale="Heading relevance is estimated using normalized token overlap and is not a ranking assessment.",
                limitations=[
                    "A page can be clear without subheadings; synonyms, short headings, and specialized terminology may not share tokens."
                ],
                acceptance="A human reader confirms the existing subheadings or an appropriately revised structure clearly organizes the page.",
                discriminator="supporting-headings:"
                + _normalize("|".join(supporting_headings)),
                timestamp=timestamp,
            )
        repeated_headings = _repeated_values(heading_texts)
        for normalized, (observed, count) in sorted(repeated_headings.items()):
            _add_finding(
                findings,
                rule_id="ONPAGE_REPETITIVE_HEADING_CANDIDATE",
                url=url,
                status="advisory",
                priority="info",
                justification="The same normalized heading text appears multiple times in the extracted structure.",
                title="Repetitive heading candidate",
                evidence=[
                    ("page.heading_text", observed[:300]),
                    ("page.heading_occurrences", str(count)),
                ],
                recommendation="Review whether repeated headings are intentional section labels or redundant content.",
                confidence=0.96,
                rationale="Heading text was normalized for Unicode compatibility and case-insensitive duplicate detection.",
                limitations=[
                    "Repeated headings can be appropriate for repeated components or distinct sections."
                ],
                acceptance="Confirm repeated headings are intentional or revise them to distinguish their sections.",
                discriminator="heading:" + normalized,
                timestamp=timestamp,
            )

        if text and word_count < options.minimum_word_count:
            _add_finding(
                findings,
                rule_id="ONPAGE_THIN_CONTENT_REVIEW_CANDIDATE",
                url=url,
                status="advisory",
                priority="info",
                justification=f"The extracted main text has {word_count} words, below the configured review threshold of {options.minimum_word_count}.",
                title="Short extracted content review candidate",
                evidence=[
                    ("page.word_count_observed", str(word_count)),
                    ("analysis.minimum_word_count", str(options.minimum_word_count)),
                ],
                recommendation="Review whether the page's current content is sufficient for its purpose; do not expand it solely to meet a word-count target.",
                confidence=0.98,
                rationale="This is a configurable review threshold, not a search-engine quality or ranking threshold.",
                limitations=[
                    "Short content may fully satisfy a narrow page purpose; word count alone does not establish low quality."
                ],
                acceptance="A human reviewer confirms the content serves the stated page purpose without padding.",
                discriminator=f"thin:{word_count}:{options.minimum_word_count}",
                timestamp=timestamp,
            )

        sentences = _sentences(text)
        average_sentence_words = word_count / len(sentences) if sentences else 0.0
        if (
            sentences
            and average_sentence_words > options.maximum_average_sentence_words
        ):
            _add_finding(
                findings,
                rule_id="ONPAGE_LONG_SENTENCE_REVIEW_CANDIDATE",
                url=url,
                status="advisory",
                priority="info",
                justification=f"Average extracted sentence length is {average_sentence_words:.1f} words, above the configured advisory threshold of {options.maximum_average_sentence_words:.1f}.",
                title="Long sentence readability review candidate",
                evidence=[
                    ("page.average_sentence_words", f"{average_sentence_words:.1f}"),
                    (
                        "analysis.maximum_average_sentence_words",
                        f"{options.maximum_average_sentence_words:.1f}",
                    ),
                ],
                recommendation="Review sentence clarity and consider splitting sentences where doing so improves comprehension.",
                confidence=0.75,
                rationale="Sentence length is used as a configurable readability heuristic only.",
                limitations=[
                    "Punctuation-based sentence segmentation is approximate and language-dependent; readability does not establish SEO performance."
                ],
                acceptance="A human reader confirms that the page is clear for its intended audience.",
                discriminator=f"sentences:{len(sentences)}:{round(average_sentence_words, 2)}",
                timestamp=timestamp,
            )

        if options.page_goal in {"lead_generation", "purchase"} and (
            page.main_content_available or text or page.link_evidence_available
        ):
            joined = " ".join(
                [text, *(link.anchor_text for link in page.internal_links)]
            )
            has_clear_cta = any(
                _contains_phrase(joined, item) for item in CTA_INDICATORS
            )
            weak_cta = next(
                (
                    indicator
                    for indicator in WEAK_CTA_INDICATORS
                    if _contains_phrase(joined, indicator)
                ),
                None,
            )
            if not has_clear_cta:
                rule_id = (
                    "ONPAGE_WEAK_CTA_REVIEW_CANDIDATE"
                    if weak_cta is not None
                    else "ONPAGE_RELEVANT_CTA_NOT_OBSERVED"
                )
                observed = (
                    f"weak indicator: {weak_cta}"
                    if weak_cta is not None
                    else "no configured CTA phrase observed"
                )
                title = (
                    "Weak call-to-action review candidate"
                    if weak_cta is not None
                    else "Relevant call to action not observed"
                )
                justification = (
                    f"The supplied page goal is {options.page_goal}, and extracted text contains only a generic CTA indicator."
                    if weak_cta is not None
                    else f"The supplied page goal is {options.page_goal}, but no matching call-to-action phrase was found in extracted visible text or internal-link anchors."
                )
                _add_finding(
                    findings,
                    rule_id=rule_id,
                    url=url,
                    status="advisory",
                    priority="low",
                    justification=justification,
                    title=title,
                    evidence=[
                        ("analysis.page_goal", options.page_goal),
                        (
                            "page.cta_text_scope",
                            "main visible text and internal link anchors",
                        ),
                        ("page.cta_observation", observed),
                    ],
                    recommendation="Review whether a clear, accessible next step is appropriate for this stated page goal; replace generic wording only if a more specific action serves users.",
                    confidence=0.72,
                    rationale="CTA relevance is evaluated only because the request explicitly supplied a lead or purchase goal.",
                    limitations=[
                        "The extractor may not capture icon-only controls, image text, or all interactive labels; absence is not proof no CTA exists."
                    ],
                    acceptance="Verify the page presents an accessible next step consistent with its approved goal, or document why one is unnecessary.",
                    discriminator="cta:" + options.page_goal + ":" + observed,
                    timestamp=timestamp,
                )

    @staticmethod
    def _analyze_keyword(
        page: PageEvidence,
        keyword: str,
        assessment: KeywordAssessment,
        findings: dict[str, OnPageFinding],
        unavailable: dict[str, OnPageUnavailableCheck],
        timestamp: datetime,
        repetition_threshold: float,
    ) -> None:
        url = str(page.final_url)
        checks: tuple[tuple[PlacementName, str, bool], ...] = (
            ("title", page.page_title or "", page.metadata_declarations_available),
            (
                "h1",
                next(
                    (item.text for item in page.heading_elements if item.tag == "h1"),
                    "",
                ),
                page.heading_structure_available,
            ),
            (
                "body",
                page.main_text,
                page.main_content_available or bool(page.main_text),
            ),
        )
        for placement, observed, available in checks:
            if not available:
                _unavailable(
                    unavailable,
                    f"ONPAGE_KEYWORD_{placement.upper()}",
                    f"{placement.title()} evidence is unavailable for target-keyword placement analysis.",
                )
                continue
            if not _normalized_occurrences(keyword, observed):
                rule_id = {
                    "title": "ONPAGE_TARGET_KEYWORD_ABSENT_FROM_TITLE",
                    "h1": "ONPAGE_TARGET_KEYWORD_ABSENT_FROM_H1",
                    "body": "ONPAGE_TARGET_KEYWORD_ABSENT_FROM_BODY",
                }[placement]
                _add_finding(
                    findings,
                    rule_id=rule_id,
                    url=url,
                    status="advisory",
                    priority="info",
                    justification=f"The explicitly supplied target keyword {keyword!r} was not found in the available {placement} text.",
                    title=f"Target keyword absent from {placement}",
                    evidence=[
                        ("analysis.target_keyword", keyword),
                        (f"page.{placement}", observed[:300] if observed else "empty"),
                    ],
                    recommendation=f"Review whether the supplied target keyword accurately represents the page; include it in the {placement} only if natural and useful.",
                    confidence=0.98,
                    rationale="Matching is case-insensitive and Unicode-normalized with word boundaries; no keyword-performance metric is inferred.",
                    limitations=[
                        "Keyword placement is a review signal and is not a fixed ranking requirement."
                    ],
                    acceptance=f"Confirm the page topic and decide whether a natural use of the target keyword in the {placement} improves clarity.",
                    discriminator=f"keyword:{_normalize(keyword)}:{placement}",
                    timestamp=timestamp,
                )
        if (
            assessment.body_word_count > 0
            and assessment.normalized_body_occurrences >= 3
            and assessment.repetition_ratio >= repetition_threshold
        ):
            _add_finding(
                findings,
                rule_id="ONPAGE_KEYWORD_REPETITION_REVIEW_CANDIDATE",
                url=url,
                status="advisory",
                priority="info",
                justification=f"The keyword's normalized occurrence ratio is {assessment.repetition_ratio:.3f}, at or above the configured review threshold {repetition_threshold:.3f}.",
                title="Repeated target keyword review candidate",
                evidence=[
                    ("analysis.target_keyword", keyword),
                    (
                        "page.keyword_occurrences",
                        str(assessment.normalized_body_occurrences),
                    ),
                    ("page.word_count", str(assessment.body_word_count)),
                    ("analysis.repetition_review_ratio", f"{repetition_threshold:.3f}"),
                ],
                recommendation="Manually review whether repeated wording is natural and useful; do not remove text based only on a density ratio.",
                confidence=0.98,
                rationale="The threshold is explicitly configurable and flags text for human review rather than asserting an SEO penalty.",
                limitations=[
                    "Keyword density is not treated as a ranking threshold; exact phrase counts do not establish manipulation."
                ],
                acceptance="A human editor confirms the target phrase is used naturally and accurately.",
                discriminator=f"repetition:{_normalize(keyword)}:{assessment.normalized_body_occurrences}",
                timestamp=timestamp,
            )

    @staticmethod
    def _analyze_duplicate_blocks(
        pages: list[PageEvidence],
        findings: dict[str, OnPageFinding],
        unavailable: dict[str, OnPageUnavailableCheck],
        timestamp: datetime,
    ) -> None:
        groups: dict[str, list[tuple[PageEvidence, str]]] = defaultdict(list)
        blocks_by_fingerprint: dict[str, dict[str, tuple[PageEvidence, str]]] = (
            defaultdict(dict)
        )
        for page in pages:
            if not page.content_blocks_available:
                _unavailable(
                    unavailable,
                    "ONPAGE_CONTENT_BLOCKS",
                    "Paragraph-level evidence was not collected for every page; duplicated-block analysis may be incomplete.",
                )
            for block in page.content_blocks:
                if block.word_count >= 8:
                    groups[block.fingerprint].append((page, block.excerpt))
                    blocks_by_fingerprint[block.fingerprint].setdefault(
                        str(page.final_url), (page, block.excerpt)
                    )
        for fingerprint, occurrences in sorted(groups.items()):
            if len(occurrences) < 2:
                continue
            affected_pages: dict[str, tuple[PageEvidence, str, int]] = {}
            for page, excerpt in occurrences:
                url = str(page.final_url)
                previous = affected_pages.get(url)
                affected_pages[url] = (
                    page,
                    excerpt,
                    (previous[2] if previous else 0) + 1,
                )
            for url, (page, excerpt, local_count) in sorted(affected_pages.items()):
                other_urls = sorted(
                    {
                        str(item.final_url)
                        for item, _ in occurrences
                        if str(item.final_url) != url
                    }
                )
                _add_finding(
                    findings,
                    rule_id="ONPAGE_DUPLICATED_BLOCK_CANDIDATE",
                    url=url,
                    status="advisory",
                    priority="low",
                    justification="The same normalized paragraph block is present more than once in collected content-block evidence.",
                    title="Duplicated paragraph block candidate",
                    evidence=[
                        ("page.content_block_excerpt", excerpt[:180]),
                        ("page.local_occurrences", str(local_count)),
                        (
                            "page.other_matching_urls",
                            ", ".join(other_urls)[:500] or "same page only",
                        ),
                    ],
                    recommendation="Review the repeated paragraph in context; retain it if it serves a necessary repeated component, otherwise consider clarifying or consolidating it.",
                    confidence=0.95,
                    rationale="Duplicate detection uses exact equality after Unicode compatibility normalization, case folding, and whitespace normalization.",
                    limitations=[
                        "Common legal, navigation, footer, or repeated-component text can be intentional; near-duplicate paraphrases are not classified."
                    ],
                    acceptance="A reviewer confirms each repeated block is intentional or removes/revises only genuinely redundant copy.",
                    discriminator="block:" + fingerprint,
                    timestamp=timestamp,
                )
        representatives: list[tuple[str, str, set[str]]] = []
        for fingerprint, occurrences in sorted(blocks_by_fingerprint.items()):
            _, (_, excerpt) = next(iter(sorted(occurrences.items())))
            tokens = set(_words(_normalize(excerpt)))
            if len(tokens) >= 8:
                representatives.append((fingerprint, excerpt, tokens))
        near_duplicate_pairs = 0
        for index, first in enumerate(representatives):
            for second in representatives[index + 1 :]:
                union = first[2] | second[2]
                similarity = len(first[2] & second[2]) / len(union)
                if similarity < 0.9:
                    continue
                near_duplicate_pairs += 1
                discriminator = "near-block:" + ":".join(sorted((first[0], second[0])))
                for fingerprint in (first[0], second[0]):
                    for page, excerpt in blocks_by_fingerprint[fingerprint].values():
                        _add_finding(
                            findings,
                            rule_id="ONPAGE_NEAR_DUPLICATED_BLOCK_CANDIDATE",
                            url=str(page.final_url),
                            status="advisory",
                            priority="low",
                            justification=f"Two paragraph excerpts have a normalized token-set similarity of {similarity:.2f}.",
                            title="Near-duplicate paragraph candidate",
                            evidence=[
                                ("page.content_block_excerpt", excerpt[:180]),
                                ("page.matching_block_fingerprint", fingerprint),
                                ("page.token_set_similarity", f"{similarity:.2f}"),
                            ],
                            recommendation="Review the paragraphs in full context; consolidate only if they repeat the same information unnecessarily.",
                            confidence=0.72,
                            rationale="The candidate uses deterministic token-set overlap on bounded excerpts.",
                            limitations=[
                                "The short excerpt can hide differences later in a paragraph; repeated terminology or boilerplate may be intentional."
                            ],
                            acceptance="A reviewer compares the full source paragraphs and confirms whether they provide distinct value.",
                            discriminator=discriminator,
                            timestamp=timestamp,
                        )
                if near_duplicate_pairs >= 100:
                    return


def _page_statistics(page: PageEvidence) -> PageContentStats:
    words = _words(page.main_text)
    sentences = _sentences(page.main_text)
    average = len(words) / len(sentences) if sentences else 0.0
    if page.main_content_available or page.main_text:
        evidence_status = "available" if page.main_content_available else "partial"
    else:
        evidence_status = "unavailable"
    return PageContentStats(
        url=str(page.final_url),
        evidence_status=evidence_status,
        main_content_source=page.main_content_source,
        word_count=len(words),
        sentence_count=len(sentences),
        average_sentence_words=round(average, 3),
        paragraph_count=len(page.content_blocks),
        heading_count=len(page.heading_elements),
        normalized_character_count=min(len(_normalize(page.main_text)), 20_000),
    )


def _keyword_assessment(page: PageEvidence, keyword: str) -> KeywordAssessment:
    title = page.page_title or ""
    h1s = [item.text for item in page.heading_elements if item.tag == "h1"]
    headings = [item.text for item in page.heading_elements]
    words = _words(page.main_text)
    introduction = " ".join(words[:80])
    anchors = " ".join(link.anchor_text for link in page.internal_links)
    values: tuple[tuple[PlacementName, str, bool], ...] = (
        ("title", title, page.metadata_declarations_available),
        ("h1", h1s[0] if h1s else "", page.heading_structure_available),
        ("headings", " ".join(headings), page.heading_structure_available),
        (
            "introduction",
            introduction,
            page.main_content_available or bool(page.main_text),
        ),
        (
            "body",
            page.main_text,
            page.main_content_available or bool(page.main_text),
        ),
        ("internal_link_anchors", anchors, page.link_evidence_available),
    )
    placements = [
        PlacementMatch(
            placement=placement,
            available=available,
            exact_match=_has_boundary_match(keyword, observed, normalize=False)
            if available
            else False,
            normalized_match=_normalized_occurrences(keyword, observed) > 0
            if available
            else False,
            normalized_occurrences=_normalized_occurrences(keyword, observed)
            if available
            else 0,
        )
        for placement, observed, available in values
    ]
    occurrences = _normalized_occurrences(keyword, page.main_text)
    return KeywordAssessment(
        url=str(page.final_url),
        keyword=keyword,
        placements=placements,
        normalized_body_occurrences=occurrences,
        body_word_count=len(words),
        repetition_ratio=occurrences / len(words) if words else 0.0,
    )


def _intent_assessment(
    page: PageEvidence,
    target: SearchIntent | None,
    findings: dict[str, OnPageFinding],
    timestamp: datetime,
) -> IntentAssessment:
    text = " ".join(
        [
            page.page_title or "",
            *(item.text for item in page.heading_elements),
            page.main_text,
        ]
    )
    counts: dict[SearchIntent, int] = {
        intent: sum(1 for indicator in indicators if _contains_phrase(text, indicator))
        for intent, indicators in INTENT_INDICATORS.items()
    }
    if target is None:
        return IntentAssessment(
            url=str(page.final_url),
            target_intent=None,
            status="not_assessed",
            indicator_counts=counts,
            explanation="No target intent was supplied; actual search intent is not guessed.",
        )
    if not (page.main_content_available or page.main_text):
        return IntentAssessment(
            url=str(page.final_url),
            target_intent=target,
            status="insufficient_evidence",
            indicator_counts=counts,
            explanation="Main content evidence is unavailable for comparing intent indicators.",
        )
    strongest = max(counts, key=counts.__getitem__)
    competitor_score = counts[strongest]
    target_score = counts[target]
    if (
        strongest != target
        and competitor_score >= 2
        and competitor_score >= target_score + 2
    ):
        status = "review_candidate"
        explanation = (
            f"Observed {strongest} indicators ({competitor_score}) exceed "
            f"{target} indicators ({target_score}); review alignment manually."
        )
        _add_finding(
            findings,
            rule_id="ONPAGE_SEARCH_INTENT_ALIGNMENT_REVIEW_CANDIDATE",
            url=str(page.final_url),
            status="advisory",
            priority="low",
            justification=explanation,
            title="Target search intent alignment review candidate",
            evidence=[
                ("analysis.target_intent", target),
                ("page.intent_indicator_counts", json.dumps(counts, sort_keys=True)),
            ],
            recommendation="Review whether the page format and next steps serve the supplied target intent.",
            confidence=0.6,
            rationale="The deterministic comparison counts only configured lexical indicators in supplied title, headings, and main text.",
            limitations=[
                "This does not identify actual user intent or live Google SERP intent; no SERP evidence was supplied."
            ],
            acceptance="A reviewer confirms the supplied target intent and whether the page content serves it.",
            discriminator=f"intent:{target}:{strongest}:{json.dumps(counts, sort_keys=True)}",
            timestamp=timestamp,
        )
    else:
        status = "indicators_consistent"
        explanation = (
            f"No strong contradictory lexical-indicator pattern was observed for target {target}; "
            "this is not confirmation of live search intent."
        )
    return IntentAssessment(
        url=str(page.final_url),
        target_intent=target,
        status=status,
        indicator_counts=counts,
        explanation=explanation,
    )


def _add_finding(
    target: dict[str, OnPageFinding],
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
    rationale: str,
    limitations: list[str],
    acceptance: str,
    discriminator: str,
    timestamp: datetime,
) -> None:
    finding_id = _stable_id(
        "ONPAGE",
        json.dumps(
            [rule_id, url, discriminator], ensure_ascii=True, separators=(",", ":")
        ),
    )
    finding = OnPageFinding(
        finding_id=finding_id,
        rule_id=rule_id,
        affected_url=url,
        status=status,
        priority=priority,
        priority_justification=justification[:500],
        title=title,
        evidence=[
            OnPageEvidence(source=source, observed=value[:1000])
            for source, value in evidence[:20]
        ],
        recommendation=recommendation,
        confidence=confidence,
        rationale=rationale[:500],
        limitations=limitations[:10],
        suggested_acceptance_test=acceptance,
        timestamp=timestamp,
    )
    target.setdefault(finding.finding_id, finding)


def _unavailable(
    target: dict[str, OnPageUnavailableCheck],
    check_id: str,
    reason: str,
) -> None:
    target.setdefault(
        check_id,
        OnPageUnavailableCheck(check_id=check_id, reason=reason),
    )


def _unique_pages(pages: list[PageEvidence]) -> list[PageEvidence]:
    result: dict[str, PageEvidence] = {}
    for page in pages:
        result.setdefault(str(page.final_url), page)
    return [result[url] for url in sorted(result)]


def _evidence_timestamp(crawl: CrawlResponse, pages: list[PageEvidence]) -> datetime:
    if crawl.completed_at is not None:
        return crawl.completed_at
    if pages:
        return max(page.fetched_at for page in pages)
    return NO_TIMESTAMP


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _words(value: str) -> list[str]:
    return WORD_PATTERN.findall(unicodedata.normalize("NFKC", value))


def _sentences(value: str) -> list[str]:
    return [sentence for sentence in SENTENCE_PATTERN.split(value) if _words(sentence)]


def _normalized_occurrences(keyword: str, value: str) -> int:
    return sum(1 for _ in _boundary_matches(_normalize(keyword), _normalize(value)))


def _has_boundary_match(keyword: str, value: str, *, normalize: bool) -> bool:
    if normalize:
        keyword = _normalize(keyword)
        value = _normalize(value)
    return next(_boundary_matches(keyword, value), None) is not None


def _boundary_matches(keyword: str, value: str):
    if not keyword:
        return iter(())
    return re.finditer(
        rf"(?<!\w){re.escape(keyword)}(?!\w)",
        value,
        flags=re.UNICODE,
    )


def _topic_tokens(value: str) -> set[str]:
    return {
        _normalize(word)
        for word in _words(value)
        if len(word) >= 3 and _normalize(word) not in TOPIC_STOPWORDS
    }


def _contains_phrase(value: str, phrase: str) -> bool:
    return _has_boundary_match(phrase, value, normalize=True)


def _repeated_values(values: list[str]) -> dict[str, tuple[str, int]]:
    groups: dict[str, tuple[str, int]] = {}
    for value in values:
        normalized = _normalize(value)
        if not normalized:
            continue
        previous = groups.get(normalized)
        groups[normalized] = (
            value,
            (previous[1] if previous else 0) + 1,
        )
    return {normalized: value for normalized, value in groups.items() if value[1] > 1}


def _analyze_topic_alignment(
    page: PageEvidence,
    findings: dict[str, OnPageFinding],
    unavailable: dict[str, OnPageUnavailableCheck],
    timestamp: datetime,
) -> None:
    text = page.main_text.strip()
    if not text:
        if not page.main_content_available:
            _unavailable(
                unavailable,
                "ONPAGE_VISIBLE_CONTENT_ALIGNMENT",
                "Visible main content is unavailable for alignment comparisons.",
            )
        return
    body_topics = _topic_tokens(" ".join(_words(text)[:200]))
    if len(body_topics) < 3:
        return
    candidates: list[tuple[str, str, str, bool]] = [
        (
            "ONPAGE_TITLE_BODY_TOPIC_MISMATCH_CANDIDATE",
            "page.page_title",
            (page.page_title or "").strip(),
            page.metadata_declarations_available,
        ),
        (
            "ONPAGE_DESCRIPTION_BODY_TOPIC_MISMATCH_CANDIDATE",
            "page.meta_description",
            (page.meta_description or "").strip(),
            page.metadata_declarations_available,
        ),
    ]
    if page.heading_structure_available:
        first_h1 = next(
            (
                heading.text.strip()
                for heading in page.heading_elements
                if heading.tag == "h1" and heading.text.strip()
            ),
            "",
        )
        candidates.append(
            (
                "ONPAGE_H1_BODY_TOPIC_MISMATCH_CANDIDATE",
                "page.first_h1",
                first_h1,
                True,
            )
        )
    for rule_id, source, value, available in candidates:
        if not available:
            _unavailable(
                unavailable,
                "ONPAGE_VISIBLE_CONTENT_ALIGNMENT",
                "Title, description, or heading metadata is incomplete for alignment checks.",
            )
            continue
        value_topics = _topic_tokens(value)
        if len(value_topics) < 2 or value_topics.intersection(body_topics):
            continue
        _add_finding(
            findings,
            rule_id=rule_id,
            url=str(page.final_url),
            status="advisory",
            priority="low",
            justification="The extracted metadata or heading has no shared non-generic topic terms with the visible main text sample.",
            title="Page label and visible content mismatch candidate",
            evidence=[
                (source, value[:300]),
                ("page.main_text_sample", " ".join(_words(text)[:40])[:300]),
            ],
            recommendation="Manually verify that the page title, description, heading, and visible content accurately represent the same page purpose.",
            confidence=0.55,
            rationale="This is a bounded token-overlap heuristic over supplied text, not a semantic model or ranking test.",
            limitations=[
                "Synonyms, proper nouns, multilingual text, short content, and legitimate page structure can trigger false positives."
            ],
            acceptance="A reviewer confirms the page label and visible content accurately describe the same intended topic.",
            discriminator=f"topic:{rule_id}:{_normalize(value)}",
            timestamp=timestamp,
        )
