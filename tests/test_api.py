import asyncio
import json
import threading
from typing import TypedDict

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from sga.api import create_app as _create_app
from sga.auth.router import get_authenticated_account, validate_browser_request
from sga.config import Settings
from sga.errors import (
    ClaudeAuthenticationError,
    ClaudeBudgetExceededError,
    ClaudeRateLimitError,
    ClaudeTimeoutError,
    ClaudeUnavailableError,
    ModelOutputError,
)
from sga.llm.budget import AuditBudget
from sga.llm.schemas import (
    ClaudeCompletion,
    ClaudeTelemetry,
    ClaudeUsage,
    RoutingDecision,
)


def create_app(settings, claude_client=None):
    app = _create_app(settings, claude_client)
    app.dependency_overrides[get_authenticated_account] = lambda: object()
    app.dependency_overrides[validate_browser_request] = lambda: None
    return app


@pytest.fixture(autouse=True)
def bypass_property_database_for_engine_tests(monkeypatch):
    async def allow_test_scope(_request, _urls):
        return None

    monkeypatch.setattr("sga.api.require_property_assignment", allow_test_scope)


class RecordedClaudeCall(TypedDict):
    system: str
    user: str
    response_schema: type[BaseModel]
    decision: RoutingDecision


def valid_analysis() -> dict[str, object]:
    return {
        "summary": "The supplied evidence reports HTTP 200.",
        "findings": [
            {
                "code": "content_review",
                "title": "Review supplied content",
                "description": "Only supplied content was reviewed.",
                "severity": "info",
                "evidence_refs": ["http_status"],
                "confidence": 0.5,
            }
        ],
        "recommendations": [
            {
                "action": "Review the content with its owner.",
                "rationale": "The supplied evidence is limited.",
                "evidence_refs": ["http_status"],
            }
        ],
        "confidence": 0.5,
        "limitations": ["Only supplied evidence was reviewed."],
    }


class FakeClaudeClient:
    def __init__(self, result: dict[str, object] | Exception | str | None = None):
        self.result = result if result is not None else valid_analysis()
        self.calls: list[RecordedClaudeCall] = []
        self.reported_cost_usd = 0.0001

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
        budget: AuditBudget | None = None,
    ) -> ClaudeCompletion:
        _ = budget
        self.calls.append(
            {
                "system": system,
                "user": user,
                "response_schema": response_schema,
                "decision": decision,
            }
        )
        if isinstance(self.result, Exception):
            raise self.result
        text = self.result if isinstance(self.result, str) else json.dumps(self.result)
        completion = ClaudeCompletion(
            text=text,
            telemetry=ClaudeTelemetry(
                model_id=decision.model_id,
                effort=decision.effort,
                task_category=decision.task_category,
                latency_ms=2,
                usage=ClaudeUsage(input_tokens=20, output_tokens=30),
                estimated_cost_usd=self.reported_cost_usd,
                retry_count=0,
                validation_succeeded=True,
            ),
        )
        if budget is not None:
            reservation = budget.reserve(
                decision.estimated_cost_usd,
                decision.request_cost_limit_usd,
            )
            reservation.reconcile(completion.telemetry.estimated_cost_usd)
        return completion


def test_health_and_system_status_do_not_call_claude() -> None:
    client = FakeClaudeClient()
    app = create_app(Settings(), client)
    http = TestClient(app)
    assert http.get("/health").json() == {"status": "ok"}
    assert http.get("/api/v1/system/status").json() == {
        "application": "ok",
        "claude": {
            "status": "unconfigured",
            "models": [
                "claude-haiku-5-5",
                "claude-sonnet-5-5",
                "claude-opus-5-5",
            ],
        },
    }
    assert client.calls == []


def test_configured_system_status_does_not_make_paid_request() -> None:
    client = FakeClaudeClient()
    response = TestClient(
        create_app(Settings(anthropic_api_key=SecretStr("test-only")), client)
    ).get("/api/v1/system/status")
    assert response.status_code == 200
    assert response.json()["claude"]["status"] == "configured"
    assert client.calls == []


@pytest.mark.parametrize("http_status", [404, 500, 503])
def test_verified_http_status_analysis_uses_deterministic_python(
    http_status: int,
) -> None:
    client = FakeClaudeClient()
    response = TestClient(create_app(Settings(), client)).post(
        "/api/v1/seo/analyze",
        json={"url": "https://example.com/services", "http_status": http_status},
    )
    assert response.status_code == 200
    assert response.json()["findings"][0]["evidence_refs"] == ["http_status"]
    assert client.calls == []


def test_semantic_seo_analysis_uses_configured_claude_tier() -> None:
    client = FakeClaudeClient()
    response = TestClient(
        create_app(Settings(anthropic_api_key="test-only"), client)  # type: ignore[arg-type]
    ).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "http_status": 200,
            "page_title": "Services",
        },
    )
    assert response.status_code == 200
    assert len(client.calls) == 1
    decision = client.calls[0]["decision"]
    assert isinstance(decision, RoutingDecision)
    assert decision.tier == "fast"
    assert decision.effort == "medium"


