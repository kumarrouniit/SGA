"""Workflow behavior checks; auth bypasses below are explicit and test-local."""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from sga.api import create_app
from sga.auth.router import get_authenticated_account, validate_browser_request
from sga.config import Settings

EVIDENCE = {
    "requested_url": "https://guavatrees.com/",
    "pages": [],
    "failures": [],
    "request_count": 0,
    "elapsed_ms": 0,
    "completed_at": "2026-10-30T10:00:00Z",
}


def test_workflow_requires_authentication():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert client.post(
            "/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE}
        ).status_code in (401, 403)


@pytest.fixture
def client(monkeypatch):
    app = create_app(Settings(_env_file=None))
    app.dependency_overrides[get_authenticated_account] = lambda: object()
    app.dependency_overrides[validate_browser_request] = lambda: None

    async def authorize(*_args):
        pass

    monkeypatch.setattr("sga.api.require_property_assignment", authorize)
    with TestClient(app) as client:
        yield client


def test_saved_evidence_runs_all_modules_without_network(client):
    evidence = {
        **EVIDENCE,
        "pages": [
            {
                "final_url": "https://guavatrees.com/",
                "http_status": 200,
                "page_title": "Tree care",
                "headings": ["Tree care"],
                "question_headings": [
                    {
                        "heading": "What services do you offer?",
                        "paragraph_excerpt": "Tree care services for local gardens.",
                    }
                ],
                "meta_robots": [],
                "internal_links": [],
                "outbound_links": [],
                "images": [],
                "main_text": "Tree care services for local gardens.",
                "word_count": 7,
                "fetched_at": EVIDENCE["completed_at"],
                "content_fingerprint": "a" * 64,
            }
        ],
    }
    response = client.post("/api/v1/seo/audit", json={"crawl_evidence": evidence})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "completed"
    assert result["pages_collected"] == 1
    assert result["keyword_strategy"]["records"][0]["query"] == "Tree care"
    assert result["keyword_strategy"]["records"][0]["crawl"][0]["value"] == "Tree care"
    assert result["answer_readiness"]["pages_with_evidence"] == 1
    assert result["answer_readiness"]["headings_with_paragraph"] == 1
    assert all(
        result[key] is not None for key in ("technical", "onpage", "links", "keywords")
    )


