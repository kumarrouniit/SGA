import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    AdvancedContentAuditResponse,
    AdvancedContentFinding,
    ContentDecision,
    ContentEvidence,
    EngagementObservation,
    EvidenceStatus,
    ExpertInterviewBrief,
    ExpertQuestion,
    IntegratedEvidenceReference,
    PageContentProfile,
    SearchIntent,
    SnippetAssessment,
    SnippetEvidence,
    SubjectMatterEvidence,
    TrustAssessment,
    TrustEvidence,
    UnavailableContentCheck,
)
from sga.crawler.schemas import CrawlResponse, PageEvidence
from sga.keyword_audit.schemas import KeywordAuditResponse

WORD_PATTERN = re.compile(r"\b[\w]+(?:['’][\w]+)*\b", re.UNICODE)
SENTENCE_PATTERN = re.compile(r"[.!?]+(?:\s+|$)")
NON_ALPHA_PATTERN = re.compile(r"[^a-z]")
SYLLABLE_GROUP_PATTERN = re.compile(r"[aeiouy]+")
WHITESPACE_PATTERN = re.compile(r"\s+")
MARKETING_PHRASES = (
    "world-class",
    "best-in-class",
    "industry-leading",
    "revolutionary",
    "guaranteed results",
    "unmatched quality",
)
GENERIC_PHRASES = (
    "in today's fast-paced world",
    "look no further",
    "we are passionate about",
    "tailored solutions",
    "your one-stop shop",
)
CLAIM_MARKERS = ("guarantee", "certified", "award-winning", "number one", "100%")
JARGON_MARKERS = ("synergy", "leverage", "holistic", "cutting-edge", "paradigm")
INTENT_MARKERS: dict[SearchIntent, tuple[str, ...]] = {
    "informational": ("how to", "what is", "guide", "learn", "explained", "why "),
    "navigational": ("contact", "about us", "location", "directions"),
    "commercial": ("best", "compare", "comparison", "review", "versus"),
    "transactional": ("buy", "book", "pricing", "quote", "order", "schedule"),
}


@dataclass(frozen=True, slots=True)
class TextQualitySignals:
    word_count: int
    sentence_count: int
    average_sentence_words: float
    long_sentence_count: int
    estimated_reading_ease: float | None
    repeated_sentence_groups: int
    generic_language_cues: tuple[str, ...]
    claim_review_cues: tuple[str, ...]


def measure_text_quality(text: str) -> TextQualitySignals:
    """Reuse M6's deterministic readability and editorial-review cues."""
    words = WORD_PATTERN.findall(text.strip())
    sentences = [part for part in SENTENCE_PATTERN.split(text.strip()) if part.strip()]
    if words and not sentences:
        sentences = [text.strip()]
    repeated_sentences = sum(
        count > 1
        for count in Counter(_normalize_sentence(item) for item in sentences).values()
    )
    return TextQualitySignals(
        word_count=len(words),
        sentence_count=len(sentences),
        average_sentence_words=len(words) / len(sentences) if sentences else 0,
        long_sentence_count=sum(
            len(WORD_PATTERN.findall(sentence)) > 30 for sentence in sentences
        ),
        estimated_reading_ease=(
            _flesch_reading_ease(words, sentences) if words and sentences else None
        ),
        repeated_sentence_groups=repeated_sentences,
        generic_language_cues=tuple(
            phrase
            for phrase in (*GENERIC_PHRASES, *JARGON_MARKERS)
            if phrase in text.casefold()
        ),
        claim_review_cues=tuple(
            marker for marker in CLAIM_MARKERS if marker in text.casefold()
        ),
    )


