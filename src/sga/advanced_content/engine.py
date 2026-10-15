import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime

from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    AdvancedContentAuditResponse,
    AdvancedContentFinding,
    ContentEvidence,
    EngagementObservation,
    ExpertInterviewBrief,
    ExpertQuestion,
    PageContentProfile,
    UnavailableContentCheck,
)
from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.keyword_audit.schemas import KeywordAuditResponse

WORD_PATTERN = re.compile(r"\b[\w]+(?:['’][\w]+)*\b", re.UNICODE)
SENTENCE_PATTERN = re.compile(r"[.!?]+(?:\s+|$)")
MARKETING_PHRASES = (
    "world-class",
    "best-in-class",
    "industry-leading",
    "revolutionary",
    "guaranteed results",
    "unmatched quality",
)
CLAIM_MARKERS = ("guarantee", "certified", "award-winning", "number one", "100%")
INTENT_MARKERS: dict[str, tuple[str, ...]] = {
    "informational": ("how to", "what is", "guide", "learn", "explained", "why "),
    "navigational": ("contact", "about us", "location", "directions"),
    "commercial": ("best", "compare", "comparison", "review", "versus"),
    "transactional": ("buy", "book", "pricing", "quote", "order", "schedule"),
}


class ContentIntelligenceEngine:
    """Stable, deterministic recommendations over explicitly supplied evidence."""

    def analyze(
        self,
        crawl: CrawlResponse,
        options: AdvancedContentAuditRequest,
    ) -> AdvancedContentAuditResponse:
        pages = sorted(
            {str(page.final_url): page for page in crawl.pages}.values(),
            key=lambda page: str(page.final_url),
        )
        audited_at = _evidence_timestamp(crawl, pages)
        findings: dict[str, AdvancedContentFinding] = {}
        unavailable: dict[str, UnavailableContentCheck] = {}
        profiles: list[PageContentProfile] = []
        briefs: list[ExpertInterviewBrief] = []
        keyword_terms = _keyword_terms(options.keyword_evidence)

        if not pages:
            _unavailable(
                unavailable,
                "M6_PAGE_EVIDENCE",
                "No page evidence was supplied; page-level content checks cannot run.",
            )

        for page in pages:
            url = str(page.final_url)
            initial_finding_ids = set(findings)
            profile = _profile(page, options)
            if profile.evidence_status == "unavailable":
                _unavailable(
                    unavailable,
                    "M6_MAIN_CONTENT",
                    "Main text is absent or its extraction provenance is not confirmed.",
                )
                profiles.append(
                    profile.model_copy(
                        update={
                            "provisional_decision": "NEEDS_HUMAN_REVIEW",
                            "decision_rationale": "Main-content extraction is unavailable, so no content change is justified.",
                        }
                    )
                )
                continue
            _analyze_repetition(page, findings)
            _analyze_structure(page, findings)
            _analyze_marketing_claims(page, findings)
            _analyze_topics(page, keyword_terms, findings, unavailable)
            _analyze_snippet_opportunities(page, keyword_terms, findings, unavailable)
            _analyze_update_markers(page, findings)
            _analyze_intent(page, options, profile, findings, unavailable)
            _analyze_viewport(page, options, findings, unavailable)
            _analyze_subject_matter(page, options, findings, unavailable)
            briefs.append(_interview_brief(page, options))
            page_findings = [
                finding
                for key, finding in findings.items()
                if key not in initial_finding_ids and finding.affected_url == url
            ]
            decision = (
                page_findings[0].decision
                if page_findings
                else "KEEP"
            )
            reason = (
                page_findings[0].rationale
                if page_findings
                else "No deterministic content concern was identified from the supplied evidence; this is not a claim that the page is complete or high quality."
            )
            profiles.append(
                profile.model_copy(
                    update={
                        "provisional_decision": decision,
                        "decision_rationale": reason,
                    }
                )
            )

        _analyze_cross_page_duplicates(pages, findings, unavailable)

        _unavailable(
            unavailable,
            "M6_POGO_STICKING",
            "Return-to-search behavior is not directly measured; Google Search Console data alone is not direct pogo-sticking evidence.",
            status="not_assessed",
        )
        if not options.engagement_evidence:
            _unavailable(
                unavailable,
                "M6_ENGAGEMENT",
                "No explicitly supplied engagement evidence was provided.",
            )
        if not options.viewport_evidence:
            _unavailable(
                unavailable,
                "M6_ABOVE_FOLD",
                "No viewport-specific first-screen evidence was provided.",
            )
        if not keyword_terms:
            _unavailable(
                unavailable,
                "M6_TOPIC_CONTEXT",
                "No validated M5 keyword or topic context was provided.",
            )
        if options.use_claude_semantics:
            _unavailable(
                unavailable,
                "M6_CLAUDE_SEMANTICS",
                "Semantic provider analysis was requested but is not available in the deterministic engine.",
            )
            semantic_status = "unavailable"
        else:
            semantic_status = "not_requested"

        payload_identity = {
            "crawl": crawl.model_dump(mode="json"),
            "options": options.model_dump(
                mode="json",
                exclude={"crawl_evidence", "crawl_request"},
            ),
        }
        audit_id = _stable_id(
            "M6-AUDIT",
            json.dumps(payload_identity, sort_keys=True, separators=(",", ":")),
        )
        ordered_findings = sorted(
            findings.values(),
            key=lambda item: (item.rule_id, item.affected_url, item.finding_id),
        )
        ordered_unavailable = sorted(unavailable.values(), key=lambda item: item.check_id)
        return AdvancedContentAuditResponse(
            audit_id=audit_id,
            audited_at=audited_at,
            requested_url=crawl.requested_url,
            pages_analyzed=len(pages),
            profiles=profiles,
            findings=ordered_findings,
            unavailable_checks=ordered_unavailable,
            interview_briefs=briefs,
            engagement_observations=[
                EngagementObservation(
                    url=item.url,
                    observed_at=item.observed_at,
                    source=item.source,
                    metric_name=item.metric_name,
                    value=item.value,
                    unit=item.unit,
                )
                for item in options.engagement_evidence
            ],
            semantic_advisories=[],
            semantic_analysis_status=semantic_status,
            summary=(
                f"Analyzed {len(pages)} supplied page(s); produced "
                f"{len(ordered_findings)} evidence-grounded finding(s). "
                f"{len(ordered_unavailable)} check(s) were unavailable or not assessed."
            ),
        )


