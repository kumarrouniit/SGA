from datetime import UTC, datetime
from threading import BoundedSemaphore

import pytest
from fastapi.testclient import TestClient

from sga.api import create_app
from sga.config import Settings
from sga.keyword_audit.schemas import KeywordAuditResponse
from sga.keyword_research_v2.schemas import KeywordResearchV2Request
from sga.keyword_research_v2.topic_intelligence import analyze_keyword_research_v23
from sga.keyword_research_v2.topic_intelligence_schemas import (
    KeywordResearchV23Response,
)
from sga.keyword_research_v2.topic_intelligence_worker import (
    KeywordResearchWorkerError,
    WorkerErrorCode,
    WorkerErrorDetails,
)

API_PATH = "/api/v1/seo/keyword-research/v2.3"
NOW = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)


def _request_payload(**updates: object) -> dict[str, object]:
    return {
        "audit_id": "api-m103",
        "audited_at": NOW.isoformat(),
        "canonical_property_url": "https://guavatrees.com/",
        "authorized_target_pages": [],
        **updates,
    }


def _valid_m5(audit_id: str = "KEYWORD-AUDIT-0123456789abcdef") -> dict[str, object]:
    return {
        "audit_id": audit_id,
        "audited_at": NOW.isoformat(),
        "requested_url": "https://guavatrees.com/",
        "pages_analyzed": 0,
        "keywords": [],
        "keyword_clusters": [],
        "page_mappings": [],
        "semantic_entities": [],
        "model_inferred_entity_candidates": [],
        "entity_relationships": [],
        "topic_gaps": [],
        "topic_cluster_plans": [],
        "cannibalization_candidates": [],
        "findings": [],
        "unavailable_checks": [],
        "unavailable_metrics": ["search_volume"],
        "summary": "Offline fixture.",
    }


def _empty_crawl() -> dict[str, object]:
    return {
        "requested_url": "https://guavatrees.com/",
        "pages": [],
        "failures": [],
        "site_discovery_urls": [],
        "request_count": 0,
        "elapsed_ms": 0,
        "completed_at": NOW.isoformat(),
    }


def _empty_keyword_response() -> KeywordAuditResponse:
    return KeywordAuditResponse(
        audit_id="KEYWORD-AUDIT-0123456789abcdef",
        audited_at=NOW,
        requested_url="https://guavatrees.com/",
        pages_analyzed=0,
        keywords=[],
        keyword_clusters=[],
        page_mappings=[],
        semantic_entities=[],
        model_inferred_entity_candidates=[],
        entity_relationships=[],
        topic_gaps=[],
        topic_cluster_plans=[],
        cannibalization_candidates=[],
        findings=[],
        unavailable_checks=[],
        unavailable_metrics=["search_volume"],
        summary="Offline fixture.",
    )


class _FakeSupervisor:
    def __init__(
        self,
        result: KeywordResearchV23Response | KeywordResearchWorkerError | None = None,
    ) -> None:
        self.result = result
        self.calls = []

    def analyze(self, request, *, m5=None, m6=None, m7=None, m7_request=None):
        self.calls.append((request, m5, m6, m7, m7_request))
        if isinstance(self.result, KeywordResearchWorkerError):
            raise self.result
        if self.result is not None:
            return self.result
        return analyze_keyword_research_v23(
            request, m5=m5, m6=m6, m7=m7, m7_request=m7_request
        )


def _worker_error(
    code: WorkerErrorCode, message: str = "safe test error"
) -> KeywordResearchWorkerError:
    return KeywordResearchWorkerError(WorkerErrorDetails(code=code, message=message))


def test_v23_endpoint_executes_mocked_supervisor_and_returns_valid_response() -> None:
    supervisor = _FakeSupervisor()
    app = create_app(Settings())
    app.state.keyword_research_v23_supervisor = supervisor

    response = TestClient(app).post(
        API_PATH,
        json={"request": _request_payload()},
    )

    assert response.status_code == 200
    parsed = KeywordResearchV23Response.model_validate(response.json())
    assert parsed == analyze_keyword_research_v23(
        KeywordResearchV2Request.model_validate(_request_payload())
    )
    assert len(supervisor.calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"request": {"audit_id": "bad", "canonical_property_url": "http://x"}},
        {"request": _request_payload(), "unexpected": "not allowed"},
    ],
)
def test_v23_endpoint_rejects_invalid_typed_envelopes(body) -> None:
    response = TestClient(create_app(Settings())).post(API_PATH, json=body)
    assert response.status_code == 422


def test_v23_endpoint_rejects_inconsistent_upstream_audit_reference() -> None:
    request = _request_payload(
        existing_audit_references=[
            {
                "module": "M5",
                "audit_id": "KEYWORD-AUDIT-ffffffffffffffff",
                "evidence_ids": [],
            }
        ]
    )
    response = TestClient(create_app(Settings())).post(
        API_PATH,
        json={"request": request, "m5": _valid_m5()},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Upstream audit references are inconsistent with supplied audit data"
    )