def _normalize_sentence(value: str) -> str:
    return WHITESPACE_PATTERN.sub(" ", value.casefold()).strip(" .!?")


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
        snippet_assessments: list[SnippetAssessment] = []
        trust_assessments: list[TrustAssessment] = []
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
            required_topics = _page_topic_terms(options, page)
            profile = _profile(page, options, required_topics)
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
            _analyze_depth(page, profile, required_topics, findings, unavailable)
            _analyze_readability(page, profile, findings)
            _analyze_generic_language(page, findings)
            _analyze_topics(page, keyword_terms, findings, unavailable)
            _analyze_snippet_opportunities(page, keyword_terms, findings, unavailable)
            snippet_assessments.extend(
                _analyze_snippet_formats(
                    page,
                    options.snippet_evidence,
                    findings,
                    unavailable,
                )
            )
            _analyze_update_markers(page, findings)
            _analyze_intent(page, options, findings, unavailable)
            _analyze_viewport(page, options, findings, unavailable)
            _analyze_subject_matter(page, options, findings, unavailable)
            trust_assessments.append(
                _analyze_trust(
                    page,
                    options.trust_evidence,
                    options.subject_matter_evidence,
                    findings,
                    unavailable,
                )
            )
            _analyze_internal_link_context(page, options, findings, unavailable)
            briefs.append(_interview_brief(page, options))
            page_findings = [
                finding
                for key, finding in findings.items()
                if key not in initial_finding_ids and finding.affected_url == url
            ]
            decisions = {finding.decision for finding in page_findings}
            if len(decisions) > 1:
                decision = "NEEDS_HUMAN_REVIEW"
                reason = "Different evidence-backed checks suggest conflicting changes; a reviewer must resolve the conflict."
            elif decisions:
                decision = next(iter(decisions))
                reason = page_findings[0].rationale
            elif profile.topic_coverage_status == "supported_for_supplied_scope":
                decision = "KEEP"
                reason = "All explicitly supplied required topics were observed in the extracted text; this is limited to that scope and does not assess overall quality."
            else:
                decision = "NEEDS_HUMAN_REVIEW"
                reason = "No complete target scope was supplied, so completeness and a KEEP decision cannot be established."
            profiles.append(
                profile.model_copy(
                    update={
                        "provisional_decision": decision,
                        "decision_rationale": reason,
                    }
                )
            )

        _analyze_cross_page_duplicates(pages, findings, unavailable)
        _analyze_keyword_overlap(pages, options, findings)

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
        if not options.trust_evidence and not options.subject_matter_evidence:
            _unavailable(
                unavailable,
                "M6_TRUST_EVIDENCE",
                "No attributable first-party trust evidence was supplied; trust dimensions are not assessed.",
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
        ordered_unavailable = sorted(
            unavailable.values(), key=lambda item: item.check_id
        )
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
            snippet_assessments=snippet_assessments,
            trust_assessments=trust_assessments,
            integrated_evidence=_integrated_evidence(crawl, options),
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
    required_topics: list[str],
) -> PageContentProfile:
    text = page.main_text.strip()
    words = WORD_PATTERN.findall(text)
    sentences = [part for part in SENTENCE_PATTERN.split(text) if part.strip()]
    if not page.main_content_available:
        evidence_status = "unavailable" if not text else "partial"
    else:
        evidence_status = "available"
    if words and not sentences:
        sentences = [text]
    long_sentence_count = sum(
        len(WORD_PATTERN.findall(sentence)) > 30 for sentence in sentences
    )
    headings = page.heading_elements if page.heading_structure_available else []
    h1_count = sum(item.tag == "h1" for item in headings)
    h2_count = sum(item.tag == "h2" for item in headings)
    paragraphs = _paragraphs(page)
    fingerprints = (
        [item.fingerprint for item in page.content_blocks]
        if page.content_blocks_available
        else []
    )
    repeated = sum(count > 1 for count in Counter(fingerprints).values())
    intent: SearchIntent = _infer_intent(text, " ".join(page.headings))
    page_type = _infer_page_type(page)
    target: SearchIntent | None = next(
        (
            purpose.target_intent
            for purpose in options.page_purposes
            if purpose.url == str(page.final_url) and purpose.target_intent
        ),
        None,
    )
    missing_topics = _missing_topics(text, required_topics)
    reading_ease = (
        _flesch_reading_ease(words, sentences) if words and sentences else None
    )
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
        estimated_reading_ease=reading_ease,
        long_sentence_count=long_sentence_count,
        repeated_passage_groups=repeated,
        topic_coverage_status=(
            "not_assessed"
            if not required_topics or evidence_status == "unavailable"
            else "supported_for_supplied_scope"
            if not missing_topics
            else "candidate_gaps"
        ),
        covered_required_topics=[
            term for term in required_topics if term not in missing_topics
        ],
        missing_required_topics=missing_topics,
        inferred_page_type=page_type,
        inferred_intent=target or intent,
        intent_confidence=intent_confidence,
        provisional_decision="KEEP",
        decision_rationale="No deterministic content concern was identified from the supplied evidence; this is not a claim that the page is complete or high quality.",
    )


def _flesch_reading_ease(words: list[str], sentences: list[str]) -> float:
    syllables = sum(
        frequency * _syllable_count(word) for word, frequency in Counter(words).items()
    )
    score = (
        206.835
        - 1.015 * (len(words) / len(sentences))
        - 84.6 * (syllables / len(words))
    )
    return round(max(-100.0, min(120.0, score)), 2)


def _syllable_count(word: str) -> int:
    normalized = NON_ALPHA_PATTERN.sub("", word.casefold())
    if not normalized:
        return 1
    groups = SYLLABLE_GROUP_PATTERN.findall(normalized)
    count = len(groups)
    if normalized.endswith("e") and count > 1:
        count -= 1
    return max(1, count)


def _missing_topics(text: str, topics: list[str]) -> list[str]:
    if not topics:
        return []
    normalized = WHITESPACE_PATTERN.sub(" ", text.casefold())
    return [
        topic
        for topic in topics
        if WHITESPACE_PATTERN.sub(" ", topic.casefold()).strip() not in normalized
    ]


def _page_topic_terms(
    options: AdvancedContentAuditRequest,
    page: PageEvidence,
) -> list[str]:
    url = str(page.final_url)
    supplied = next(
        (
            purpose.required_topics
            for purpose in options.page_purposes
            if purpose.url == url
        ),
        [],
    )
    audit = options.keyword_evidence
    if audit is None:
        return list(dict.fromkeys(term.strip() for term in supplied if term.strip()))
    eligible_gaps = [
        gap.topic
        for gap in audit.topic_gaps
        if gap.evidence_sufficiency in {"high", "medium"}
        and gap.business_relevance in {"high", "medium"}
        and (not gap.page_urls or url in gap.page_urls)
    ]
    eligible_mappings = [
        item.keyword
        for item in audit.page_mappings
        if item.page_url == url
        and item.mapping_status == "candidate"
        and item.evidence_sufficiency in {"high", "medium"}
    ]
    eligible_entities = [
        entity.label for entity in audit.semantic_entities if url in entity.page_urls
    ]
    entity_labels = {
        entity.entity_id: [entity.label, *entity.aliases_observed]
        for entity in audit.semantic_entities
        if url in entity.page_urls
    }
    related_entity_labels = [
        label
        for relationship in audit.entity_relationships
        if url in relationship.evidence_page_urls
        for entity_id in (relationship.source_entity_id, relationship.target_entity_id)
        for label in entity_labels.get(entity_id, [])
    ]
    return list(
        dict.fromkeys(
            term.strip()
            for term in [
                *supplied,
                *eligible_gaps,
                *eligible_mappings,
                *eligible_entities,
                *related_entity_labels,
            ]
            if term.strip()
        )
    )[:20]


