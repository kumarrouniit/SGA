from datetime import UTC, datetime
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from sga.api import create_app
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.competitor_intelligence.schemas import CompetitorAuditRequest
from sga.crawler.schemas import CrawlResponse, PageEvidence

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
URL_ADAPTER = TypeAdapter(AnyHttpUrl)


def _guava_crawl(
    *,
    text: str = "Tree services for San Diego homeowners.",
    coverage_complete: bool = False,
) -> CrawlResponse:
    url = "https://guavatrees.com/services/tree-care"
    page = PageEvidence(
        final_url=URL_ADAPTER.validate_python(url),
        requested_url=URL_ADAPTER.validate_python(url),
        http_status=200,
        page_title="Tree Care Services",
        meta_description="Tree care service information.",
        headings=["Tree Care Services"],
        meta_robots=[],
        internal_links=[],
        outbound_links=[],
        images=[],
        main_text=text,
        word_count=len(text.split()),
        main_content_available=True,
        main_content_source="main",
        fetched_at=NOW,
        content_fingerprint=sha256(text.encode()).hexdigest(),
    )
    return CrawlResponse(
        requested_url="https://guavatrees.com/services/tree-care",
        pages=[page],
        failures=[],
        request_count=1,
        elapsed_ms=1,
        site_discovery_urls=[URL_ADAPTER.validate_python(url)],
        site_discovery_complete=True,
        crawl_coverage_complete=coverage_complete,
        completed_at=NOW,
    )


def _candidate(
    *,
    candidate_id: str = "arbora",
    host: str = "arbora.example",
    services: list[str] | None = None,
    audiences: list[str] | None = None,
    markets: list[str] | None = None,
    evidence_ids: list[str] | None = None,
    page_text: str = "Tree pruning service for homeowners.",
    extraction_complete: bool = True,
) -> dict[str, object]:
    return {
        "candidate_id": candidate_id,
        "name": "Arbora",
        "homepage_url": f"https://{host}/",
        "profile": {
            "services": services if services is not None else ["tree pruning"],
            "audiences": audiences if audiences is not None else ["homeowners"],
            "markets": markets if markets is not None else ["San Diego"],
            "business_type": "service_provider",
            "evidence_ids": evidence_ids if evidence_ids is not None else ["arbora-service"],
        },
        "pages": [
            {
                "evidence_id": "arbora-service",
                "url": f"https://{host}/services/tree-pruning",
                "observed_at": NOW.isoformat(),
                "source_name": "user supplied extraction",
                "page_type": "service",
                "title": "Tree pruning",
                "headings": ["Tree pruning services"],
                "main_text": page_text,
                "extraction_complete": extraction_complete,
            }
        ],
    }


def _request(
    *,
    crawl: CrawlResponse | None = None,
    candidate: dict[str, object] | None = None,
) -> CompetitorAuditRequest:
    crawl = crawl or _guava_crawl()
    return CompetitorAuditRequest.model_validate(
        {
            "audited_at": NOW.isoformat(),
            "guava_crawl_evidence": crawl.model_dump(mode="json"),
            "guava_service_page_urls": ["https://guavatrees.com/services/tree-care"],
            "target_services": ["tree pruning"],
            "target_audiences": ["homeowners"],
            "target_markets": ["San Diego"],
            "candidates": [candidate or _candidate()],
        }
    )


def test_direct_competitor_and_scoped_candidate_gap_are_evidence_referenced() -> None:
    result = CompetitorIntelligenceEngine().analyze(_request())
    assert result.qualifications[0].classification == "direct_competitor"
    assert result.qualifications[0].evidence_refs == ["arbora-service"]
    assert len(result.gaps) == 1
    assert result.gaps[0].status == "CANDIDATE_GAP"
    assert result.gaps[0].competitor_evidence_refs == ["arbora-service"]
    assert "does not establish site-wide absence" in result.gaps[0].rationale