def test_validation_failure_escalates_once_and_tracks_actual_spend() -> None:
    class ValidationThenValid(FakeClaudeClient):
        async def complete_json(
            self,
            *,
            system: str,
            user: str,
            response_schema: type[BaseModel],
            decision: RoutingDecision,
            budget: AuditBudget | None = None,
        ) -> ClaudeCompletion:
            self.result = (
                {"invalid": "first response"} if not self.calls else valid_analysis()
            )
            self.reported_cost_usd = 0.0001
            return await super().complete_json(
                system=system,
                user=user,
                response_schema=response_schema,
                decision=decision,
                budget=budget,
            )

    client = ValidationThenValid()
    response = TestClient(
        create_app(Settings(anthropic_api_key=SecretStr("test-only")), client)
    ).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "http_status": 200,
            "headings": [f"heading {index}" for index in range(13)],
        },
    )

    assert response.status_code == 200
    assert [call["decision"].tier for call in client.calls] == [
        "balanced",
        "advanced",
    ]
    assert client.calls[1]["decision"].escalation_count == 1


def test_escalation_is_rejected_when_cumulative_budget_is_insufficient() -> None:
    class ExpensiveFirstAttempt(FakeClaudeClient):
        async def complete_json(
            self,
            *,
            system: str,
            user: str,
            response_schema: type[BaseModel],
            decision: RoutingDecision,
            budget: AuditBudget | None = None,
        ) -> ClaudeCompletion:
            self.result = {"invalid": "first response"}
            self.reported_cost_usd = decision.estimated_cost_usd * 0.99
            return await super().complete_json(
                system=system,
                user=user,
                response_schema=response_schema,
                decision=decision,
                budget=budget,
            )

    client = ExpensiveFirstAttempt()
    response = TestClient(
        create_app(
            Settings(
                anthropic_api_key=SecretStr("test-only"),
                claude_request_cost_limit_usd=0.015,
                claude_max_output_tokens=128,
            ),
            client,
        )
    ).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "http_status": 200,
            "headings": [f"heading {index}" for index in range(13)],
        },
    )

    assert response.status_code == 502
    assert len(client.calls) == 1


def test_unconfigured_inference_fails_without_fabricated_analysis() -> None:
    response = TestClient(create_app(Settings())).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "page_title": "Services",
            "http_status": 200,
        },
    )
    assert response.status_code == 503
    assert (
        response.json()["detail"]
        == "ANTHROPIC_API_KEY is required for Claude inference"
    )


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (ClaudeTimeoutError(), 504),
        (ClaudeAuthenticationError(), 503),
        (ClaudeRateLimitError(), 503),
        (ClaudeUnavailableError(), 503),
        (ClaudeBudgetExceededError(), 429),
        (ModelOutputError("invalid response"), 502),
    ],
)
def test_claude_errors_are_explicit(
    error: Exception,
    expected_status: int,
) -> None:
    response = TestClient(
        create_app(
            Settings(anthropic_api_key=SecretStr("test-only")),
            FakeClaudeClient(error),
        )
    ).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "page_title": "Services",
            "http_status": 200,
        },
    )
    assert response.status_code == expected_status
    assert "test-only" not in response.text


def test_untrusted_or_invalid_model_output_is_rejected() -> None:
    result = valid_analysis()
    result["findings"] = [
        {
            **result["findings"][0],  # type: ignore[index]
            "evidence_refs": ["page_title"],
        }
    ]
    response = TestClient(
        create_app(
            Settings(anthropic_api_key=SecretStr("test-only")),
            FakeClaudeClient(result),
        )
    ).post(
        "/api/v1/seo/analyze",
        json={"url": "https://example.com", "http_status": 200},
    )
    assert response.status_code == 502
    assert "not supplied" in response.json()["detail"]


def test_health_stays_responsive_during_inference() -> None:
    entered = threading.Event()
    release = threading.Event()

    class BlockingClient(FakeClaudeClient):
        async def complete_json(
            self,
            *,
            system: str,
            user: str,
            response_schema: type[BaseModel],
            decision: RoutingDecision,
            budget: AuditBudget | None = None,
        ) -> ClaudeCompletion:
            entered.set()
            await asyncio.to_thread(release.wait, 3)
            return await super().complete_json(
                system=system,
                user=user,
                response_schema=response_schema,
                decision=decision,
                budget=budget,
            )

    client = TestClient(
        create_app(
            Settings(anthropic_api_key=SecretStr("test-only")),
            BlockingClient(),
        )
    )
    result: list[int] = []
    request_thread = threading.Thread(
        target=lambda: result.append(
            client.post(
                "/api/v1/seo/analyze",
                json={
                    "url": "https://example.com/services",
                    "page_title": "Services",
                    "http_status": 200,
                },
            ).status_code
        )
    )
    request_thread.start()
    try:
        assert entered.wait(timeout=2)
        health_response = client.get("/health")
    finally:
        release.set()
        request_thread.join(timeout=3)
    assert not request_thread.is_alive()
    assert health_response.status_code == 200
    assert result[0] == 200