def _integrated_evidence(
    crawl: CrawlResponse,
    options: AdvancedContentAuditRequest,
) -> list[IntegratedEvidenceReference]:
    pages = {str(page.final_url): page for page in crawl.pages}
    output: list[IntegratedEvidenceReference] = []
    for url, page in pages.items():
        output.append(
            IntegratedEvidenceReference(
                module="M2",
                reference=f"content_fingerprint:{page.content_fingerprint}",
                url=url,
                observed_at=page.fetched_at,
                summary=f"Read-only main-content extraction source: {page.main_content_source}; available={page.main_content_available}.",
            )
        )
    if options.technical_evidence:
        output.extend(
            IntegratedEvidenceReference(
                module="M3",
                reference=f"technical:{finding.issue_id}",
                url=finding.affected_url,
                observed_at=finding.timestamp,
                summary=f"{finding.rule_id}: {finding.title}; status={finding.status}.",
            )
            for finding in options.technical_evidence.findings
        )
    if options.onpage_evidence:
        output.extend(
            IntegratedEvidenceReference(
                module="M4A",
                reference=f"onpage:{finding.finding_id}",
                url=finding.affected_url,
                observed_at=finding.timestamp,
                summary=f"{finding.rule_id}: {finding.title}; status={finding.status}.",
            )
            for finding in options.onpage_evidence.findings
        )
    if options.link_evidence:
        output.extend(
            IntegratedEvidenceReference(
                module="M4B",
                reference=f"link:{item.observation_id}",
                url=item.source_url,
                observed_at=item.provenance.page_fetched_at,
                summary=(
                    f"Internal link to {item.destination_url}; "
                    f"anchor classification={item.anchor.classification}; "
                    f"verification={item.verification_status}."
                ),
            )
            for item in options.link_evidence.observations
        )
    if options.keyword_evidence:
        audited_at = options.keyword_evidence.audited_at
        for entity in options.keyword_evidence.semantic_entities:
            for url in entity.page_urls:
                output.append(
                    IntegratedEvidenceReference(
                        module="M5",
                        reference=f"entity:{entity.entity_id}",
                        url=url,
                        observed_at=audited_at,
                        summary=f"Observed taxonomy entity: {entity.label} ({entity.category}).",
                    )
                )
        for mapping in options.keyword_evidence.page_mappings:
            output.append(
                IntegratedEvidenceReference(
                    module="M5",
                    reference=f"mapping:{mapping.keyword_id}",
                    url=mapping.page_url,
                    observed_at=audited_at,
                    summary=(
                        f"Candidate keyword mapping: {mapping.keyword}; "
                        f"intent compatibility={mapping.intent_compatibility}; "
                        f"evidence sufficiency={mapping.evidence_sufficiency}."
                    ),
                )
            )
        for gap in options.keyword_evidence.topic_gaps:
            for url in gap.page_urls or [crawl.requested_url]:
                output.append(
                    IntegratedEvidenceReference(
                        module="M5",
                        reference=f"topic_gap:{hashlib.sha256(gap.topic.encode()).hexdigest()[:16]}",
                        url=url,
                        observed_at=audited_at,
                        summary=f"Supplied topic candidate: {gap.topic}; status={gap.status}; relevance={gap.business_relevance}.",
                    )
                )
        for relationship in options.keyword_evidence.entity_relationships:
            for url in relationship.evidence_page_urls:
                output.append(
                    IntegratedEvidenceReference(
                        module="M5",
                        reference=(
                            f"relationship:{relationship.source_entity_id}:"
                            f"{relationship.target_entity_id}"
                        ),
                        url=url,
                        observed_at=audited_at,
                        summary=f"Co-observed entity relationship: {relationship.rationale}.",
                    )
                )
    return output[:3000]