def test_partial_failure_and_slot_release(client):
    slot = client.app.state.onpage_audit_slot
    slot.acquire()
    try:
        response = client.post("/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE})
        assert response.status_code == 200
        assert response.json()["status"] == "partial"
        assert response.json()["failures"][0]["module"] == "onpage"
    finally:
        slot.release()
    assert (
        client.post("/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE}).json()[
            "status"
        ]
        == "completed"
    )


def test_denial_prevents_engine_work(client, monkeypatch):
    async def deny(*_args):
        raise HTTPException(status_code=403)

    def unexpected(*_args):
        pytest.fail("engine ran before authorization")

    monkeypatch.setattr("sga.api.require_property_assignment", deny)
    monkeypatch.setattr(client.app.state.technical_audit_engine, "analyze", unexpected)
    assert (
        client.post("/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE}).status_code
        == 403
    )


def test_crawl_still_requires_opt_in(client):
    response = client.post(
        "/api/v1/seo/audit", json={"crawl_request": {"url": "https://guavatrees.com/"}}
    )
    assert response.status_code == 404


def test_live_workflow_collects_once(client, monkeypatch):
    from sga.crawler.schemas import CrawlResponse

    calls = []

    async def crawl_once(*_args):
        calls.append(1)
        return CrawlResponse.model_validate(EVIDENCE)

    monkeypatch.setattr("sga.api.crawl_website", crawl_once)
    response = client.post(
        "/api/v1/seo/audit",
        json={"crawl_request": {"url": "https://guavatrees.com/"}},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert calls == [1]


def test_revocation_between_modules_aborts_and_releases_slot(client, monkeypatch):
    checks = []

    async def revoke_during_workflow(*_args):
        checks.append(1)
        if len(checks) == 4:
            raise HTTPException(status_code=403)

    def unexpected(*_args):
        pytest.fail("later module ran after authorization was revoked")

    monkeypatch.setattr("sga.api.require_property_assignment", revoke_during_workflow)
    monkeypatch.setattr(
        client.app.state.link_intelligence_engine, "analyze", unexpected
    )
    response = client.post("/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE})
    assert response.status_code == 403
    slot = client.app.state.audit_workflow_slot
    assert slot.acquire(blocking=False)
    slot.release()


def test_six_modules_and_selected_execution(client):
    response = client.post("/api/v1/seo/audit", json={"crawl_evidence": EVIDENCE})
    assert response.status_code == 200
    assert response.json()["content"] is not None
    assert response.json()["structured"] is not None
    response = client.post(
        "/api/v1/seo/audit",
        json={"crawl_evidence": EVIDENCE, "modules": ["structured"]},
    )
    assert response.json()["structured"] is not None
    assert response.json()["technical"] is None
    assert (
        client.post(
            "/api/v1/seo/audit",
            json={"crawl_evidence": EVIDENCE, "modules": ["technical", "technical"]},
        ).status_code
        == 422
    )


def test_catalog_and_schema(client):
    modules = client.get("/api/v1/modules")
    assert modules.status_code == 200
    assert modules.headers["cache-control"] == "no-store"
    items = modules.json()
    assert len(items) == 10
    assert len([item for item in items if item["input"] == "crawl"]) == 6
    for module in ("competitors", "performance", "backlinks", "research"):
        assert client.get(f"/api/v1/modules/{module}/schema").status_code == 200
    assert client.get("/api/v1/modules/not-a-module/schema").status_code == 404


def test_specialist_submission_validation_and_scope():
    from pydantic import ValidationError

    from sga.specialists import SpecialistRunRequest, submission_urls

    payload = SpecialistRunRequest(
        module="performance",
        requested_url="https://guavatrees.com/",
        evidence={"requested_url": "https://www.guavatrees.com/"},
    )
    assert submission_urls(payload) == [
        "https://guavatrees.com/",
        "https://www.guavatrees.com/",
    ]
    with pytest.raises(ValidationError, match="write_reports"):
        SpecialistRunRequest(
            module="performance",
            requested_url="https://guavatrees.com/",
            evidence={
                "requested_url": "https://guavatrees.com/",
                "write_reports": True,
            },
        )
    with pytest.raises(ValidationError):
        SpecialistRunRequest(
            module="backlinks", requested_url="https://guavatrees.com/", evidence={}
        )


@pytest.mark.asyncio
async def test_specialist_executes_existing_performance_handler(client):
    from starlette.requests import Request

    from sga.api import dashboard_audit
    from sga.specialists import SpecialistRunRequest

    request = Request({"type": "http", "app": client.app})
    payload = SpecialistRunRequest(
        module="performance",
        requested_url="https://guavatrees.com/",
        evidence={"requested_url": "https://guavatrees.com/"},
    )
    result = await dashboard_audit(payload, request)
    assert result.status == "completed"
    assert result.performance is not None
    assert result.technical is None


@pytest.mark.asyncio
@pytest.mark.parametrize("module", ["competitors", "backlinks"])
async def test_supplied_specialists_execute_real_engines(client, module):
    from starlette.requests import Request
    from test_backlink_audit import backlink
    from test_backlink_audit import request as backlink_request
    from test_competitor_intelligence import _request as competitor_request

    from sga.api import dashboard_audit
    from sga.specialists import SpecialistRunRequest

    evidence = (
        competitor_request()
        if module == "competitors"
        else backlink_request([backlink()])
    )
    payload = SpecialistRunRequest(
        module=module,
        requested_url="https://guavatrees.com/",
        evidence=evidence.model_dump(mode="json"),
    )
    result = await dashboard_audit(
        payload, Request({"type": "http", "app": client.app})
    )
    assert result.status == "completed"
    assert getattr(result, module) is not None


def test_dashboard_rejects_paid_competitor_semantics():
    from pydantic import ValidationError
    from test_competitor_intelligence import _request

    from sga.specialists import SpecialistRunRequest

    with pytest.raises(ValidationError, match="paid Claude"):
        SpecialistRunRequest(
            module="competitors",
            requested_url="https://guavatrees.com/",
            evidence=_request(use_claude_semantics=True).model_dump(mode="json"),
        )


@pytest.mark.asyncio
async def test_research_worker_is_not_bypassed_on_mac(client, monkeypatch):
    from starlette.requests import Request
    from test_keyword_research_api import _request_payload

    from sga.api import dashboard_audit
    from sga.specialists import SpecialistRunRequest, catalog

    monkeypatch.setattr("sga.specialists.sys.platform", "darwin")
    assert not next(item for item in catalog() if item["id"] == "research")["available"]
    payload = SpecialistRunRequest(
        module="research",
        requested_url="https://guavatrees.com/",
        evidence={"request": _request_payload()},
    )
    with pytest.raises(HTTPException) as caught:
        await dashboard_audit(payload, Request({"type": "http", "app": client.app}))
    assert caught.value.status_code == 503
