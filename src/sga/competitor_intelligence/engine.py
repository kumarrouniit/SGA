import hashlib
import re
import unicodedata

from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
    CompetitorCandidate,
    CompetitorGap,
    CompetitorQualification,
)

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
        qualifications = {
            candidate.candidate_id: self._qualify(candidate, request)
            for candidate in request.candidates
        }
        gaps: dict[str, CompetitorGap] = {}
        for candidate in request.candidates:
            if qualifications[candidate.candidate_id].classification not in {
                "direct_competitor",
                "adjacent_competitor",
            }:
                continue
            for competitor_page in candidate.pages:
                if competitor_page.page_type != "service":
                    continue
                competitor_text = _normalize(
                    " ".join((competitor_page.title, *competitor_page.headings, competitor_page.main_text))
                )
                for service in request.target_services:
                    normalized_service = _normalize(service)
                    if not _contains_phrase(competitor_text, normalized_service):
                        continue
                    observed_in_guava = any(
                        _contains_phrase(
                            _normalize(
                                " ".join(
                                    (
                                        page.page_title or "",
                                        *page.headings,
                                        page.main_text,
                                    )
                                )
                            ),
                            normalized_service,
                        )
                        for page in selected_pages
                    )
                    if observed_in_guava:
                        continue
                    status = (
                        "OBSERVED_GAP"
                        if request.guava_crawl_evidence.crawl_coverage_complete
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
                        rationale=(
                            f"The target service term was observed on supplied competitor "
                            f"evidence but not on the explicitly selected Guava Trees page "
                            f"set. Status is {status}; this does not establish site-wide "
                            "absence or a need for a new page."
                        ),
                    )
        return CompetitorAuditResponse(
            audited_at=request.audited_at,
            qualifications=list(qualifications.values()),
            gaps=sorted(gaps.values(), key=lambda item: item.finding_id),
            limitations=[
                "Competitor records are user-supplied and are not independently verified.",
                "This deterministic checkpoint compares explicit service terms, not full semantic topic coverage.",
                "Only the selected Guava Trees URLs were compared; absence does not imply site-wide absence.",
                "No competitor sites, search engines, or external services were contacted.",
                "All recommendations and gap findings require human review.",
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
        limitations: list[str] = [
            "Business-profile attributes are supplied by the requester and cited to submitted page records, not independently verified."
        ]
        refs = list(profile.evidence_ids)
        if not evidence_complete:
            classification = "insufficient_evidence"
            confidence = "insufficient"
            rationale = "One or more service, audience, market, or evidence-reference dimensions are missing."
            limitations.append("Competitor qualification requires evidence for all three dimensions.")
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


def _normalize(value: str) -> str:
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