def _analyze_depth(
    page: PageEvidence,
    profile: PageContentProfile,
    required_topics: list[str],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    if not required_topics:
        _unavailable(
            unavailable,
            "M6_CONTENT_DEPTH",
            "No verified target scope or sufficiently supported page-mapped topic evidence was supplied.",
            status="not_assessed",
        )
        return
    if profile.evidence_status == "unavailable":
        _unavailable(
            unavailable,
            "M6_CONTENT_DEPTH",
            "Content depth cannot be compared with the supplied scope without confirmed main-content extraction.",
        )
        return
    missing = profile.missing_required_topics
    if not missing:
        return
    _add_finding(
        findings,
        rule_id="M6_SCOPE_COVERAGE_GAP",
        page=page,
        title="Review coverage of supplied page scope",
        status="inferred",
        priority="medium",
        confidence=0.65,
        evidence=[
            ContentEvidence(
                reference="advanced_content.required_topics",
                observed="Required topics not observed verbatim in extracted text: "
                + ", ".join(missing),
                provenance="human-supplied page purpose and/or page-mapped validated M5 topic evidence",
            )
        ],
        decision="EXPAND",
        rationale="Some explicitly supplied scope topics were not found verbatim; this does not establish that they belong on the page.",
        recommendation="Ask the page owner whether the missing topics are required; add only accurate material supported by approved evidence.",
        limitations=[
            "Exact phrase matching misses paraphrases and does not measure overall completeness.",
            "No word-count target is used.",
        ],
        missing_information=[
            "Human confirmation of required scope and reliable source material for missing topics."
        ],
        acceptance_tests=[
            "Confirm each required topic is addressed or document why it is intentionally out of scope."
        ],
    )


def _analyze_readability(
    page: PageEvidence,
    profile: PageContentProfile,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    if profile.long_sentence_count == 0:
        return
    _add_finding(
        findings,
        rule_id="M6_READABILITY_REVIEW",
        page=page,
        title="Review long sentences for clarity",
        status="observed",
        priority="low",
        confidence=0.6,
        evidence=[
            ContentEvidence(
                reference="crawl.main_text",
                observed=(
                    f"{profile.long_sentence_count} sentence(s) exceed 30 word-tokenized "
                    f"words; estimated English Flesch reading-ease score "
                    f"{profile.estimated_reading_ease}."
                ),
                provenance=f"crawler main-text extraction ({page.main_content_source})",
            )
        ],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="Sentence length is a measurable review cue, not proof that prose is unclear.",
        recommendation="Read the flagged sentences in context and split or clarify only where meaning improves.",
        limitations=[
            "Sentence boundary and syllable counts are approximate.",
            "Flesch reading ease is an English-language estimate and is not a quality score.",
        ],
        missing_information=["Intended audience and editorial style requirements."],
        acceptance_tests=[
            "A human reviewer confirms revised prose remains accurate and easier to understand."
        ],
    )


def _analyze_generic_language(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    text = page.main_text.casefold()
    matches = [
        phrase for phrase in (*GENERIC_PHRASES, *JARGON_MARKERS) if phrase in text
    ]
    if not matches:
        return
    _add_finding(
        findings,
        rule_id="M6_GENERIC_LANGUAGE_REVIEW",
        page=page,
        title="Review generic or jargon-heavy wording",
        status="inferred",
        priority="low",
        confidence=0.5,
        evidence=[
            ContentEvidence(
                reference="crawl.main_text",
                observed="Matched review cues: " + ", ".join(matches[:8]),
                provenance=f"visible main-content extraction ({page.main_content_source})",
            )
        ],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="Phrase and jargon matches are editorial review cues and do not reliably detect generic authorship.",
        recommendation="Replace only wording that lacks concrete, page-specific information with substantiated examples or precise language.",
        limitations=[
            "This is not AI-authorship detection and does not assess factual accuracy."
        ],
        missing_information=[
            "Approved differentiation and concrete first-party examples, if applicable."
        ],
        acceptance_tests=[
            "Confirm revised language is specific, factual, and approved by the content owner."
        ],
    )


def _paragraphs(page: PageEvidence) -> list[str]:
    if page.content_blocks_available:
        return [block.excerpt for block in page.content_blocks if block.excerpt.strip()]
    return [
        part.strip() for part in re.split(r"\n\s*\n", page.main_text) if part.strip()
    ]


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
        evidence=[
            ContentEvidence(
                reference="crawl.content_blocks",
                observed=f"{len(duplicates)} repeated paragraph fingerprint group(s); sample: {sample}",
                provenance="crawler paragraph fingerprint and bounded excerpt",
            )
        ],
        decision="SHORTEN",
        rationale="Identical extracted paragraph fingerprints indicate repeated main-content passages.",
        recommendation="Review the repeated passages and retain only the version that contributes distinct information.",
        limitations=["Only the crawler's bounded paragraph sample is compared."],
        missing_information=["Editorial intent and whether repetition is deliberate."],
        acceptance_tests=[
            "Confirm retained passages are distinct and preserve all necessary factual detail."
        ],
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
            evidence=[
                ContentEvidence(
                    reference="crawl.heading_elements",
                    observed=f"Observed {len(h1s)} H1 heading(s) across {len(page.heading_elements)} headings.",
                    provenance="crawler heading element extraction",
                )
            ],
            decision="RESTRUCTURE",
            rationale="The extracted heading outline does not contain exactly one H1; review hierarchy and section grouping.",
            recommendation="Review the heading outline for a clear page-level heading and logically nested sections.",
            limitations=[
                "A heading count alone does not establish whether the content is clear or complete."
            ],
            missing_information=[
                "Rendered accessibility tree and intended information architecture."
            ],
            acceptance_tests=[
                "Verify headings describe their sections and form a coherent outline."
            ],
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
            evidence=[
                ContentEvidence(
                    reference="crawl.heading_elements",
                    observed="Heading level jumps: " + "; ".join(jumps[:5]),
                    provenance="crawler heading element extraction",
                )
            ],
            decision="RESTRUCTURE",
            rationale="The extracted outline skips one or more heading levels; grouping and intended hierarchy require human review.",
            recommendation="Review the outline and use nested heading levels to express section relationships.",
            limitations=[
                "Heading order alone does not establish a usability or ranking problem."
            ],
            missing_information=["Rendered outline and authoring intent."],
            acceptance_tests=[
                "Verify heading order is meaningful to readers and assistive technology."
            ],
        )


def _analyze_marketing_claims(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    text = page.main_text.casefold()
    phrases = [phrase for phrase in MARKETING_PHRASES if phrase in text]
    claims = [marker for marker in CLAIM_MARKERS if marker in text]
    multipliers = list(
        re.finditer(r"\b\d+(?:\.\d+)?\s*(?:x\b|×)", page.main_text, re.IGNORECASE)
    )
    if not phrases and not claims and not multipliers:
        return
    detected = (phrases + claims)[:8]
    snippets = [
        page.main_text[max(0, match.start() - 70) : match.end() + 130].strip()
        for match in multipliers[:3]
    ]
    for marker in detected:
        position = text.find(marker)
        excerpt = page.main_text[
            max(0, position - 70) : position + len(marker) + 130
        ].strip()
        if excerpt not in snippets and len(snippets) < 5:
            snippets.append(excerpt)
    _add_finding(
        findings,
        rule_id="M6_CLAIM_REVIEW",
        page=page,
        title="Verify promotional and factual claims",
        status="inferred",
        priority="medium",
        confidence=0.75,
        evidence=[
            ContentEvidence(
                reference="crawl.main_text",
                observed=(
                    "Matched language: "
                    + ", ".join(detected)
                    + "; observed claim excerpts: "
                    + " | ".join(snippets)
                )[:1000],
                provenance=f"visible main-content extraction ({page.main_content_source})",
            )
        ],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="Heuristic language markers identify statements that may require substantiation; they do not prove a claim is false.",
        recommendation="Have the owner verify each claim by documenting its metric, baseline, period, scope and supporting source. Distinguish general claims from project-specific results; different figures under different conditions are not automatically contradictory.",
        limitations=[
            "Phrase matching is a review cue, not a factual verification or AI-authorship detector."
        ],
        missing_information=["Approved supporting documentation and claim owner."],
        acceptance_tests=[
            "Confirm every retained claim is accurate, current, and supported by approved evidence."
        ],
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
        _unavailable(
            unavailable,
            "M6_TOPIC_COVERAGE",
            "Topic coverage requires confirmed main-content extraction.",
        )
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
        evidence=[
            ContentEvidence(
                reference="keyword_audit.validated_topics",
                observed="Validated supplied topic terms not found in extracted main text: "
                + ", ".join(missing),
                provenance="validated M5 keyword/topic audit plus crawler main text",
            )
        ],
        decision="EXPAND",
        rationale="A supplied validated topic term is absent from the extracted text; absence does not establish that a page should cover it.",
        recommendation="Review whether any omitted supplied topics support the page purpose; add only material that is accurate and useful.",
        limitations=[
            "Text matching does not account for synonyms, context, or topic relevance."
        ],
        missing_information=[
            "Human confirmation of page purpose and subject-matter relevance."
        ],
        acceptance_tests=[
            "Confirm additions are supported by first-party evidence and fit the page's approved purpose."
        ],
    )


def _analyze_snippet_opportunities(
    page: PageEvidence,
    terms: list[str],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    questions = [
        term
        for term in terms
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
    if all(
        question.casefold().rstrip("?") in page.main_text.casefold()
        for question in sample
    ):
        return
    _add_finding(
        findings,
        rule_id="M6_ANSWER_FORMAT_OPPORTUNITY",
        page=page,
        title="Review a direct-answer content format",
        status="inferred",
        priority="low",
        confidence=0.5,
        evidence=[
            ContentEvidence(
                reference="keyword_audit.validated_topics",
                observed="Supplied question-shaped terms: " + "; ".join(sample),
                provenance="validated M5 keyword evidence and crawler main text",
            )
        ],
        decision="EXPAND",
        rationale="Supplied question-shaped terms are not present verbatim in the extracted page text; relevance and answerability require review.",
        recommendation="If relevant to the approved page purpose, consider a concise evidence-backed answer, definition, steps, or comparison format. No featured snippet or ranking is promised.",
        limitations=[
            "Exact text matching misses paraphrases and cannot establish search-result display."
        ],
        missing_information=["Approved query intent and verified answer evidence."],
        acceptance_tests=[
            "Confirm any answer is accurate, directly responsive, and supported by approved evidence."
        ],
    )


def _analyze_snippet_formats(
    page: PageEvidence,
    evidence_items: list[SnippetEvidence],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> list[SnippetAssessment]:
    page_url = str(page.final_url)
    items = [item for item in evidence_items if item.url == page_url]
    if not items:
        _unavailable(
            unavailable,
            "M6_FEATURED_SNIPPET_FORMATS",
            "Rendered definition, answer, list, steps, and comparison-format evidence was not supplied.",
        )
        return []
    assessments: list[SnippetAssessment] = []
    for item in items:
        observed_formats = list(
            dict.fromkeys(format_item.format for format_item in item.formats)
        )
        heading_text = " ".join(
            format_item.heading or "" for format_item in item.formats
        ).casefold()
        for query in item.target_queries:
            query_phrase = query.casefold().strip().rstrip("?")
            aligned = bool(query_phrase and query_phrase in heading_text)
            has_candidate = bool(observed_formats)
            assessments.append(
                SnippetAssessment(
                    url=page_url,
                    target_query=query,
                    observed_formats=observed_formats,
                    heading_query_alignment=(
                        "aligned"
                        if aligned
                        else "not_observed"
                        if has_candidate
                        else "not_assessed"
                    ),
                    status=(
                        "observed"
                        if has_candidate and aligned
                        else "candidate_gap"
                        if not has_candidate or not aligned
                        else "unavailable"
                    ),
                    limitation=(
                        "A supplied content format and exact heading/query phrase are editorial evidence only; "
                        "they do not predict featured-snippet eligibility or display."
                    ),
                )
            )
            if not has_candidate or not aligned:
                observed = (
                    f"Query {query!r}; observed formats: {', '.join(observed_formats) or 'none'}; "
                    f"heading/query phrase alignment: {'observed' if aligned else 'not observed'}."
                )
                _add_finding(
                    findings,
                    rule_id="M6_SNIPPET_FORMAT_REVIEW",
                    page=page,
                    title="Review query-aligned answer format",
                    status="inferred",
                    priority="low",
                    confidence=0.5,
                    evidence=[
                        ContentEvidence(
                            reference="snippet_evidence.formats",
                            observed=observed,
                            provenance=f"rendered content structure supplied by {item.source} at {item.observed_at.isoformat()}",
                        )
                    ],
                    decision="NEEDS_HUMAN_REVIEW",
                    rationale="The supplied rendered-format evidence does not establish a query-aligned answer structure.",
                    recommendation="If useful and factually supportable, have an editor review whether a definition, direct answer, Q&A, steps, list, or comparison format fits the query.",
                    limitations=[
                        "No featured-snippet placement, search display, or ranking is predicted."
                    ],
                    missing_information=[
                        "Verified answer and independently supported query intent."
                    ],
                    acceptance_tests=[
                        "Confirm the format is accurate, useful, and aligned with the approved page purpose."
                    ],
                )
    return assessments


def _analyze_update_markers(
    page: PageEvidence,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    dated_claims = re.findall(
        r"\b(?:as of|updated in|in)\s+(20\d{2}(?:-\d{2}(?:-\d{2})?)?)\b",
        page.main_text.casefold(),
    )
    if not dated_claims:
        return
    _add_finding(
        findings,
        rule_id="M6_TIME_SENSITIVE_CLAIM",
        page=page,
        title="Verify time-sensitive statements",
        status="inferred",
        priority="low",
        confidence=0.6,
        evidence=[
            ContentEvidence(
                reference="crawl.main_text",
                observed="Explicit date/year markers: " + ", ".join(dated_claims[:8]),
                provenance=f"visible main-content extraction ({page.main_content_source})",
            )
        ],
        decision="UPDATE",
        rationale="Explicit dates provide a point for review; they do not establish that the information is outdated.",
        recommendation="Ask the statement owner to verify dated information against an approved source before describing it as current.",
        limitations=[
            "No external source, publication history, or current-state verification was consulted."
        ],
        missing_information=["Claim owner, source, and current verification date."],
        acceptance_tests=[
            "Verify current statements against an approved source and record the review date."
        ],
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
        limitations=[
            "Only pages with available crawler paragraph fingerprints are compared."
        ],
        missing_information=[
            "Page purpose, canonical intent, and business rationale for each URL."
        ],
        acceptance_tests=[
            "Confirm each page has distinct purpose and any shared passage is deliberate and accurate."
        ],
    )


def _analyze_keyword_overlap(
    pages: list[PageEvidence],
    options: AdvancedContentAuditRequest,
    findings: dict[str, AdvancedContentFinding],
) -> None:
    audit = options.keyword_evidence
    page_by_url = {str(page.final_url): page for page in pages}
    if audit is None:
        return
    for candidate in audit.cannibalization_candidates:
        if candidate.evidence_sufficiency not in {"medium", "high"}:
            continue
        matched_pages = [
            page_by_url[url] for url in candidate.page_urls if url in page_by_url
        ]
        if len(matched_pages) < 2:
            continue
        _add_finding(
            findings,
            rule_id="M6_M5_OVERLAPPING_PAGE_COVERAGE",
            page=matched_pages[0],
            title="Review potentially overlapping topic coverage",
            status="inferred",
            priority="low",
            confidence=min(candidate.content_overlap, 0.75),
            evidence=[
                ContentEvidence(
                    reference=f"keyword_audit.cannibalization.{candidate.candidate_id}",
                    observed=(
                        f"Shared topics: {', '.join(candidate.shared_topics)}; "
                        f"M5 content-overlap estimate: {candidate.content_overlap:.2f}; "
                        f"query evidence present: {candidate.search_query_evidence_present}."
                    ),
                    provenance="validated M5 candidate; not proof of search cannibalization",
                ),
                *[
                    ContentEvidence(
                        reference=f"m2.page:{page.final_url}",
                        observed=f"Supplied page in overlapping-topic candidate: {page.final_url}",
                        provenance="M2 crawl evidence",
                    )
                    for page in matched_pages[1:]
                ],
            ],
            decision="NEEDS_HUMAN_REVIEW",
            rationale="M5 reported candidate topic overlap; this does not establish competing rankings or justify URL consolidation.",
            recommendation="Compare page purpose, complete content, intent, and independently verified query evidence before changing either page.",
            limitations=[
                "M5 candidate scores are not search-volume or ranking evidence.",
                "No page or URL is automatically merged, removed, or redirected.",
            ],
            missing_information=[
                "Independent query-level performance and business-owner page-purpose review."
            ],
            acceptance_tests=[
                "Confirm each page's purpose and supporting evidence before approving any overlap remediation."
            ],
        )


def _analyze_intent(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    page_url = str(page.final_url)
    page_purpose = next(
        (item for item in options.page_purposes if item.url == page_url),
        None,
    )
    if page_purpose and page_purpose.landing_expectation:
        expectation = page_purpose.landing_expectation.casefold().strip()
        if expectation not in page.main_text.casefold():
            _add_finding(
                findings,
                rule_id="M6_LANDING_EXPECTATION_REVIEW",
                page=page,
                title="Review landing-page expectation alignment",
                status="inferred",
                priority="medium",
                confidence=0.55,
                evidence=[
                    ContentEvidence(
                        reference="page_purposes.landing_expectation",
                        observed=f"Supplied landing expectation: {page_purpose.landing_expectation}",
                        provenance=f"page purpose supplied by {page_purpose.supplied_by}; compared with crawler main text",
                    )
                ],
                decision="NEEDS_HUMAN_REVIEW",
                rationale="The supplied expectation phrase was not found verbatim in main text; this does not establish a user or search-result mismatch.",
                recommendation="Review the rendered page opening and navigation against the documented landing-page expectation.",
                limitations=[
                    "Exact phrase matching misses paraphrases and does not observe search results, user behavior, or Google returns."
                ],
                missing_information=[
                    "Rendered first-screen and independent query-expectation evidence."
                ],
                acceptance_tests=[
                    "A human confirms the page promptly addresses the documented visitor expectation."
                ],
            )
    supplied = next(
        (
            purpose
            for purpose in options.page_purposes
            if purpose.url == str(page.final_url) and purpose.target_intent
        ),
        None,
    )
    if supplied is None:
        _unavailable(
            unavailable,
            "M6_APPROVED_INTENT",
            "No human-supplied target intent was provided; inferred intent is not treated as a target.",
        )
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
        evidence=[
            ContentEvidence(
                reference="page_purposes.target_intent",
                observed=f"Human-supplied target intent: {supplied.target_intent}; text indicators suggest: {inferred}.",
                provenance=f"page purpose supplied by {supplied.supplied_by}; heuristic text scan of crawler evidence",
            )
        ],
        decision="RESTRUCTURE",
        rationale="Observed text cues differ from the human-supplied target intent and warrant review, not a definitive mismatch claim.",
        recommendation="Review the opening, headings, and information hierarchy against the approved page purpose.",
        limitations=[
            "Keyword indicators cannot establish actual query intent or search-result behavior."
        ],
        missing_information=["Independent query and search-result evidence."],
        acceptance_tests=[
            "Have a human reviewer confirm the intended audience and task are clear from supplied content."
        ],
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
        _unavailable(
            unavailable,
            "M6_ABOVE_FOLD",
            "Viewport-specific text is not available for this page.",
        )
        return
    page_url = str(page.final_url)
    purpose = next(
        (item for item in options.page_purposes if item.url == page_url),
        None,
    )
    provenance = (
        f"rendered viewport evidence supplied by {viewport.source} "
        f"at {viewport.observed_at.isoformat()} ({viewport.viewport_width}x{viewport.viewport_height})"
    )
    if viewport.primary_cta_visible is None:
        _unavailable(
            unavailable,
            "M6_PRIMARY_CTA_POSITION",
            "The supplied viewport evidence does not state whether the primary CTA was visible.",
        )
    elif not viewport.primary_cta_visible:
        _add_finding(
            findings,
            rule_id="M6_PRIMARY_CTA_POSITION",
            page=page,
            title="Review primary CTA visibility",
            status="observed",
            priority="low",
            confidence=0.8,
            evidence=[
                ContentEvidence(
                    reference="viewport_evidence.primary_cta_visible",
                    observed=f"Primary CTA was reported not visible; text: {viewport.primary_cta_text or 'not supplied'}.",
                    provenance=provenance,
                )
            ],
            decision="NEEDS_HUMAN_REVIEW",
            rationale="The supplied rendered viewport observation places the primary CTA outside the captured first screen.",
            recommendation="Review CTA placement against the approved page goal and accessible navigation needs.",
            limitations=["No conversion or performance effect is inferred."],
            missing_information=["Page goal and intended device-specific layout."],
            acceptance_tests=[
                "Confirm the CTA is findable and its placement serves the approved page goal."
            ],
        )
    if viewport.visible_heading is None:
        _unavailable(
            unavailable,
            "M6_VISIBLE_HEADING",
            "The supplied viewport evidence does not identify a rendered visible heading.",
        )
    elif page.heading_elements and viewport.visible_heading not in {
        heading.text for heading in page.heading_elements
    }:
        _add_finding(
            findings,
            rule_id="M6_VISIBLE_HEADING",
            page=page,
            title="Review visible heading and content outline",
            status="inferred",
            priority="low",
            confidence=0.7,
            evidence=[
                ContentEvidence(
                    reference="viewport_evidence.visible_heading",
                    observed=f"Rendered heading {viewport.visible_heading!r} does not exactly match an extracted heading.",
                    provenance=provenance,
                )
            ],
            decision="NEEDS_HUMAN_REVIEW",
            rationale="The rendered heading and crawl heading outline differ; responsive or dynamic rendering may explain the difference.",
            recommendation="Review the rendered heading and accessible outline together.",
            limitations=[
                "No browser rendering or visual comparison is performed by this engine."
            ],
            missing_information=["Rendered DOM and intended heading hierarchy."],
            acceptance_tests=[
                "Confirm the visible heading accurately introduces the supplied page content."
            ],
        )
    if viewport.hero_message is None:
        _unavailable(
            unavailable,
            "M6_HERO_MESSAGE",
            "No explicit rendered hero-message transcription was supplied.",
        )
    elif purpose and purpose.landing_expectation:
        expected_words = set(
            WORD_PATTERN.findall(purpose.landing_expectation.casefold())
        )
        hero_words = set(WORD_PATTERN.findall(viewport.hero_message.casefold()))
        if expected_words and not expected_words.issubset(hero_words):
            _add_finding(
                findings,
                rule_id="M6_HERO_EXPECTATION_REVIEW",
                page=page,
                title="Review hero message against page expectation",
                status="inferred",
                priority="low",
                confidence=0.55,
                evidence=[
                    ContentEvidence(
                        reference="viewport_evidence.hero_message",
                        observed=f"Supplied hero message: {viewport.hero_message}",
                        provenance=provenance,
                    ),
                    ContentEvidence(
                        reference="page_purposes.landing_expectation",
                        observed=f"Supplied expectation: {purpose.landing_expectation}",
                        provenance=f"page purpose supplied by {purpose.supplied_by}",
                    ),
                ],
                decision="NEEDS_HUMAN_REVIEW",
                rationale="The explicit hero transcription does not contain the expectation's exact terms; paraphrase may still be appropriate.",
                recommendation="Have a human compare the rendered hero message with the documented visitor expectation.",
                limitations=[
                    "Token overlap is not a semantic or behavioral assessment."
                ],
                missing_information=[
                    "Approved visitor task and human review of rendered page."
                ],
                acceptance_tests=[
                    "Confirm the hero communicates the approved page purpose without unsupported claims."
                ],
            )
    if not viewport.below_fold_headings:
        _unavailable(
            unavailable,
            "M6_BELOW_FOLD_HIERARCHY",
            "No rendered below-the-fold heading sequence was supplied.",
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
        _unavailable(
            unavailable,
            "M6_FIRST_PARTY_EVIDENCE",
            "No subject-matter evidence was supplied; expertise, experience, or credibility is not assessed.",
        )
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
        acceptance_tests=[
            "Confirm every public proof point is accurate, attributable, current, and approved."
        ],
    )


def _analyze_trust(
    page: PageEvidence,
    trust_items: list[TrustEvidence],
    subject_items: list[SubjectMatterEvidence],
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> TrustAssessment:
    url = str(page.final_url)
    scoped_trust = [item for item in trust_items if item.url == url]
    scoped_subject = [item for item in subject_items if item.url == url]
    category_names = {
        "firsthand_experience",
        "expertise",
        "author_transparency",
        "company_transparency",
        "source_credibility",
        "claim_support",
        "credential",
    }
    observed = {item.category for item in scoped_trust}
    if scoped_subject:
        observed.add("firsthand_experience")
        observed.add("expertise")
    missing = sorted(category_names - observed)
    if missing:
        _unavailable(
            unavailable,
            "M6_TRUST_EVIDENCE",
            "Not assessed for supplied evidence dimensions: " + ", ".join(missing),
        )
    draft = [item for item in scoped_trust if item.approval_status != "human_approved"]
    if draft:
        _add_finding(
            findings,
            rule_id="M6_UNAPPROVED_TRUST_EVIDENCE",
            page=page,
            title="Verify supplied trust evidence before use",
            status="human_supplied",
            priority="medium",
            confidence=1.0,
            evidence=[
                ContentEvidence(
                    reference=f"trust_evidence.{item.evidence_id}",
                    observed=item.statement,
                    provenance=f"{item.category}; supplied by {item.source_name}; {item.approval_status}",
                )
                for item in draft[:10]
            ],
            decision="NEEDS_HUMAN_REVIEW",
            rationale="Trust-related evidence is supplied but is not marked human-approved.",
            recommendation="Verify attribution, source credibility, claim support, and approval with the responsible owner before publication.",
            limitations=[
                "This is a qualitative evidence inventory, not a truth, authority, or ranking assessment."
            ],
            missing_information=[
                "Independent source verification where a claim requires it."
            ],
            acceptance_tests=[
                "Confirm each proof point is accurate, attributable, current, and approved."
            ],
        )
    ids = [item.evidence_id for item in scoped_trust]
    ids.extend(item.evidence_id for item in scoped_subject)
    return TrustAssessment(
        url=url,
        observed_categories=sorted(observed),
        categories_not_assessed=missing,
        evidence_ids=ids[:20],
    )


def _analyze_internal_link_context(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
    findings: dict[str, AdvancedContentFinding],
    unavailable: dict[str, UnavailableContentCheck],
) -> None:
    audit = options.link_evidence
    if audit is None:
        _unavailable(
            unavailable,
            "M6_INTERNAL_LINK_CONTEXT",
            "No validated M4B internal-link audit was supplied.",
        )
        return
    page_url = str(page.final_url)
    observations = [
        item
        for item in audit.observations
        if item.source_url == page_url
        and (
            item.anchor.ambiguous
            or item.anchor.potentially_misleading
            or item.anchor.accessible_label_status == "missing"
        )
    ]
    if not observations:
        return
    _add_finding(
        findings,
        rule_id="M6_INTERNAL_LINK_ACCESSIBILITY_REVIEW",
        page=page,
        title="Review internal-link clarity and accessibility",
        status="observed",
        priority="low",
        confidence=0.85,
        evidence=[
            ContentEvidence(
                reference=f"m4b.link_observation.{item.observation_id}",
                observed=(
                    f"Anchor status={item.anchor.classification}; "
                    f"label status={item.anchor.accessible_label_status}; "
                    f"destination={item.destination_url}"
                ),
                provenance=(
                    f"M4B crawler link observation from {item.source_url} "
                    f"fetched at {item.provenance.page_fetched_at.isoformat()}"
                ),
            )
            for item in observations[:10]
        ],
        decision="NEEDS_HUMAN_REVIEW",
        rationale="M4B flagged link-label evidence that may affect content navigation; destination meaning requires human review.",
        recommendation="Review affected anchor text and accessible labels against the destination page purpose.",
        limitations=[
            "This check uses M4B internal-link evidence and does not assess external backlinks."
        ],
        missing_information=[
            "Human confirmation that link labels describe their destinations in context."
        ],
        acceptance_tests=[
            "Verify each reviewed link is understandable and accurately labeled for assistive technology."
        ],
    )


def _interview_brief(
    page: PageEvidence,
    options: AdvancedContentAuditRequest,
) -> ExpertInterviewBrief:
    page_url = str(page.final_url)
    subject_items = [
        item for item in options.subject_matter_evidence if item.url == page_url
    ]
    trust_items = [item for item in options.trust_evidence if item.url == page_url]
    observed_categories = {item.category for item in trust_items}
    questions: list[ExpertQuestion] = []
    if not subject_items:
        questions.extend(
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
        )
    if "author_transparency" not in observed_categories:
        questions.append(
            ExpertQuestion(
                question="Who is accountable for this page, and what approved author or reviewer information should readers see?",
                evidence_gap="No author-transparency evidence was supplied.",
            )
        )
    if "company_transparency" not in observed_categories:
        questions.append(
            ExpertQuestion(
                question="Which company identity, contact, or service-area details are approved and relevant to this page?",
                evidence_gap="No company-transparency evidence was supplied.",
            )
        )
    if "source_credibility" not in observed_categories:
        questions.append(
            ExpertQuestion(
                question="Which primary sources can substantiate the page's important factual statements?",
                evidence_gap="No source-credibility evidence was supplied.",
            )
        )
    if "claim_support" not in observed_categories:
        questions.append(
            ExpertQuestion(
                question="Which factual or comparative claims need an owner, supporting document, and review date?",
                evidence_gap="No claim-support evidence was supplied.",
            )
        )
    return ExpertInterviewBrief(
        affected_url=page_url,
        questions=questions,
        requested_proof_points=list(
            dict.fromkeys(
                [
                    "Documented process details, if relevant to the approved page purpose.",
                    "Evidence and owner for each specific factual or comparative claim.",
                    *[
                        f"Evidence for {item.category}: {item.evidence_id}"
                        for item in trust_items
                        if item.approval_status != "human_approved"
                    ],
                ]
            )
        )[:20],
        source_material_to_request=list(
            dict.fromkeys(
                [
                    "Approved technical documentation or first-party records.",
                    "Named claim owner and review/approval date.",
                    *[
                        f"Approval record for {item.evidence_id}"
                        for item in trust_items
                        if item.approval_status != "human_approved"
                    ],
                ]
            )
        )[:20],
    )


def _infer_intent(text: str, headings: str) -> SearchIntent:
    sample = f"{text[:3000]} {headings}".casefold()
    counts: dict[SearchIntent, int] = {
        intent: sum(sample.count(marker) for marker in markers)
        for intent, markers in INTENT_MARKERS.items()
    }
    best: SearchIntent = max(counts, key=lambda intent: counts[intent])
    return best if counts[best] else "unknown"


def _infer_page_type(page: PageEvidence) -> str:
    path = (page.final_url.path or "").casefold()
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
    terms: list[str] = [candidate.keyword for candidate in audit.keywords]
    for cluster in audit.keyword_clusters:
        terms.extend([cluster.main_topic, *cluster.keywords])
    for gap in audit.topic_gaps:
        terms.append(gap.topic)
    for entity in audit.semantic_entities:
        terms.append(entity.label)
    return list(
        dict.fromkeys(
            term.strip() for term in terms if isinstance(term, str) and term.strip()
        )
    )[:100]


def _add_finding(
    findings: dict[str, AdvancedContentFinding],
    *,
    rule_id: str,
    page: PageEvidence,
    title: str,
    status: EvidenceStatus,
    priority: Literal["high", "medium", "low", "info"],
    confidence: float,
    evidence: list[ContentEvidence],
    decision: ContentDecision,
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
    status: Literal["not_assessed", "unavailable"] = "unavailable",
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
