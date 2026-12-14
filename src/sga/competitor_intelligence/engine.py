import hashlib
import re
import unicodedata
from functools import lru_cache

from sga.advanced_content.engine import TextQualitySignals, measure_text_quality
from sga.advanced_content.schemas import (
    AdvancedContentAuditResponse,
    AdvancedContentFinding,
    PageContentProfile,
    TrustAssessment,
)
from sga.competitor_intelligence.schemas import (
    MAX_COMPETITOR_RELATION_OBSERVATIONS_PER_PAGE,
    ComparisonDimension,
    ComparisonObservation,
    ComparisonStatus,
    CompetitorAuditRequest,
    CompetitorAuditResponse,
    CompetitorCandidate,
    CompetitorGap,
    CompetitorOpportunity,
    CompetitorPageEvidence,
    CompetitorQualification,
    CompetitorTrustEvidence,
    EvidenceReviewStatus,
)
from sga.crawler.schemas import PageEvidence
from sga.keyword_audit.schemas import KeywordCluster, KeywordPageMapping

WORD_PATTERN = re.compile(r"[\w]+", re.UNICODE)


class CompetitorIntelligenceEngine:
    """Deterministic comparisons limited to the evidence explicitly supplied."""

    def analyze(self, request: CompetitorAuditRequest) -> CompetitorAuditResponse:
        guava_pages = {
            str(page.final_url): page for page in request.guava_crawl_evidence.pages
        }
        selected_pages = [
            guava_pages[str(url)] for url in request.guava_service_page_urls
        ]
        normalized_guava_texts = {
            str(page.final_url): _normalize(
                " ".join((page.page_title or "", *page.headings, page.main_text))
            )
            for page in selected_pages
        }
        normalized_guava_text = " ".join(
            normalized_guava_texts[str(page.final_url)] for page in selected_pages
        )
        normalized_target_services = [
            (service, _normalize(service)) for service in request.target_services
        ]
        topics = [
            (topic, references, _normalize(topic))
            for topic, references in self._comparison_topics(request)
        ]
        qualifications = {
            candidate.candidate_id: self._qualify(candidate, request)
            for candidate in request.candidates
        }
        comparisons: list[ComparisonObservation] = []
        gaps: dict[str, CompetitorGap] = {}
        opportunities: dict[str, CompetitorOpportunity] = {}
        for candidate in request.candidates:
            if request.homepage_comparison_only:
                # Observable homepage structure can be compared without asserting
                # a direct business relationship or a service-page content gap.
                for page in candidate.pages:
                    refs = {
                        "candidate_id": candidate.candidate_id,
                        "competitor_page_url": page.url,
                        "competitor_evidence_refs": [page.evidence_id],
                        "guava_evidence_refs": [
                            f"M2:{p.final_url}" for p in selected_pages
                        ],
                    }
                    first_headings = [h for p in selected_pages for h in p.headings]
                    common = sorted(
                        set(map(_normalize, first_headings))
                        & set(map(_normalize, page.headings))
                    )
                    comparisons.append(
                        ComparisonObservation(
                            **refs,
                            dimension="heading_organization",
                            status="observed",
                            summary=(
                                f"Selected first-party homepage(s): {len(first_headings)} extracted headings; candidate homepage: {len(page.headings)}. Exact shared heading labels: {', '.join(common[:3]) or 'none observed'}. Counts describe structure, not quality or search performance."
                            )[:500],
                        )
                    )
                    comparisons.append(
                        ComparisonObservation(
                            **refs,
                            dimension="content_extent",
                            status="observed",
                            summary=f"Extracted text contains {sum(len(WORD_PATTERN.findall(p.main_text)) for p in selected_pages)} first-party words and {len(WORD_PATTERN.findall(page.main_text))} candidate words. Extraction is bounded and may be incomplete; word count is not a quality score.",
                        )
                    )
                    comparisons.append(
                        ComparisonObservation(
                            **refs,
                            dimension="service_coverage",
                            status="not_assessed",
                            summary="A homepage sample does not establish service-page gaps or direct business competition. Verify business services, audience and market before drawing those conclusions.",
                        )
                    )
                continue
            if qualifications[candidate.candidate_id].classification not in {
                "direct_competitor",
                "adjacent_competitor",
            }:
                continue
            for competitor_page in candidate.pages:
                if competitor_page.page_type != "service":
                    continue
                competitor_text = _normalize(
                    " ".join(
                        (
                            competitor_page.title,
                            *competitor_page.headings,
                            competitor_page.main_text,
                        )
                    )
                )
                comparisons.extend(
                    self._compare_page(
                        candidate,
                        competitor_page,
                        selected_pages,
                        request,
                        competitor_text,
                        normalized_guava_text,
                        normalized_target_services,
                    )
                )
                semantic_comparisons, semantic_gaps, semantic_opportunities = (
                    self._semantic_intelligence(
                        candidate,
                        competitor_page,
                        selected_pages,
                        request,
                    )
                )
                comparisons.extend(semantic_comparisons)
                for gap in semantic_gaps:
                    gaps.setdefault(gap.finding_id, gap)
                for opportunity in semantic_opportunities:
                    opportunities.setdefault(opportunity.opportunity_id, opportunity)
                snippet_observations = self._snippet_intelligence(
                    candidate,
                    competitor_page,
                    selected_pages,
                    request,
                )
                comparisons.extend(snippet_observations)
                for observation in snippet_observations:
                    if observation.status != "candidate":
                        continue
                    snippet_id = hashlib.sha256(
                        (
                            f"{candidate.candidate_id}|snippet|"
                            f"{competitor_page.evidence_id}|"
                            f"{'|'.join(observation.competitor_evidence_refs)}|"
                            f"{observation.summary}"
                        ).encode()
                    ).hexdigest()[:16]
                    opportunities.setdefault(
                        f"M7-{snippet_id}",
                        CompetitorOpportunity(
                            opportunity_id=f"M7-{snippet_id}",
                            candidate_id=candidate.candidate_id,
                            affected_url=min(request.guava_service_page_urls, key=str),
                            opportunity=(
                                "Human-review whether a clearer, query-aligned answer "
                                "format would serve the supplied page purpose."
                            ),
                            classification="improve_content_clarity",
                            evidence_sufficiency="low",
                            priority="not_prioritized",
                            priority_rationale="No search-result or business-impact evidence is supplied.",
                            confidence="low",
                            competitor_evidence_refs=observation.competitor_evidence_refs,
                            guava_evidence_refs=observation.guava_evidence_refs,
                            acceptance_test=(
                                "An editor verifies the approved query, page purpose, "
                                "accuracy, and factual support; no SERP placement is claimed."
                            ),
                            observed_comparison=observation.summary,
                            limitations=[
                                "Caller-supplied content-format annotations are unverified.",
                                "No Google featured-snippet ownership or acquisition is inferred.",
                            ],
                        ),
                    )
                trust_opportunity = self._trust_research_opportunity(
                    candidate,
                    competitor_page,
                    selected_pages,
                    request,
                )
                if trust_opportunity is not None:
                    opportunities.setdefault(
                        trust_opportunity.opportunity_id,
                        trust_opportunity,
                    )
                use_case_opportunity = self._use_case_research_opportunity(
                    candidate,
                    competitor_page,
                    selected_pages,
                    request,
                )
                if use_case_opportunity is not None:
                    opportunities.setdefault(
                        use_case_opportunity.opportunity_id,
                        use_case_opportunity,
                    )
                for service, m5_refs, normalized_service in topics:
                    competitor_observed = _contains_phrase(
                        competitor_text,
                        normalized_service,
                    )
                    if not competitor_observed:
                        finding_id = _finding_id(
                            candidate.candidate_id,
                            normalized_service,
                            str(competitor_page.url),
                        )
                        gaps[finding_id] = CompetitorGap(
                            finding_id=finding_id,
                            candidate_id=candidate.candidate_id,
                            topic=service,
                            status="NOT_ASSESSED",
                            guava_page_urls=request.guava_service_page_urls,
                            competitor_evidence_refs=[competitor_page.evidence_id],
                            guava_evidence_refs=[
                                *(f"M2:{page.final_url}" for page in selected_pages),
                                *m5_refs,
                            ],
                            rationale=(
                                "The exact topic phrase was not observed in supplied "
                                "competitor text. Related semantic coverage is not assessed."
                            ),
                        )
                        continue
                    observed_in_guava = any(
                        _contains_phrase(text, normalized_service)
                        for text in normalized_guava_texts.values()
                    )
                    if observed_in_guava:
                        continue
                    status = (
                        "OBSERVED_GAP"
                        if request.guava_crawl_evidence.crawl_coverage_complete
                        and {str(page.final_url) for page in selected_pages}
                        == {
                            str(page.final_url)
                            for page in request.guava_crawl_evidence.pages
                        }
                        and competitor_page.extraction_complete
                        and all(page.main_content_available for page in selected_pages)
                        else "CANDIDATE_GAP"
                    )
                    finding_id = _finding_id(
                        candidate.candidate_id,
                        normalized_service,
                        str(competitor_page.url),
                    )
                    gaps[finding_id] = CompetitorGap(
                        finding_id=finding_id,
                        candidate_id=candidate.candidate_id,
                        topic=service,
                        status=status,
                        guava_page_urls=request.guava_service_page_urls,
                        competitor_evidence_refs=[competitor_page.evidence_id],
                        guava_evidence_refs=[
                            *(f"M2:{page.final_url}" for page in selected_pages),
                            *m5_refs,
                        ],
                        rationale=(
                            f"The topic was observed on supplied competitor "
                            f"evidence but not on the explicitly selected Guava Trees page "
                            f"set. Status is {status}; this does not establish site-wide "
                            "absence or a need for a new page."
                        ),
                    )
                    opportunity = self._opportunity(
                        candidate,
                        competitor_page.evidence_id,
                        service,
                        status,
                        request,
                        selected_pages,
                        m5_refs,
                    )
                    opportunities.setdefault(opportunity.opportunity_id, opportunity)
        return CompetitorAuditResponse(
            audited_at=request.audited_at,
            qualifications=list(qualifications.values()),
            comparisons=sorted(
                comparisons,
                key=lambda item: (
                    item.candidate_id,
                    str(item.competitor_page_url),
                    item.dimension,
                ),
            ),
            gaps=sorted(gaps.values(), key=lambda item: item.finding_id),
            opportunities=sorted(
                opportunities.values(),
                key=lambda item: item.opportunity_id,
            ),
            limitations=[
                "Competitor records are user-supplied and are not independently verified.",
                "Semantic entity matches use explicit caller annotations mapped to validated M5 taxonomy; competitor mapping annotations remain candidates.",
                "M5 co-observation relationships are evidence of co-occurrence only, not causal, hierarchical, or synonymous relationships.",
                "Content quality, trust, experience, expertise, and factual support are not compared unless explicitly evidenced; no score is produced.",
                "Snippet-format comparisons are editorial observations only and do not establish Google featured-snippet ownership or eligibility.",
                "Only the selected Guava Trees URLs were compared; absence does not imply site-wide absence.",
                "No competitor sites, search engines, or external services were contacted.",
                "All recommendations and gap findings require human review.",
            ],
        )

    def _compare_page(
        self,
        candidate: CompetitorCandidate,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
        normalized_competitor_text: str,
        normalized_guava_text: str,
        normalized_target_services: list[tuple[str, str]],
    ) -> list[ComparisonObservation]:
        guava_refs = [f"M2:{page.final_url}" for page in selected_pages]
        selected_page_urls = {str(page.final_url) for page in selected_pages}
        onpage = request.onpage_evidence
        if onpage is not None:
            guava_refs.extend(
                finding.finding_id
                for finding in onpage.findings
                if finding.affected_url in selected_page_urls
            )
        link_audit = request.link_evidence
        if link_audit is not None:
            guava_refs.extend(
                observation.observation_id
                for observation in link_audit.observations
                if observation.source_url in selected_page_urls
            )
        m6 = request.advanced_content_evidence
        if m6 is not None:
            guava_refs.extend(
                finding.finding_id
                for finding in m6.findings
                if finding.affected_url in selected_page_urls
            )
        keyword = request.keyword_evidence
        if keyword is not None:
            guava_refs.extend(
                entity.entity_id
                for entity in keyword.semantic_entities
                if set(entity.page_urls) & selected_page_urls
            )
        guava_headings = [
            heading
            for page in selected_pages
            for heading in (page.heading_elements or [])
        ]
        competitor_headings = competitor_page.headings
        guava_page_stats = {
            statistic.url: statistic
            for statistic in (onpage.page_statistics if onpage is not None else [])
        }
        guava_word_counts = [
            guava_page_stats[str(page.final_url)].word_count
            if str(page.final_url) in guava_page_stats
            else page.word_count
            for page in selected_pages
        ]
        competitor_quality = measure_text_quality(competitor_page.main_text)
        competitor_word_count = len(WORD_PATTERN.findall(competitor_page.main_text))
        guava_anchor_count = (
            sum(
                1
                for observation in link_audit.observations
                if observation.source_url in selected_page_urls
            )
            if link_audit is not None
            else 0
        )
        guava_intents = _guava_intents(selected_pages, m6)
        m6_profiles: dict[str, PageContentProfile] = (
            {
                profile.url: profile
                for profile in m6.profiles
                if profile.url in selected_page_urls
            }
            if m6 is not None
            else {}
        )
        guava_trust: dict[str, TrustAssessment] = (
            {
                item.url: item
                for item in m6.trust_assessments
                if item.url in selected_page_urls
            }
            if m6 is not None
            else {}
        )
        purpose_profiles = [
            profile
            for profile in m6_profiles.values()
            if profile.evidence_status == "available"
        ]
        competitor_trust_by_category = {
            item.category: item for item in competitor_page.trust_evidence
        }
        guava_trust_categories = {
            category
            for item in guava_trust.values()
            for category in item.observed_categories
        }
        competitor_technical_topics = {
            _normalize(term) for term in competitor_page.technical_topics
        }
        matched_m5_entities = (
            [
                entity
                for entity in keyword.semantic_entities
                if _normalize(entity.label) in competitor_technical_topics
                and bool(set(entity.page_urls) & selected_page_urls)
            ]
            if keyword is not None
            else []
        )
        rows = [
            *[
                self._observation(
                    candidate.candidate_id,
                    competitor_page,
                    "service_coverage",
                    (
                        "candidate"
                        if not competitor_page.extraction_complete
                        or not all(
                            page.main_content_available for page in selected_pages
                        )
                        else "observed"
                        if _contains_phrase(
                            normalized_competitor_text, normalized_service
                        )
                        and _contains_phrase(normalized_guava_text, normalized_service)
                        else "candidate"
                        if _contains_phrase(
                            normalized_competitor_text, normalized_service
                        )
                        else "not_assessed"
                    ),
                    (
                        f"Target service “{service}” appears in a competitor record with incomplete extraction; this is not a confirmed comparison."
                        if not competitor_page.extraction_complete
                        or not all(
                            page.main_content_available for page in selected_pages
                        )
                        else f"Target service “{service}” is evaluated only as an explicit phrase in the supplied page text."
                    ),
                    guava_refs,
                )
                for service, normalized_service in normalized_target_services
            ],
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "heading_organization",
                "observed"
                if competitor_headings and guava_headings
                else "not_assessed",
                (
                    f"Supplied records contain {len(competitor_headings)} competitor headings "
                    f"and {len(guava_headings)} Guava Trees heading elements; this is a "
                    "structural observation, not a quality ranking."
                    if competitor_headings and guava_headings
                    else "Comparable heading evidence is missing for at least one side."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "search_intent",
                "observed"
                if competitor_page.intent != "unknown" and guava_intents
                else "not_assessed",
                (
                    f"Competitor supplied intent is {competitor_page.intent}; "
                    f"Guava Trees intent evidence is {', '.join(guava_intents)}."
                    if competitor_page.intent != "unknown" and guava_intents
                    else "Intent cannot be compared from the supplied records."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "page_purpose",
                "candidate"
                if competitor_page.purpose and purpose_profiles
                else "not_assessed",
                (
                    f"Competitor purpose is caller-supplied as “{competitor_page.purpose}”; "
                    "Guava Trees M6 page-type inference is "
                    + ", ".join(
                        sorted(
                            {profile.inferred_page_type for profile in purpose_profiles}
                        )
                    )
                    + ". Inferred page type is not a verified statement of intended purpose."
                    if competitor_page.purpose and purpose_profiles
                    else (
                        "Competitor purpose was supplied, but comparable Guava Trees "
                        "page-purpose evidence is unavailable."
                    )
                    if competitor_page.purpose
                    else "Competitor page purpose was not supplied."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "technical_topics",
                "observed"
                if competitor_page.technical_topics and matched_m5_entities
                else "candidate"
                if competitor_page.technical_topics
                else "not_assessed",
                (
                    "A competitor technical-topic annotation matches an M5 taxonomy entity observed on a selected Guava Trees page."
                    if competitor_page.technical_topics and matched_m5_entities
                    else "Competitor technical-topic annotations were supplied, but comparable M5 taxonomy evidence is missing."
                    if competitor_page.technical_topics
                    else "No competitor technical-topic annotations were supplied."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "supporting_examples",
                "candidate" if competitor_page.examples else "not_assessed",
                (
                    f"{len(competitor_page.examples)} supporting example(s) were described in supplied competitor evidence; Guava Trees examples were not independently compared."
                    if competitor_page.examples
                    else "Supporting-example evidence was not supplied."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "calls_to_action",
                "candidate" if competitor_page.calls_to_action else "not_assessed",
                (
                    f"{len(competitor_page.calls_to_action)} competitor call(s) to action were supplied; no primary-CTA equivalence is inferred."
                    if competitor_page.calls_to_action
                    else "Competitor call-to-action evidence was not supplied."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "content_freshness",
                "not_assessed",
                (
                    "A competitor publication date is present, but comparable Guava Trees publication-date evidence is unavailable."
                    if competitor_page.published_at
                    else "Publication-date evidence is unavailable or not comparable."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "content_extent",
                "observed"
                if competitor_page.extraction_complete
                and all(page.main_content_available for page in selected_pages)
                else "candidate",
                (
                    f"Supplied text contains {competitor_word_count} competitor words versus "
                    f"{', '.join(str(value) for value in guava_word_counts)} Guava Trees word-count record(s). "
                    "Counts are descriptive only and do not indicate content quality."
                    if competitor_page.extraction_complete
                    and all(page.main_content_available for page in selected_pages)
                    else "Text completeness is insufficient for a comparable descriptive word count."
                ),
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "content_quality",
                "not_assessed",
                "No quality ranking is inferred from word count or limited text extraction.",
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "trust_evidence",
                "not_assessed",
                "No comparative trust, E-E-A-T, credential, or factual-support judgment is inferred from page text alone.",
                guava_refs,
            ),
            *self._m6_quality_observations(
                candidate.candidate_id,
                competitor_page,
                selected_pages,
                m6_profiles,
                competitor_quality,
                request,
                guava_refs,
            ),
            *self._trust_observations(
                candidate.candidate_id,
                competitor_page,
                guava_trust_categories,
                competitor_trust_by_category,
                guava_trust,
                guava_refs,
            ),
            *self._intent_observations(
                candidate.candidate_id,
                competitor_page,
                selected_pages,
                request,
                guava_refs,
            ),
            self._observation(
                candidate.candidate_id,
                competitor_page,
                "navigation_context",
                "observed"
                if link_audit is not None and competitor_page.calls_to_action
                else "not_assessed",
                (
                    f"Supplied competitor evidence lists {len(competitor_page.calls_to_action)} call(s) to action; "
                    f"M4B records {guava_anchor_count} Guava Trees link observation(s). These are not assumed to be equivalent CTAs."
                    if link_audit is not None and competitor_page.calls_to_action
                    else "Comparable competitor CTA and Guava Trees link evidence was not both supplied."
                ),
                guava_refs,
            ),
        ]
        return rows

    def _m6_quality_observations(
        self,
        candidate_id: str,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        m6_profiles: dict[str, PageContentProfile],
        competitor_quality: TextQualitySignals,
        request: CompetitorAuditRequest,
        guava_refs: list[str],
    ) -> list[ComparisonObservation]:
        competitor_evidence_ref = competitor_page.evidence_id
        rows: list[ComparisonObservation] = []
        profile_list = [
            m6_profiles[str(page.final_url)]
            for page in selected_pages
            if str(page.final_url) in m6_profiles
        ]
        available = bool(
            competitor_page.extraction_complete
            and profile_list
            and all(profile.evidence_status == "available" for profile in profile_list)
        )
        rows.append(
            self._observation(
                candidate_id,
                competitor_page,
                "readability_cues",
                "candidate" if available else "not_assessed",
                (
                    "M6-derived cues (not quality scores): competitor supplied text has "
                    f"{competitor_quality.word_count} words, "
                    f"{competitor_quality.long_sentence_count} long sentences, and "
                    f"estimated reading-ease {competitor_quality.estimated_reading_ease}; "
                    "Guava Trees M6 profiles have long-sentence counts "
                    + ", ".join(
                        str(profile.long_sentence_count) for profile in profile_list
                    )
                    + ". Methods are descriptive and approximate."
                    if available
                    else "Comparable complete competitor text and available M6 page metrics are required."
                ),
                guava_refs,
                competitor_refs=[competitor_evidence_ref],
            )
        )

        cue_groups: tuple[
            tuple[ComparisonDimension, tuple[str, ...], str, str], ...
        ] = (
            (
                "repetition",
                ("repeated sentence groups",)
                if competitor_quality.repeated_sentence_groups
                else (),
                "M6_REPEATED_PASSAGE",
                "repetition",
            ),
            (
                "generic_language",
                competitor_quality.generic_language_cues,
                "M6_GENERIC_LANGUAGE_REVIEW",
                "generic-language/jargon",
            ),
            (
                "unsupported_claims",
                competitor_quality.claim_review_cues,
                "M6_CLAIM_REVIEW",
                "claim-review",
            ),
        )
        for dimension, cues, rule_id, label in cue_groups:
            competitor_ids = list(cues)
            guava_findings = [
                finding
                for finding in self._m6_findings_for(selected_pages, request)
                if finding.rule_id == rule_id
            ]
            guava_ids = [
                evidence.reference
                for finding in guava_findings
                for evidence in finding.evidence
            ]
            has_comparable = competitor_page.extraction_complete and bool(profile_list)
            status = (
                "requires_independent_review"
                if competitor_ids or guava_findings
                else "supported_in_supplied_evidence"
                if has_comparable
                else "not_assessed"
            )
            summary = (
                f"Competitor text contains M6 {label} cues: {', '.join(competitor_ids)}. "
                f"Guava Trees M6 matching finding references: {', '.join(guava_ids) or 'none recorded'}. "
                "Cues require human verification and do not establish falsity or authorship."
                if competitor_ids or guava_findings
                else "No matching M6 review cues were found in comparable supplied evidence."
                if has_comparable
                else "Comparable complete competitor text and M6 profiles are unavailable."
            )
            rows.append(
                self._observation(
                    candidate_id,
                    competitor_page,
                    dimension,
                    status,
                    summary,
                    [
                        *(
                            reference
                            for reference in guava_refs
                            if reference.startswith("M2:")
                        ),
                        *guava_ids,
                        *guava_refs,
                    ],
                    competitor_refs=[
                        competitor_evidence_ref,
                        *(
                            evidence.evidence_id
                            for evidence in competitor_page.trust_evidence
                            if dimension == "unsupported_claims"
                        ),
                    ],
                )
            )
        m6_topics = {
            topic
            for profile in profile_list
            for topic in profile.covered_required_topics
        }
        m6_missing_topics = {
            topic
            for profile in profile_list
            for topic in profile.missing_required_topics
        }
        competitor_topics = {
            _normalize(topic) for topic in competitor_page.technical_topics
        }
        topic_match = bool(
            competitor_topics
            & {_normalize(topic) for topic in m6_topics | m6_missing_topics}
        )
        rows.append(
            self._observation(
                candidate_id,
                competitor_page,
                "topic_completeness",
                "candidate" if available and topic_match else "not_assessed",
                (
                    "M6 supplied-scope topic coverage is compared only to caller-annotated competitor technical topics; this is not site-wide completeness."
                    if available and topic_match
                    else "Comparable M6 topic scope and competitor topic annotations are unavailable."
                ),
                guava_refs,
            )
        )
        return rows

    def _semantic_intelligence(
        self,
        candidate: CompetitorCandidate,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
    ) -> tuple[
        list[ComparisonObservation],
        list[CompetitorGap],
        list[CompetitorOpportunity],
    ]:
        keyword = request.keyword_evidence
        if keyword is None or not competitor_page.semantic_entities:
            return [], [], []

        selected_urls = {str(page.final_url) for page in selected_pages}
        entities = {item.entity_id: item for item in keyword.semantic_entities}
        annotations = {
            item.entity_id: item for item in competitor_page.semantic_entities
        }
        mappings_by_term: dict[str, list[KeywordPageMapping]] = {}
        for mapping in keyword.page_mappings:
            if (
                mapping.mapping_status == "candidate"
                and mapping.page_url in selected_urls
            ):
                mappings_by_term.setdefault(_normalize(mapping.keyword), []).append(
                    mapping
                )
        clusters_by_term: dict[str, dict[str, KeywordCluster]] = {}
        for cluster in keyword.keyword_clusters:
            for term in {cluster.main_topic, *cluster.keywords}:
                normalized_term = _normalize(term)
                clusters_by_term.setdefault(normalized_term, {})[cluster.cluster_id] = (
                    cluster
                )
        observations: list[ComparisonObservation] = []
        gaps: list[CompetitorGap] = []
        opportunities: list[CompetitorOpportunity] = []
        for entity_id, annotation in sorted(annotations.items()):
            entity = entities[entity_id]
            page_urls = set(entity.page_urls)
            normalized_entity_terms = {
                _normalize(entity.label),
                *(_normalize(item) for item in entity.aliases_observed),
            }
            matching_mappings = [
                mapping
                for term in sorted(normalized_entity_terms)
                for mapping in mappings_by_term.get(term, [])
            ]
            mapped_page_urls = {mapping.page_url for mapping in matching_mappings}
            selected_coverage = (page_urls & selected_urls) | mapped_page_urls
            related_clusters_by_id: dict[str, KeywordCluster] = {}
            for term in normalized_entity_terms:
                related_clusters_by_id.update(clusters_by_term.get(term, {}))
            related_clusters = [
                related_clusters_by_id[cluster_id]
                for cluster_id in sorted(related_clusters_by_id)
            ]
            observed_selected = bool(selected_coverage)
            observations.append(
                self._observation(
                    candidate.candidate_id,
                    competitor_page,
                    "semantic_topic_alignment",
                    "observed"
                    if observed_selected and competitor_page.extraction_complete
                    else "candidate"
                    if competitor_page.extraction_complete
                    else "not_assessed",
                    (
                        f"M5 entity “{entity.label}” ({entity.category}) is mapped by "
                        f"the supplied competitor annotation and evidenced on "
                        f"{len(selected_coverage)} selected Guava page(s); "
                        f"{len(related_clusters)} related M5 topic cluster(s) are referenced."
                        if observed_selected
                        else f"M5 entity “{entity.label}” ({entity.category}) is mapped by "
                        "the supplied competitor annotation but is not evidenced on "
                        "the selected Guava page set."
                    )
                    if competitor_page.extraction_complete
                    else "Competitor extraction is incomplete; its supplied M5 entity mapping is not assessed as page coverage.",
                    list(
                        dict.fromkeys(
                            [
                                f"M5:{keyword.audit_id}",
                                *sorted(selected_coverage),
                                *(cluster.cluster_id for cluster in related_clusters),
                                *(
                                    f"M5_MAPPING:{mapping.keyword_id}:{mapping.page_url}"
                                    for mapping in matching_mappings
                                ),
                            ]
                        )
                    )[:20],
                    competitor_refs=[
                        competitor_page.evidence_id,
                        annotation.source_reference,
                    ],
                )
            )

            related_gaps = [
                gap
                for gap in keyword.topic_gaps
                if _normalize(gap.topic) in normalized_entity_terms
                and gap.status
                in {
                    "observed_insufficient_topic_coverage",
                    "potential_missing_supporting_page",
                    "candidate_related_subtopic",
                    "requires_further_research",
                }
            ]
            if selected_coverage and not any(
                gap.status == "observed_insufficient_topic_coverage"
                for gap in related_gaps
            ):
                continue
            applicable_gaps = related_gaps or ([None] if not selected_coverage else [])
            for m5_gap in applicable_gaps:
                gap_status = (
                    "NOT_ASSESSED"
                    if not competitor_page.extraction_complete
                    or not all(page.main_content_available for page in selected_pages)
                    else "OBSERVED_GAP"
                    if m5_gap is not None
                    and m5_gap.status == "observed_insufficient_topic_coverage"
                    and set(m5_gap.page_urls).issubset(selected_urls)
                    and request.guava_crawl_evidence.crawl_coverage_complete
                    and selected_urls
                    == {
                        str(page.final_url)
                        for page in request.guava_crawl_evidence.pages
                    }
                    else "CANDIDATE_GAP"
                )
                finding_id = _finding_id(
                    candidate.candidate_id,
                    entity_id,
                    str(competitor_page.url),
                )
                evidence_refs = [
                    f"M5:{keyword.audit_id}",
                    *(
                        f"M5_TOPIC:{m5_gap.topic}:{m5_gap.status}"
                        for _ in [0]
                        if m5_gap is not None
                    ),
                    *(m5_gap.page_urls if m5_gap is not None else ()),
                    *(
                        (
                            f"M5_REL:{relationship.source_entity_id}:"
                            f"{relationship.target_entity_id}"
                        )
                        for relationship in keyword.entity_relationships
                        if relationship.source_entity_id == entity_id
                        or relationship.target_entity_id == entity_id
                    ),
                ]
                gaps.append(
                    CompetitorGap(
                        finding_id=finding_id,
                        candidate_id=candidate.candidate_id,
                        topic=entity.label,
                        status=gap_status,
                        guava_page_urls=request.guava_service_page_urls,
                        competitor_evidence_refs=list(
                            dict.fromkeys(
                                [
                                    competitor_page.evidence_id,
                                    annotation.source_reference,
                                ]
                            )
                        ),
                        guava_evidence_refs=evidence_refs[:20],
                        rationale=(
                            f"M5 explicitly records topic coverage status "
                            f"{m5_gap.status!r} for “{entity.label}”; the supplied "
                            f"competitor page maps the same validated taxonomy entity. "
                            if m5_gap is not None
                            else f"The M5 taxonomy entity “{entity.label}” is evidenced on "
                            "other supplied Guava pages, but not the selected page scope; "
                            "the competitor page supplies a candidate mapping to that entity. "
                        )
                        + (
                            f"This is limited to the selected Guava page scope ({gap_status}) "
                            "and is not a recommendation to publish."
                        ),
                        relationship_status=(
                            "validated_m5_relationship"
                            if any(
                                relationship.source_entity_id == entity_id
                                or relationship.target_entity_id == entity_id
                                for relationship in keyword.entity_relationships
                            )
                            else "not_applicable"
                        ),
                    )
                )
                matching_plan = next(
                    (
                        plan
                        for plan in keyword.topic_cluster_plans
                        if _normalize(plan.main_topic) in normalized_entity_terms
                        or any(
                            _normalize(topic) in normalized_entity_terms
                            for topic in plan.supporting_topics
                        )
                    ),
                    None,
                )
                classification = (
                    "propose_candidate_supporting_page"
                    if matching_plan is not None
                    and matching_plan.potential_pillar_page is None
                    and gap_status != "NOT_ASSESSED"
                    else "improve_existing_page"
                )
                opportunity_suffix = hashlib.sha256(
                    f"{candidate.candidate_id}|semantic|{entity_id}|{competitor_page.evidence_id}".encode()
                ).hexdigest()[:16]
                opportunities.append(
                    CompetitorOpportunity(
                        opportunity_id=f"M7-{opportunity_suffix}",
                        candidate_id=candidate.candidate_id,
                        affected_url=(
                            request.guava_service_page_urls[0]
                            if classification == "propose_candidate_supporting_page"
                            else min(
                                request.guava_service_page_urls,
                                key=str,
                            )
                        ),
                        opportunity=(
                            f"Human-review whether “{entity.label}” belongs in the existing service-page scope."
                            if classification == "improve_existing_page"
                            else f"Research whether “{entity.label}” merits a supporting-page candidate; do not publish without approval."
                        ),
                        classification=classification,
                        evidence_sufficiency=(
                            "high" if gap_status == "OBSERVED_GAP" else "low"
                        ),
                        priority="not_prioritized",
                        priority_rationale="No independently verified business value or implementation effort is supplied.",
                        confidence="medium" if gap_status == "OBSERVED_GAP" else "low",
                        competitor_evidence_refs=list(
                            dict.fromkeys(
                                [
                                    competitor_page.evidence_id,
                                    annotation.source_reference,
                                ]
                            )
                        ),
                        guava_evidence_refs=evidence_refs[:20],
                        acceptance_test=(
                            "A human editor verifies page scope, taxonomy mapping, supporting evidence, and user value; no competitor copy or unsupported claim is reused."
                        ),
                        observed_comparison=(
                            f"Competitor page annotation maps to M5 entity {entity.entity_id} "
                            f"(“{entity.label}”); "
                            f"{f'M5 topic-gap status is {m5_gap.status}.' if m5_gap is not None else 'M5 shows the entity on other crawl pages, outside the selected page scope.'}"
                        ),
                        limitations=[
                            "Competitor entity mapping is caller-supplied and unverified.",
                            "The finding describes only supplied page scope, not rankings, demand, or site-wide absence.",
                        ],
                    )
                )
                observations.append(
                    self._observation(
                        candidate.candidate_id,
                        competitor_page,
                        "differentiation",
                        "candidate",
                        opportunities[-1].observed_comparison
                        + " Human-reviewed research only; do not copy competitor content or claim superiority.",
                        evidence_refs[:20],
                        competitor_refs=[
                            competitor_page.evidence_id,
                            annotation.source_reference,
                        ],
                    )
                )

        relationship_pairs = {
            frozenset((item.source_entity_id, item.target_entity_id)): item
            for item in keyword.entity_relationships
        }
        for pair, relationship in sorted(
            relationship_pairs.items(),
            key=lambda item: tuple(sorted(item[0])),
        )[:MAX_COMPETITOR_RELATION_OBSERVATIONS_PER_PAGE]:
            if len(pair) != 2 or not pair.issubset(annotations):
                continue
            left_id, right_id = sorted(pair)
            left, right = entities[left_id], entities[right_id]
            observations.append(
                self._observation(
                    candidate.candidate_id,
                    competitor_page,
                    "entity_relationship",
                    "candidate",
                    f"M5 records {relationship.relationship} co-observation for “{left.label}” and “{right.label}”; both are annotated on this supplied competitor page. Co-observation does not establish synonymy, hierarchy, or causation.",
                    [
                        f"M5:{keyword.audit_id}",
                        *relationship.evidence_page_urls,
                    ],
                    competitor_refs=[
                        competitor_page.evidence_id,
                        annotations[left_id].source_reference,
                        annotations[right_id].source_reference,
                    ],
                )
            )
        return observations, gaps, opportunities

    def _snippet_intelligence(
        self,
        candidate: CompetitorCandidate,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
    ) -> list[ComparisonObservation]:
        if not competitor_page.snippet_evidence:
            return []
        keyword_queries = (
            {
                _normalize(item.keyword): item.keyword_id
                for item in request.keyword_evidence.keywords
            }
            if request.keyword_evidence is not None
            else {}
        )
        target_queries = {
            _normalize(
                item.query
            ): f"QUERY:{item.source_name}:{item.observed_at.isoformat()}"
            for item in request.target_query_intents
        }
        snippet_assessments = (
            {
                (_normalize(item.target_query), item.url): item
                for item in request.advanced_content_evidence.snippet_assessments
            }
            if request.advanced_content_evidence is not None
            else {}
        )
        rows: list[ComparisonObservation] = []
        page_urls = {str(page.final_url) for page in selected_pages}
        for evidence in competitor_page.snippet_evidence:
            normalized_query = _normalize(evidence.target_query)
            m6_matches = [
                assessment
                for (query, url), assessment in snippet_assessments.items()
                if query == normalized_query and url in page_urls
            ]
            if (
                normalized_query not in keyword_queries
                and normalized_query not in target_queries
            ):
                status = "not_assessed"
                summary = (
                    f"Competitor evidence annotates {evidence.format}, but no M5 or "
                    "explicit target-query evidence validates this query in the audit."
                )
            elif not m6_matches or not any(
                assessment.status in {"observed", "candidate_gap"}
                for assessment in m6_matches
            ):
                status = "not_assessed"
                summary = (
                    f"Competitor evidence annotates {evidence.format} for a supplied query, "
                    "but comparable usable M6 query/format evidence is unavailable. No SERP feature is inferred."
                )
            else:
                guava_formats = {
                    format_name
                    for assessment in m6_matches
                    for format_name in assessment.observed_formats
                }
                if not competitor_page.extraction_complete:
                    status = "not_assessed"
                    summary = "Competitor extraction is incomplete; no comparative content-format assessment is made."
                elif evidence.format in guava_formats:
                    status = "observed"
                    summary = (
                        f"Both supplied records annotate the {evidence.format} format for "
                        f"query “{evidence.target_query}”. This is a content-format observation, "
                        "not a Google featured-snippet ownership or eligibility claim."
                    )
                else:
                    status = "candidate"
                    summary = (
                        f"The supplied competitor page annotates {evidence.format} for "
                        f"query “{evidence.target_query}”; matching M6 observations list "
                        f"{', '.join(sorted(guava_formats)) or 'no answer format'}. "
                        "Editorial review only; no SERP feature or placement is inferred."
                    )
            rows.append(
                self._observation(
                    candidate.candidate_id,
                    competitor_page,
                    "featured_snippet_opportunity",
                    status,
                    summary,
                    [
                        *(f"M2:{url}" for url in sorted(page_urls)),
                        *(
                            [f"M6:{request.advanced_content_evidence.audit_id}"]
                            if request.advanced_content_evidence is not None
                            else []
                        ),
                        *(
                            [
                                f"M5:{request.keyword_evidence.audit_id}",
                                *(
                                    [f"KEYWORD:{keyword_queries[normalized_query]}"]
                                    if normalized_query in keyword_queries
                                    else []
                                ),
                            ]
                            if request.keyword_evidence is not None
                            else []
                        ),
                        *(
                            [target_queries[normalized_query]]
                            if normalized_query in target_queries
                            else []
                        ),
                    ],
                    competitor_refs=[
                        competitor_page.evidence_id,
                        evidence.source_reference,
                    ],
                )
            )
        return rows

    def _trust_research_opportunity(
        self,
        candidate: CompetitorCandidate,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
    ) -> CompetitorOpportunity | None:
        m6 = request.advanced_content_evidence
        relevant_categories = {
            "firsthand_experience": "firsthand_experience",
            "case_study": "firsthand_experience",
            "expertise": "expertise",
            "credential": "credential",
        }
        competitor_evidence = [
            evidence
            for evidence in competitor_page.trust_evidence
            if evidence.category in relevant_categories
        ]
        if m6 is None or not competitor_evidence:
            return None

        selected_urls = {str(page.final_url) for page in selected_pages}
        guava_assessments = [
            assessment
            for assessment in m6.trust_assessments
            if assessment.url in selected_urls
        ]
        if not guava_assessments:
            return None
        guava_observed = {
            category
            for assessment in guava_assessments
            for category in assessment.observed_categories
        }
        candidate_evidence_by_category: dict[str, CompetitorTrustEvidence] = {}
        for evidence in competitor_evidence:
            category = relevant_categories[evidence.category]
            if category not in guava_observed:
                candidate_evidence_by_category.setdefault(category, evidence)
        candidate_evidence = [
            candidate_evidence_by_category[category]
            for category in sorted(candidate_evidence_by_category)
        ]
        if not candidate_evidence:
            return None

        missing_categories = sorted(
            {relevant_categories[evidence.category] for evidence in candidate_evidence}
        )
        suffix = hashlib.sha256(
            (
                f"{candidate.candidate_id}|first-party-research|"
                f"{competitor_page.evidence_id}|{','.join(missing_categories)}"
            ).encode()
        ).hexdigest()[:16]
        return CompetitorOpportunity(
            opportunity_id=f"M7-{suffix}",
            candidate_id=candidate.candidate_id,
            affected_url=min(request.guava_service_page_urls, key=str),
            opportunity=(
                "Human-review whether internal subject-matter research or "
                "approved first-party project evidence could substantiate "
                "distinctive service messaging."
            ),
            classification="collect_first_party_evidence",
            evidence_sufficiency="low",
            priority="not_prioritized",
            priority_rationale="The supplied competitor assertions are unverified and do not establish business value.",
            confidence="low",
            competitor_evidence_refs=[
                competitor_page.evidence_id,
                *(item.evidence_id for item in candidate_evidence),
            ][:10],
            guava_evidence_refs=[
                f"M6:{m6.audit_id}",
                *(
                    reference
                    for assessment in guava_assessments
                    for reference in assessment.evidence_ids
                ),
            ][:20],
            acceptance_test=(
                "A subject-matter expert verifies attribution, current facts, "
                "supporting documentation, and approval before any public claim."
            ),
            observed_comparison=(
                "Caller-supplied competitor trust annotations concern "
                f"{', '.join(missing_categories)}; the comparable M6 Guava "
                "assessment does not record those categories."
            ),
            limitations=[
                "Competitor trust assertions are not independently verified.",
                "Missing M6 observations do not establish that evidence is absent from the wider site.",
            ],
        )

    def _use_case_research_opportunity(
        self,
        candidate: CompetitorCandidate,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
    ) -> CompetitorOpportunity | None:
        if (
            not competitor_page.extraction_complete
            or not competitor_page.examples
            or not all(page.main_content_available for page in selected_pages)
        ):
            return None

        suffix = hashlib.sha256(
            f"{candidate.candidate_id}|use-case-research|{competitor_page.evidence_id}".encode()
        ).hexdigest()[:16]
        return CompetitorOpportunity(
            opportunity_id=f"M7-{suffix}",
            candidate_id=candidate.candidate_id,
            affected_url=min(request.guava_service_page_urls, key=str),
            opportunity=(
                "Research whether a first-party service use-case inventory "
                "would help explain scope and applicability."
            ),
            classification="improve_content_clarity",
            evidence_sufficiency="insufficient",
            priority="not_prioritized",
            priority_rationale="Comparable use-case coverage is not established by the supplied evidence.",
            confidence="insufficient",
            competitor_evidence_refs=[competitor_page.evidence_id],
            guava_evidence_refs=[f"M2:{page.final_url}" for page in selected_pages],
            acceptance_test=(
                "An editor compares equivalent service scopes, confirms any use "
                "case with Guava Trees first-party evidence, and does not reuse "
                "competitor wording."
            ),
            observed_comparison=(
                f"The supplied competitor record includes {len(competitor_page.examples)} "
                "example(s); no validated comparable Guava use-case inventory is "
                "available, so relative coverage is not assessed."
            ),
            limitations=[
                "Competitor examples are caller-supplied and unverified.",
                "No comparable Guava use-case inventory means absence and superiority are not inferred.",
            ],
        )

    @staticmethod
    def _m6_findings_for(
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
    ) -> list[AdvancedContentFinding]:
        if request.advanced_content_evidence is None:
            return []
        page_urls = {str(page.final_url) for page in selected_pages}
        return [
            finding
            for finding in request.advanced_content_evidence.findings
            if finding.affected_url in page_urls
        ]

    def _trust_observations(
        self,
        candidate_id: str,
        competitor_page: CompetitorPageEvidence,
        guava_categories: set[str],
        competitor_by_category: dict[str, CompetitorTrustEvidence],
        guava_trust: dict[str, TrustAssessment],
        guava_refs: list[str],
    ) -> list[ComparisonObservation]:
        dimensions: dict[str, ComparisonDimension] = {
            "firsthand_experience": "firsthand_experience",
            "expertise": "expertise_attribution",
            "author_transparency": "expertise_attribution",
            "company_transparency": "company_transparency",
            "source_credibility": "source_references",
            "claim_support": "claim_support",
            "credential": "trust_signals",
            "case_study": "firsthand_experience",
        }
        rows = []
        for category, dimension in dimensions.items():
            guava_present = category in guava_categories
            competitor_item = competitor_by_category.get(category)
            if not guava_present and competitor_item is None:
                continue
            category_refs = [
                evidence_id
                for trust in guava_trust.values()
                if category in trust.observed_categories
                for evidence_id in trust.evidence_ids
            ]
            refs = [
                *(reference for reference in guava_refs if reference.startswith("M2:")),
                *category_refs,
                *guava_refs,
            ]
            if competitor_item is not None:
                summary = (
                    f"Competitor record {competitor_item.evidence_id} contains an "
                    f"{category} assertion. It is not independently verified; review "
                    f"source {competitor_item.source_reference} before relying on it. "
                    f"Guava Trees M6 record: {'present' if guava_present else 'not observed'}."
                )
                status = "requires_independent_review"
                competitor_refs = [
                    competitor_page.evidence_id,
                    competitor_item.evidence_id,
                ]
            else:
                summary = (
                    f"Guava Trees M6 trust assessment records {category}; comparable "
                    "competitor evidence was not supplied. This is qualitative and not a score."
                )
                status = "not_assessed"
                competitor_refs = [competitor_page.evidence_id]
            rows.append(
                self._observation(
                    candidate_id,
                    competitor_page,
                    dimension,
                    status,
                    summary,
                    refs,
                    competitor_refs=competitor_refs,
                )
            )
        return rows

    def _intent_observations(
        self,
        candidate_id: str,
        competitor_page: CompetitorPageEvidence,
        selected_pages: list[PageEvidence],
        request: CompetitorAuditRequest,
        guava_refs: list[str],
    ) -> list[ComparisonObservation]:
        rows = []
        page_urls = {str(page.final_url) for page in selected_pages}
        m6_profiles = (
            {
                profile.url: profile
                for profile in request.advanced_content_evidence.profiles
                if profile.url in page_urls and profile.intent_confidence >= 0.9
            }
            if request.advanced_content_evidence is not None
            else {}
        )
        m4_targets = (
            {
                item.url: item.target_intent
                for item in request.onpage_evidence.intent_assessments
                if item.url in page_urls and item.target_intent is not None
            }
            if request.onpage_evidence is not None
            else {}
        )
        guava_intents = set(m4_targets.values()) | {
            profile.inferred_intent for profile in m6_profiles.values()
        }
        if not request.target_query_intents:
            return [
                self._observation(
                    candidate_id,
                    competitor_page,
                    "intent_alignment",
                    "not_assessed",
                    "Target-query intent evidence was not supplied; no query/page-intent alignment is inferred.",
                    guava_refs,
                )
            ]
        for query in request.target_query_intents:
            if query.intent == "unknown" or competitor_page.intent == "unknown":
                status = "not_assessed"
                summary = f"Intent for target query “{query.query}” or competitor page is unknown."
            else:
                target_intent = _normalize_intent(query.intent)
                competitor_intent = _normalize_intent(competitor_page.intent)
                guava_aligned = any(
                    _normalize_intent(intent) == target_intent
                    for intent in guava_intents
                )
                competitor_aligned = competitor_intent == target_intent
                if not guava_intents:
                    status = "not_assessed"
                    summary = (
                        f"Target query intent is {query.intent}, but no explicit Guava Trees "
                        "target-intent evidence is available."
                    )
                elif not guava_aligned or not competitor_aligned:
                    status = "candidate"
                    summary = (
                        f"Supplied target query intent ({query.intent}) is not supported by "
                        f"{'both page records' if not guava_aligned and not competitor_aligned else 'Guava Trees' if not guava_aligned else 'competitor'} "
                        "intent evidence; investigate page-purpose evidence. This is not SERP or user-behavior evidence."
                    )
                else:
                    status = "observed"
                    summary = (
                        f"Supplied target query intent ({query.intent}) aligns with both "
                        "page-intent records."
                    )
            rows.append(
                self._observation(
                    candidate_id,
                    competitor_page,
                    "intent_alignment",
                    status,
                    summary,
                    [
                        *guava_refs,
                        f"QUERY:{query.source_name}:{query.observed_at.isoformat()}",
                    ],
                )
            )
        return rows

    @staticmethod
    def _observation(
        candidate_id: str,
        page: CompetitorPageEvidence,
        dimension: ComparisonDimension,
        status: ComparisonStatus | EvidenceReviewStatus,
        summary: str,
        guava_refs: list[str],
        *,
        competitor_refs: list[str] | None = None,
    ) -> ComparisonObservation:
        return ComparisonObservation(
            candidate_id=candidate_id,
            competitor_page_url=page.url,
            dimension=dimension,
            status=status,
            summary=summary,
            competitor_evidence_refs=list(
                dict.fromkeys(competitor_refs or [page.evidence_id])
            ),
            guava_evidence_refs=_bounded_references(guava_refs, limit=20),
        )

    @staticmethod
    def _comparison_topics(
        request: CompetitorAuditRequest,
    ) -> list[tuple[str, list[str]]]:
        topics: dict[str, tuple[str, list[str]]] = {
            _normalize(term): (term, []) for term in request.target_services
        }
        if request.keyword_evidence is not None:
            for gap in request.keyword_evidence.topic_gaps:
                if gap.business_relevance == "not_assessed":
                    continue
                normalized = _normalize(gap.topic)
                if normalized:
                    topics.setdefault(
                        normalized,
                        (gap.topic, [request.keyword_evidence.audit_id]),
                    )
            for entity in request.keyword_evidence.semantic_entities:
                normalized = _normalize(entity.label)
                if normalized:
                    topics.setdefault(normalized, (entity.label, [entity.entity_id]))
        return [topics[key] for key in sorted(topics)]

    @staticmethod
    def _opportunity(
        candidate: CompetitorCandidate,
        evidence_id: str,
        topic: str,
        gap_status: str,
        request: CompetitorAuditRequest,
        selected_pages: list[PageEvidence],
        m5_refs: list[str],
    ) -> CompetitorOpportunity:
        affected_page = min(selected_pages, key=lambda page: str(page.final_url))
        suffix = hashlib.sha256(
            f"{candidate.candidate_id}|{topic}|{evidence_id}".encode()
        ).hexdigest()[:16]
        strong_evidence = gap_status == "OBSERVED_GAP"
        return CompetitorOpportunity(
            opportunity_id=f"M7-{suffix}",
            candidate_id=candidate.candidate_id,
            affected_url=affected_page.final_url,
            opportunity=f"Review whether “{topic}” should be addressed on the existing service page.",
            classification="improve_existing_page",
            evidence_sufficiency="medium" if strong_evidence else "low",
            priority="not_prioritized",
            priority_rationale=(
                "Implementation effort and independently evidenced business value are not supplied; the opportunity is intentionally left unprioritized."
            ),
            confidence="medium" if strong_evidence else "low",
            competitor_evidence_refs=[evidence_id],
            guava_evidence_refs=[
                *(f"M2:{page.final_url}" for page in selected_pages),
                *m5_refs,
                *(
                    finding.finding_id
                    for finding in (
                        request.advanced_content_evidence.findings
                        if request.advanced_content_evidence is not None
                        else []
                    )
                    if finding.affected_url == str(affected_page.final_url)
                ),
            ],
            acceptance_test=(
                "A human reviewer verifies service relevance, evidence provenance, page intent, and whether the existing page should be updated; no unsupported claims are added."
            ),
            observed_comparison=(
                f"The supplied competitor page annotates “{topic}”; the corresponding "
                f"selected Guava page set has status {gap_status} for this exact phrase."
            ),
            limitations=[
                "Competitor evidence is caller-supplied and not independently verified.",
                "The comparison is limited to the supplied pages and does not establish demand, rankings, or superiority.",
            ],
        )

    def _qualify(
        self,
        candidate: CompetitorCandidate,
        request: CompetitorAuditRequest,
    ) -> CompetitorQualification:
        profile = candidate.profile
        service_match = _overlaps(profile.services, request.target_services)
        audience_match = _overlaps(profile.audiences, request.target_audiences)
        market_match = _overlaps(profile.markets, request.target_markets)
        dimensions = (service_match, audience_match, market_match)
        evidence_complete = bool(
            profile.evidence_ids
            and profile.services
            and profile.audiences
            and profile.markets
        )
        referenced_pages = [
            page for page in candidate.pages if page.evidence_id in profile.evidence_ids
        ]
        cited_content = _normalize(
            " ".join(
                " ".join((page.title, *page.headings, page.main_text))
                for page in referenced_pages
            )
        )
        profile_claims = [*profile.services, *profile.audiences, *profile.markets]
        claims_supported = all(
            _contains_phrase(cited_content, _normalize(claim))
            for claim in profile_claims
        )
        limitations: list[str] = [
            "Business-profile attributes are supplied by the requester and cited to submitted page records, not independently verified."
        ]
        refs = list(profile.evidence_ids)
        if not evidence_complete:
            classification = "insufficient_evidence"
            confidence = "insufficient"
            rationale = "One or more service, audience, market, or evidence-reference dimensions are missing."
            limitations.append(
                "Competitor qualification requires evidence for all three dimensions."
            )
        elif profile.conflicting_claims:
            classification = "insufficient_evidence"
            confidence = "insufficient"
            rationale = "Supplied competitor profile contains conflicting claims that cannot be reconciled deterministically."
            refs = sorted(
                {
                    evidence_id
                    for conflict in profile.conflicting_claims
                    for evidence_id in conflict.evidence_ids
                }
            )
            limitations.append(
                "A human reviewer must resolve the cited conflicting profile claims."
            )
        elif not claims_supported:
            classification = "insufficient_evidence"
            confidence = "insufficient"
            rationale = "One or more supplied service, audience, or market claims were not found in their cited page evidence."
            limitations.append(
                "Unsubstantiated profile attributes are not used to classify the candidate."
            )
        elif all(dimensions):
            classification = "direct_competitor"
            confidence = "medium"
            rationale = "Supplied evidence references indicate overlap in service, target audience, and market."
        elif profile.business_type in {"publisher", "reference"} and not service_match:
            classification = "informational_reference"
            confidence = "medium"
            rationale = "The supplied profile identifies an informational/reference business without a matching target service."
        elif any(dimensions):
            classification = "adjacent_competitor"
            confidence = "medium"
            rationale = "Some, but not all, supplied service, audience, and market dimensions overlap."
        else:
            classification = "unrelated"
            confidence = "low"
            rationale = "No supplied service, audience, or market dimensions overlap."
        return CompetitorQualification(
            candidate_id=candidate.candidate_id,
            name=candidate.name,
            classification=classification,
            confidence=confidence,
            rationale=rationale,
            evidence_refs=refs,
            limitations=limitations,
        )


def _guava_intents(
    pages: list[PageEvidence],
    advanced: AdvancedContentAuditResponse | None,
) -> list[str]:
    if advanced is None:
        return []
    page_urls = {str(page.final_url) for page in pages}
    return sorted(
        {
            profile.inferred_intent
            for profile in advanced.profiles
            if (
                profile.url in page_urls
                and profile.intent_confidence >= 0.9
                and profile.inferred_intent != "unknown"
            )
        }
    )


def _normalize_intent(value: str) -> str:
    if value in {"commercial", "commercial_investigation"}:
        return "commercial"
    return value


def _normalize(value: str) -> str:
    if len(value) <= 512:
        return _normalize_cached(value)
    return _normalize_uncached(value)


@lru_cache(maxsize=4096)
def _normalize_cached(value: str) -> str:
    return _normalize_uncached(value)


def _normalize_uncached(value: str) -> str:
    ascii_folded = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(WORD_PATTERN.findall(ascii_folded))


def _contains_phrase(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


def _overlaps(left: list[str], right: list[str]) -> bool:
    left_terms = {_normalize(term) for term in left}
    right_terms = {_normalize(term) for term in right}
    return bool(left_terms & right_terms)


def _finding_id(candidate_id: str, topic: str, url: str) -> str:
    digest = hashlib.sha256(f"{candidate_id}|{topic}|{url}".encode()).hexdigest()[:16]
    return f"M7-{digest}"


def _bounded_references(references: list[str], *, limit: int) -> list[str]:
    return list(dict.fromkeys(references))[:limit]