def _profile(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
) -> PageContentProfile:
    text = page.main_text.strip()
    words = WORD_PATTERN.findall(text)
    if not page.main_content_available:
        evidence_status = "unavailable" if not text else "partial"
    else:
        evidence_status = "available"
    headings = page.heading_elements if page.heading_structure_available else []
    h1_count = sum(item.tag == "h1" for item in headings)
    h2_count = sum(item.tag == "h2" for item in headings)
    paragraphs = _paragraphs(page)
    fingerprints = [
        item.fingerprint for item in page.content_blocks
    ] if page.content_blocks_available else []
    repeated = sum(count > 1 for count in Counter(fingerprints).values())
    intent = _infer_intent(text, " ".join(page.headings))
    page_type = _infer_page_type(page)
    target = next(
        (
            purpose.target_intent
            for purpose in options.page_purposes
            if purpose.url == str(page.final_url) and purpose.target_intent
        ),
        None,
    )
    sentences = [part for part in SENTENCE_PATTERN.split(text) if part.strip()]
    if words and not sentences:
        sentences = [text]
    if target:
        intent_confidence = 0.9
    elif intent != "unknown":
        intent_confidence = 0.45
    else:
        intent_confidence = 0.0
    return PageContentProfile(
        url=str(page.final_url),
        evidence_status=evidence_status,
        main_content_source=page.main_content_source,
        word_count=len(words) if evidence_status != "unavailable" else 0,
        heading_count=len(headings),
        h1_count=h1_count,
        section_count=h2_count,
        paragraph_count=len(paragraphs),
        sentence_count=len(sentences),
        average_sentence_words=len(words) / len(sentences) if sentences else 0,
        repeated_passage_groups=repeated,
        inferred_page_type=page_type,
        inferred_intent=target or intent,
        intent_confidence=intent_confidence,
        provisional_decision="KEEP",
        decision_rationale="No deterministic content concern was identified from the supplied evidence; this is not a claim that the page is complete or high quality.",
    )