def test_complete_comparable_evidence_produces_only_scoped_observed_gap() -> None:
    crawl = _guava_crawl(coverage_complete=True)
    result = CompetitorIntelligenceEngine().analyze(_request(crawl=crawl))
    assert result.gaps[0].status == "OBSERVED_GAP"
    assert result.gaps[0].human_review_required


def test_shared_keyword_does_not_qualify_unrelated_candidate() -> None:
    candidate = _candidate(
        services=["accounting"],
        audiences=["enterprise finance teams"],
        markets=["New York"],
    )
    result = CompetitorIntelligenceEngine().analyze(_request(candidate=candidate))
    assert result.qualifications[0].classification == "unrelated"
    assert result.gaps == []


def test_incomplete_business_profile_evidence_abstains() -> None:
    candidate = _candidate(evidence_ids=[])
    result = CompetitorIntelligenceEngine().analyze(_request(candidate=candidate))
    assert result.qualifications[0].classification == "insufficient_evidence"
    assert result.qualifications[0].confidence == "insufficient"


def test_candidate_page_domain_must_match_candidate_homepage() -> None:
    candidate = _candidate()
    pages = candidate["pages"]
    assert isinstance(pages, list)
    page = pages[0]
    assert isinstance(page, dict)
    page["url"] = "https://unrelated.example/services"
    with pytest.raises(ValidationError, match="must match the candidate homepage host"):
        _request(candidate=candidate)


def test_competitor_evidence_ids_must_be_unique_across_candidates() -> None:
    candidate = _candidate(candidate_id="second", host="other.example")
    request_data = _request().model_dump(mode="json")
    request_data["candidates"].append(candidate)
    with pytest.raises(ValidationError, match="unique across candidates"):
        CompetitorAuditRequest.model_validate(request_data)


def test_competitor_urls_reject_credentials_queries_and_guava_domain() -> None:
    for invalid_url in (
        "https://user:password@arbora.example/",
        "https://arbora.example/page?session=private",
        "https://guavatrees.com/services",
    ):
        candidate = _candidate()
        candidate["homepage_url"] = invalid_url
        with pytest.raises(ValidationError):
            _request(candidate=candidate)


def test_guava_crawl_record_rejects_embedded_url_credentials() -> None:
    crawl_data = _guava_crawl().model_dump(mode="json")
    crawl_data["requested_url"] = "https://user:password@guavatrees.com/"
    with pytest.raises(ValidationError, match="authorized HTTPS host"):
        _request(crawl=CrawlResponse.model_validate(crawl_data))


def test_audit_timestamp_cannot_predate_competitor_evidence() -> None:
    candidate = _candidate()
    pages = candidate["pages"]
    assert isinstance(pages, list)
    page = pages[0]
    assert isinstance(page, dict)
    page["observed_at"] = "2026-10-16T12:00:00+00:00"
    with pytest.raises(ValidationError, match="predates supplied source evidence"):
        _request(candidate=candidate)


def test_api_runs_offline_audit_without_invoking_claude() -> None:
    app = create_app()
    response = TestClient(app).post(
        "/api/v1/seo/competitor-audit",
        json=_request().model_dump(mode="json"),
    )
    assert response.status_code == 200
    assert response.json()["qualifications"][0]["classification"] == "direct_competitor"
    assert response.json()["gaps"][0]["status"] == "CANDIDATE_GAP"


def test_api_rejects_oversized_competitor_page_text() -> None:
    candidate = _candidate()
    pages = candidate["pages"]
    assert isinstance(pages, list)
    page = pages[0]
    assert isinstance(page, dict)
    page["main_text"] = "x" * 20_001
    response = TestClient(create_app()).post(
        "/api/v1/seo/competitor-audit",
        json={
            "audited_at": NOW.isoformat(),
            "guava_crawl_evidence": _guava_crawl().model_dump(mode="json"),
            "guava_service_page_urls": ["https://guavatrees.com/services/tree-care"],
            "target_services": ["tree pruning"],
            "target_audiences": ["homeowners"],
            "target_markets": ["San Diego"],
            "candidates": [candidate],
        },
    )
    assert response.status_code == 422