def test_v23_endpoint_accepts_matching_typed_upstream_audit_reference() -> None:
    supervisor = _FakeSupervisor()
    app = create_app(Settings())
    app.state.keyword_research_v23_supervisor = supervisor
    request = _request_payload(
        existing_audit_references=[
            {
                "module": "M5",
                "audit_id": "KEYWORD-AUDIT-0123456789abcdef",
                "evidence_ids": [],
            }
        ]
    )

    response = TestClient(app).post(
        API_PATH,
        json={"request": request, "m5": _valid_m5()},
    )

    assert response.status_code == 200
    assert supervisor.calls[0][1].audit_id == "KEYWORD-AUDIT-0123456789abcdef"


def test_v23_endpoint_rejects_unmatched_registered_evidence() -> None:
    audit_id = "KEYWORD-AUDIT-0123456789abcdef"
    request = _request_payload(
        existing_audit_references=[
            {"module": "M5", "audit_id": audit_id, "evidence_ids": []}
        ],
        trusted_source_references=[
            {
                "module": "M5",
                "evidence_id": "unknown-evidence",
                "parent_audit_id": audit_id,
                "ownership": "first_party",
                "canonical_property_url": "https://guavatrees.com/",
                "canonical_page_url": "https://guavatrees.com/",
            }
        ],
    )
    response = TestClient(create_app(Settings())).post(
        API_PATH,
        json={"request": request, "m5": _valid_m5(audit_id)},
    )
    assert response.status_code == 422
    assert "inconsistent" in response.json()["detail"]


def test_m7_response_requires_typed_source_request() -> None:
    response = TestClient(create_app(Settings())).post(
        API_PATH,
        json={"request": _request_payload(), "m7": {}},
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("code", "status_code"),
    [
        ("unsupported_platform", 503),
        ("resource_enforcement_unavailable", 503),
        ("worker_timeout", 504),
        ("oversized_input", 413),
        ("oversized_output", 413),
        ("resource_limit_exceeded", 413),
        ("concurrent_job", 409),
        ("worker_cancelled", 503),
        ("worker_failed", 500),
        ("worker_memory_limit", 500),
        ("worker_cleanup_failed", 500),
    ],
)
def test_worker_errors_map_to_safe_http_statuses(
    code: WorkerErrorCode, status_code: int
) -> None:
    supervisor = _FakeSupervisor(
        _worker_error(code, "private path /secret/request.json")
    )
    app = create_app(Settings())
    app.state.keyword_research_v23_supervisor = supervisor

    response = TestClient(app).post(
        API_PATH,
        json={"request": _request_payload()},
    )

    assert response.status_code == status_code
    assert "private path" not in response.text
    assert "/secret/" not in response.text


def test_unsupported_platform_fails_closed_without_in_process_fallback(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence_worker.platform.system",
        lambda: "Darwin",
    )

    def no_fallback(*args, **kwargs):
        pytest.fail("unsupported isolation must not run in-process analysis")

    monkeypatch.setattr(
        "sga.keyword_research_v2.topic_intelligence.analyze_keyword_research_v23",
        no_fallback,
    )
    app = create_app(Settings())
    response = TestClient(app).post(
        API_PATH,
        json={"request": _request_payload()},
    )

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]


def test_v23_endpoint_enforces_body_size_and_json_nesting_limits() -> None:
    client = TestClient(create_app(Settings()))

    oversized = client.post(API_PATH, content=b" " * 10_000_001)
    nested = client.post(
        API_PATH,
        content=b'{"request":' + (b"[" * 33) + (b"]" * 33) + b"}",
        headers={"content-type": "application/json"},
    )

    assert oversized.status_code == 413
    assert "10 MB" in oversized.json()["detail"]
    assert nested.status_code == 400
    assert "32-level" in nested.json()["detail"]


def test_app_initializes_supervisor_once_without_probing_systemd(monkeypatch) -> None:
    instances = []

    class FakeSupervisor:
        def __init__(self, **options) -> None:
            self.options = options
            instances.append(self)

    monkeypatch.setattr("sga.api.IsolatedKeywordResearchSupervisor", FakeSupervisor)

    app = create_app(Settings())

    assert len(instances) == 1
    assert app.state.keyword_research_v23_supervisor is instances[0]


def test_existing_keyword_audit_endpoint_contract_is_unchanged(monkeypatch) -> None:
    app = create_app(Settings())
    expected = _empty_keyword_response()
    app.state.keyword_intelligence_engine.analyze = lambda _crawl, _payload: expected
    app.state.keyword_audit_slot = BoundedSemaphore(value=1)
    response = TestClient(app).post(
        "/api/v1/seo/keyword-audit",
        json={
            "audited_at": NOW.isoformat(),
            "crawl_evidence": _empty_crawl(),
        },
    )

    assert response.status_code == 200
    assert response.json()["audit_id"] == expected.audit_id
    assert response.json()["summary"] == expected.summary
    assert "resource_assessment" not in response.json()