def _paragraphs(page: PageEvidence) -> list[str]:
    if page.content_blocks_available:
        return [block.excerpt for block in page.content_blocks if block.excerpt.strip()]
    return [part.strip() for part in re.split(r"\n\s*\n", page.main_text) if part.strip()]


def _analyze_repetition(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    if not page.content_blocks_available:
        return
    counts = Counter(block.fingerprint for block in page.content_blocks)
    duplicates = [fingerprint for fingerprint, count in counts.items() if count > 1]
    if not duplicates:
        return
    sample = next(
        block.excerpt
        for block in page.content_blocks
        if block.fingerprint == duplicates[0]
    )
    _add_finding(
        findings,
        rule_id="M6_REPEATED_PASSAGE",
        page=page,
        title="Repeated main-content passage",
        status="observed",
        priority="medium",
        confidence=0.95,
        evidence=[ContentEvidence(
            reference="crawl.content_blocks",
            observed=f"{len(duplicates)} repeated paragraph fingerprint group(s); sample: {sample}",
            provenance="crawler paragraph fingerprint and bounded excerpt",
        )],
        decision="SHORTEN",
        rationale="Identical extracted paragraph fingerprints indicate repeated main-content passages.",
        recommendation="Review the repeated passages and retain only the version that contributes distinct information.",
        limitations=["Only the crawler's bounded paragraph sample is compared."],
        missing_information=["Editorial intent and whether repetition is deliberate."],
        acceptance_tests=["Confirm retained passages are distinct and preserve all necessary factual detail."],
    )


def _analyze_structure(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    if not page.heading_structure_available:
        return
    h1s = [heading for heading in page.heading_elements if heading.tag == "h1"]
    if len(h1s) != 1:
        _add_finding(
            findings,
            rule_id="M6_HEADING_HIERARCHY",
            page=page,
            title="Review heading hierarchy",
            status="observed",
            priority="low",
            confidence=0.9,
            evidence=[ContentEvidence(
                reference="crawl.heading_elements",
                observed=f"Observed {len(h1s)} H1 heading(s) across {len(page.heading_elements)} headings.",
                provenance="crawler heading element extraction",
            )],
            decision="RESTRUCTURE",
            rationale="The extracted heading outline does not contain exactly one H1; review hierarchy and section grouping.",
            recommendation="Review the heading outline for a clear page-level heading and logically nested sections.",
            limitations=["A heading count alone does not establish whether the content is clear or complete."],
            missing_information=["Rendered accessibility tree and intended information architecture."],
            acceptance_tests=["Verify headings describe their sections and form a coherent outline."],
        )
    jumps: list[str] = []
    previous_level = 0
    for heading in page.heading_elements:
        level = int(heading.tag[1])
        if previous_level and level > previous_level + 1:
            jumps.append(f"{heading.tag}: {heading.text[:100]}")
        previous_level = level
    if jumps:
        _add_finding(
            findings,
            rule_id="M6_HEADING_ORDER",
            page=page,
            title="Review heading level order",
            status="observed",
            priority="low",
            confidence=0.85,
            evidence=[ContentEvidence(
                reference="crawl.heading_elements",
                observed="Heading level jumps: " + "; ".join(jumps[:5]),
                provenance="crawler heading element extraction",
            )],
            decision="RESTRUCTURE",
            rationale="The extracted outline skips one or more heading levels; grouping and intended hierarchy require human review.",
            recommendation="Review the outline and use nested heading levels to express section relationships.",
            limitations=["Heading order alone does not establish a usability or ranking problem."],
            missing_information=["Rendered outline and authoring intent."],
            acceptance_tests=["Verify heading order is meaningful to readers and assistive technology."],
        )


def _analyze_marketing_claims(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    text = page.main_text.casefold()
    phrases = [phrase for phrase in MARKETING_PHRASES if phrase in text]
    claims = [marker for marker in CLAIM_MARKERS if marker in text]
    if not phrases and not claims:
        return
    detected = (phrases + claims)[:8]
    _add_finding(
        findings,
        rule_id="M6_CLAIM_REVIEW",
        page=page,
        title="Verify promotional and factual claims",
        status="inferred",
        priority="medium",
        confidence=0.75,
        evidence=[ContentEvidence(
            reference="crawl.main_text",
            observed="Matched language: " + ", ".join(detected),
            provenance=f"visible main-content extraction ({page.main_content_source})",
        )],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="Heuristic language markers identify statements that may require substantiation; they do not prove a claim is false.",
        recommendation="Ask the content owner to verify each claim and add an approved source or qualifying context where appropriate.",
        limitations=["Phrase matching is a review cue, not a factual verification or AI-authorship detector."],
        missing_information=["Approved supporting documentation and claim owner."],
        acceptance_tests=["Confirm every retained claim is accurate, current, and supported by approved evidence."],
    )


def _analyze_topics(
    page: PageEvidence,
    terms: list[str],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    if not terms:
        return
    if not page.main_content_available:
        _unavailable(unavailable, "M6_TOPIC_COVERAGE", "Topic coverage requires confirmed main-content extraction.")
        return
    text = page.main_text.casefold()
    missing = [term for term in terms if term.casefold() not in text][:10]
    if not missing:
        return
    _add_finding(
        findings,
        rule_id="M6_CANDIDATE_TOPIC_GAP",
        page=page,
        title="Review candidate topic coverage",
        status="inferred",
        priority="low",
        confidence=0.55,
        evidence=[ContentEvidence(
            reference="keyword_audit.validated_topics",
            observed="Validated supplied topic terms not found in extracted main text: " + ", ".join(missing),
            provenance="validated M5 keyword/topic audit plus crawler main text",
        )],
        decision="EXPAND",
        rationale="A supplied validated topic term is absent from the extracted text; absence does not establish that a page should cover it.",
        recommendation="Review whether any omitted supplied topics support the page purpose; add only material that is accurate and useful.",
        limitations=["Text matching does not account for synonyms, context, or topic relevance."],
        missing_information=["Human confirmation of page purpose and subject-matter relevance."],
        acceptance_tests=["Confirm additions are supported by first-party evidence and fit the page's approved purpose."],
    )


def _analyze_snippet_opportunities(
    page: PageEvidence,
    terms: list[str],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    questions = [
        term for term in terms
        if term.endswith("?")
        or term.casefold().startswith(
            ("how ", "what ", "why ", "when ", "where ", "who ")
        )
    ]
    if not questions:
        _unavailable(
            unavailable,
            "M6_FEATURED_SNIPPET",
            "No question-shaped validated M5 keyword/query evidence was supplied.",
        )
        return
    if not page.main_content_available:
        _unavailable(
            unavailable,
            "M6_FEATURED_SNIPPET",
            "Question-and-answer opportunity requires confirmed main-content extraction.",
        )
        return
    sample = questions[:5]
    if all(question.casefold().rstrip("?") in page.main_text.casefold() for question in sample):
        return
    _add_finding(
        findings,
        rule_id="M6_ANSWER_FORMAT_OPPORTUNITY",
        page=page,
        title="Review a direct-answer content format",
        status="inferred",
        priority="low",
        confidence=0.5,
        evidence=[ContentEvidence(
            reference="keyword_audit.validated_topics",
            observed="Supplied question-shaped terms: " + "; ".join(sample),
            provenance="validated M5 keyword evidence and crawler main text",
        )],
        decision="EXPAND",
        rationale="Supplied question-shaped terms are not present verbatim in the extracted page text; relevance and answerability require review.",
        recommendation="If relevant to the approved page purpose, consider a concise evidence-backed answer, definition, steps, or comparison format. No featured snippet or ranking is promised.",
        limitations=["Exact text matching misses paraphrases and cannot establish search-result display."],
        missing_information=["Approved query intent and verified answer evidence."],
        acceptance_tests=["Confirm any answer is accurate, directly responsive, and supported by approved evidence."],
    )


def _analyze_update_markers(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    text = page.main_text.casefold()
    markers = ("as of ", "currently ", "in 202", "updated in ")
    matched = [marker.strip() for marker in markers if marker in text]
    if not matched:
        return
    _add_finding(
        findings,
        rule_id="M6_TIME_SENSITIVE_CLAIM",
        page=page,
        title="Verify time-sensitive statements",
        status="inferred",
        priority="low",
        confidence=0.6,
        evidence=[ContentEvidence(
            reference="crawl.main_text",
            observed="Matched time-sensitive wording: " + ", ".join(matched),
            provenance=f"visible main-content extraction ({page.main_content_source})",
        )],
        decision="UPDATE",
        rationale="Time-qualified language may become stale; the supplied evidence does not establish whether it is current.",
        recommendation="Ask the statement owner to confirm the information and update its date or wording if needed.",
        limitations=["No external source or publication history was consulted."],
        missing_information=["Claim owner, source, and current verification date."],
        acceptance_tests=["Verify current statements against an approved source and record the review date."],
    )


def _analyze_cross_page_duplicates(
    pages: list[PageEvidence],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    available_pages = [page for page in pages if page.content_blocks_available]
    if len(available_pages) < 2:
        _unavailable(
            unavailable,
            "M6_CROSS_PAGE_DUPLICATES",
            "Cross-page passage comparison requires paragraph fingerprints for at least two pages.",
        )
        return
    locations: dict[str, list[tuple[PageEvidence, str]]] = {}
    for page in available_pages:
        for block in page.content_blocks:
            locations.setdefault(block.fingerprint, []).append((page, block.excerpt))
    duplicate_groups = [
        group
        for group in locations.values()
        if len({str(page.final_url) for page, _ in group}) > 1
    ]
    if not duplicate_groups:
        return
    group = duplicate_groups[0]
    urls = list(dict.fromkeys(str(page.final_url) for page, _ in group))
    first_page = group[0][0]
    evidence = [
        ContentEvidence(
            reference=f"crawl.content_blocks:{url}",
            observed=f"Identical paragraph fingerprint observed on {len(urls)} supplied pages; excerpt: {excerpt}",
            provenance="crawler paragraph fingerprints and bounded excerpts",
        )
        for url, (_, excerpt) in zip(urls, group, strict=False)
    ]
    _add_finding(
        findings,
        rule_id="M6_CROSS_PAGE_DUPLICATION",
        page=first_page,
        title="Review repeated passage across pages",
        status="observed",
        priority="low",
        confidence=0.9,
        evidence=evidence[:10],
        decision="CONSOLIDATE",
        rationale="An identical extracted passage appears on multiple supplied pages; this does not establish that pages or URLs should be removed.",
        recommendation="Review whether the repeated material should remain duplicated, be differentiated, or be consolidated within content while preserving page purpose and URL decisions for human review.",
        limitations=["Only pages with available crawler paragraph fingerprints are compared."],
        missing_information=["Page purpose, canonical intent, and business rationale for each URL."],
        acceptance_tests=["Confirm each page has distinct purpose and any shared passage is deliberate and accurate."],
    )


def _analyze_intent(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
    profile: PageContentProfile,
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    supplied = next(
        (
            purpose
            for purpose in options.page_purposes
            if purpose.url == str(page.final_url) and purpose.target_intent
        ),
        None,
    )
    if supplied is None:
        _unavailable(unavailable, "M6_APPROVED_INTENT", "No human-supplied target intent was provided; inferred intent is not treated as a target.")
        return
    inferred = _infer_intent(page.main_text, " ".join(page.headings))
    if inferred in {"unknown", supplied.target_intent}:
        return
    _add_finding(
        findings,
        rule_id="M6_INTENT_REVIEW",
        page=page,
        title="Review page-purpose and content indicators",
        status="inferred",
        priority="medium",
        confidence=0.5,
        evidence=[ContentEvidence(
            reference="page_purposes.target_intent",
            observed=f"Human-supplied target intent: {supplied.target_intent}; text indicators suggest: {inferred}.",
            provenance=f"page purpose supplied by {supplied.supplied_by}; heuristic text scan of crawler evidence",
        )],
        decision="RESTRUCTURE",
        rationale="Observed text cues differ from the human-supplied target intent and warrant review, not a definitive mismatch claim.",
        recommendation="Review the opening, headings, and information hierarchy against the approved page purpose.",
        limitations=["Keyword indicators cannot establish actual query intent or search-result behavior."],
        missing_information=["Independent query and search-result evidence."],
        acceptance_tests=["Have a human reviewer confirm the intended audience and task are clear from supplied content."],
    )


def _analyze_viewport(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    viewport = next(
        (item for item in options.viewport_evidence if item.url == str(page.final_url)),
        None,
    )
    if viewport is None:
        _unavailable(unavailable, "M6_ABOVE_FOLD", "Viewport-specific text is not available for this page.")
        return
    visible = viewport.visible_text.casefold()
    first_body_words = set(WORD_PATTERN.findall(page.main_text.casefold())[:5])
    visible_words = set(WORD_PATTERN.findall(visible))
    if not first_body_words or first_body_words.intersection(visible_words):
        return
    _add_finding(
        findings,
        rule_id="M6_FIRST_SCREEN_CLARITY",
        page=page,
        title="Review first-screen clarity",
        status="inferred",
        priority="low",
        confidence=0.4,
        evidence=[ContentEvidence(
            reference="viewport_evidence.visible_text",
            observed=f"Viewport {viewport.viewport_width}x{viewport.viewport_height}; visible text does not overlap the first extracted body terms.",
            provenance=f"viewport evidence supplied by {viewport.source} at {viewport.observed_at.isoformat()}",
        )],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="The separately supplied viewport text and extracted body opening differ; rendering and dynamic layout may explain the difference.",
        recommendation="Review a captured first screen to ensure the page purpose and primary information are understandable.",
        limitations=["No browser rendering or visual comparison is performed by this engine."],
        missing_information=["Screenshot, rendered DOM, and intended viewport/device."],
        acceptance_tests=["Human reviewer confirms the first screen communicates the approved page purpose."],
    )


def _analyze_subject_matter(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    items = [
        item
        for item in options.subject_matter_evidence
        if item.url == str(page.final_url)
    ]
    if not items:
        _unavailable(unavailable, "M6_FIRST_PARTY_EVIDENCE", "No subject-matter evidence was supplied; expertise, experience, or credibility is not assessed.")
        return
    draft_items = [item for item in items if item.approval_status != "human_approved"]
    if not draft_items:
        return
    _add_finding(
        findings,
        rule_id="M6_UNAPPROVED_EXPERT_EVIDENCE",
        page=page,
        title="Keep subject-matter evidence in draft review",
        status="human_supplied",
        priority="medium",
        confidence=1.0,
        evidence=[
            ContentEvidence(
                reference=f"subject_matter_evidence.{item.evidence_id}",
                observed=item.statement[:1000],
                provenance=f"supplied by {item.source_name}; approval status {item.approval_status}",
            )
            for item in draft_items[:10]
        ],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="The supplied first-party evidence is not marked human-approved for publication.",
        recommendation="Verify the evidence with its owner and obtain explicit approval before incorporating it into public content.",
        limitations=["This finding does not assess the truth of the statement."],
        missing_information=["Owner verification and approval for any public use."],
        acceptance_tests=["Confirm every public proof point is accurate, attributable, current, and approved."],
    )


def _interview_brief(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
) -> ExpertInterviewBrief:
    evidence_supplied = any(
        item.url == str(page.final_url) for item in options.subject_matter_evidence
    )
    missing = not evidence_supplied
    questions = (
        [
            ExpertQuestion(
                question="Which technical details, customer outcomes, or process examples can be independently documented for this page?",
                evidence_gap="No subject-matter evidence was supplied for this page.",
            ),
            ExpertQuestion(
                question="Which approved source material can substantiate the page's key factual or comparative statements?",
                evidence_gap="Approved claim-supporting source material was not provided.",
            ),
        ]
        if missing
        else []
    )
    return ExpertInterviewBrief(
        affected_url=str(page.final_url),
        questions=questions,
        requested_proof_points=[
            "Documented process details, if relevant to the approved page purpose.",
            "Evidence and owner for each specific factual or comparative claim.",
        ] if missing else [],
        source_material_to_request=[
            "Approved technical documentation or first-party records.",
            "Named claim owner and review/approval date.",
        ] if missing else [],
    )


def _infer_intent(text: str, headings: str) -> str:
    sample = f"{text[:3000]} {headings}".casefold()
    counts = {
        intent: sum(sample.count(marker) for marker in markers)
        for intent, markers in INTENT_MARKERS.items()
    }
    best = max(counts, key=counts.get)
    return best if counts[best] else "unknown"


def _infer_page_type(page: PageEvidence) -> str:
    path = page.final_url.path.casefold()
    text = f"{path} {page.page_title or ''} {' '.join(page.headings[:5])}".casefold()
    if any(word in text for word in ("product", "shop", "buy")):
        return "product_or_commerce_candidate"
    if any(word in text for word in ("service", "services", "solutions")):
        return "service_page_candidate"
    if any(word in text for word in ("blog", "article", "guide", "news")):
        return "article_or_guide_candidate"
    return "unclassified"


def _keyword_terms(audit: KeywordAuditResponse | None) -> list[str]:
    if audit is None:
        return []
    terms = [candidate.keyword for candidate in audit.keywords]
    for cluster in audit.keyword_clusters:
        terms.extend([cluster.main_topic, *cluster.supporting_topics])
    for gap in audit.topic_gaps:
        terms.append(gap.topic)
    for entity in audit.semantic_entities:
        terms.append(entity.label)
    return list(dict.fromkeys(term.strip() for term in terms if term.strip()))[:100]


def _add_finding(
    findings: dict[str, AdvancedContentFinding],
    *,
    rule_id: str,
    page: PageEvidence,
    title: str,
    status: str,
    priority: str,
    confidence: float,
    evidence: list[ContentEvidence],
    decision: str,
    rationale: str,
    recommendation: str,
    limitations: list[str],
    missing_information: list[str],
    acceptance_tests: list[str],
) -> None:
    url = str(page.final_url)
    identity = json.dumps(
        {
            "rule_id": rule_id,
            "url": url,
            "evidence": [item.model_dump() for item in evidence],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    finding_id = _stable_id("M6", identity)
    findings[finding_id] = AdvancedContentFinding(
        finding_id=finding_id,
        rule_id=rule_id,
        affected_url=url,
        title=title,
        status=status,
        priority=priority,
        confidence=confidence,
        evidence=evidence,
        decision=decision,
        rationale=rationale,
        recommendation=recommendation,
        limitations=limitations,
        missing_information=missing_information,
        acceptance_tests=acceptance_tests,
    )


def _unavailable(
    checks: dict[str, UnavailableContentCheck],
    check_id: str,
    reason: str,
    *,
    status: str = "unavailable",
) -> None:
    checks[check_id] = UnavailableContentCheck(
        check_id=check_id,
        status=status,
        reason=reason,
    )


def _evidence_timestamp(crawl: CrawlResponse, pages: list[PageEvidence]) -> datetime:
    if crawl.completed_at:
        return crawl.completed_at.astimezone(UTC)
    if pages:
        return max(page.fetched_at for page in pages).astimezone(UTC)
    return datetime(1970, 1, 1, tzinfo=UTC)


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"
