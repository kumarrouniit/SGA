import json
import os
from types import SimpleNamespace
from typing import Protocol, cast

import anthropic
import pytest
from pydantic import SecretStr

from sga.config import Settings
from sga.errors import (
    ClaudeAuthenticationError,
    ClaudeBudgetExceededError,
    ClaudeConfigurationError,
    ClaudeRateLimitError,
    ClaudeTimeoutError,
    ClaudeUnavailableError,
    ModelOutputError,
)
from sga.llm.anthropic_client import (
    AnthropicClaudeClient,
    estimate_request_input_tokens,
)
from sga.llm.budget import AuditBudget, BudgetCoordinator
from sga.llm.model_router import ModelRouter, get_model_spec
from sga.llm.schemas import ClaudeCompletion, RouteRequest, RoutingDecision
from sga.llm.structured_schema import anthropic_schema_for
from sga.schemas import SeoAnalysis, SeoEvidence

LIVE_ENVIRONMENT_VARIABLE = "SGA_RUN_CLAUDE_HAIKU_LIVE"
MAX_OUTPUT_TOKENS = 1024
BUDGET_CEILING_USD = 0.01
SYSTEM_PROMPT = (
    "Analyze only the supplied SEO evidence. Report the supplied HTTP status; "
    "do not infer URL intent or invent website facts. Return concise JSON "
    "conforming to the required schema."
)
VALID_ANALYSIS_JSON = json.dumps(
    {
        "summary": "Supplied evidence reports HTTP 404.",
        "findings": [
            {
                "code": "http_404",
                "title": "Supplied HTTP 404",
                "description": "The supplied status is 404; URL intent is unknown.",
                "severity": "info",
                "evidence_refs": ["http_status"],
                "confidence": 1.0,
            }
        ],
        "recommendations": [
            {
                "action": "Verify whether the URL is intended to exist.",
                "rationale": "The supplied status alone does not establish URL intent.",
                "evidence_refs": ["http_status"],
            }
        ],
        "confidence": 1.0,
        "limitations": ["Only the supplied HTTP status was assessed."],
    },
    separators=(",", ":"),
)

pytestmark = pytest.mark.integration


class _MessagesEndpoint(Protocol):
    async def create(self, **kwargs: object) -> object: ...


class _CountingMessages:
    def __init__(
        self,
        endpoint: _MessagesEndpoint | None,
        response: object | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.response = response
        self.request_count = 0
        self.last_request: dict[str, object] | None = None

    async def create(self, **kwargs: object) -> object:
        self.request_count += 1
        self.last_request = kwargs
        if self.endpoint is not None:
            return await self.endpoint.create(**kwargs)
        return self.response


class _CountingClient:
    def __init__(self, endpoint: _CountingMessages) -> None:
        self.messages: _MessagesEndpoint = endpoint


def _settings(api_key: SecretStr) -> Settings:
    return Settings.model_validate(
        {
            "anthropic_api_key": api_key,
            "claude_fast_model": "claude-haiku-5-5",
            "claude_fast_efforts": ["low"],
            "claude_fast_request_cost_limit_usd": BUDGET_CEILING_USD,
            "claude_request_cost_limit_usd": BUDGET_CEILING_USD,
            "claude_audit_cost_limit_usd": BUDGET_CEILING_USD,
            "claude_max_output_tokens": MAX_OUTPUT_TOKENS,
            "claude_max_retries": 0,
        }
    )


def _prepare_request(
    settings: Settings,
) -> tuple[RoutingDecision, str, str, BudgetCoordinator, AuditBudget]:
    assert settings.claude_request_cost_limit_usd == BUDGET_CEILING_USD
    assert settings.claude_fast_request_cost_limit_usd == BUDGET_CEILING_USD
    assert settings.claude_audit_cost_limit_usd == BUDGET_CEILING_USD
    assert settings.claude_max_retries == 0
    assert settings.claude_max_output_tokens == MAX_OUTPUT_TOKENS
    evidence = SeoEvidence(http_status=404).model_dump(exclude_none=True)
    user_prompt = json.dumps(evidence, separators=(",", ":"))
    input_bound = estimate_request_input_tokens(
        SYSTEM_PROMPT,
        user_prompt,
        anthropic_schema_for(SeoAnalysis),
    )
    maximum_reservation = get_model_spec(settings, "fast").maximum_cost(
        input_bound,
        MAX_OUTPUT_TOKENS,
    )
    assert maximum_reservation <= BUDGET_CEILING_USD
    coordinator = BudgetCoordinator(
        audit_limit_usd=BUDGET_CEILING_USD,
        request_limit_usd=BUDGET_CEILING_USD,
    )
    budget = coordinator.begin_audit()
    decision = ModelRouter(settings).route(
        RouteRequest(
            task_category="simple_classification",
            evidence_chars=len(user_prompt),
            quality="routine",
            latency="standard",
            token_budget=MAX_OUTPUT_TOKENS,
            request_cost_limit_usd=BUDGET_CEILING_USD,
            estimated_input_tokens=input_bound,
            remaining_audit_budget_usd=budget.remaining_usd,
        )
    )
    assert decision.tier == "fast"
    assert decision.model_id == "claude-haiku-5-5"
    assert decision.effort == "low"
    assert decision.max_output_tokens == MAX_OUTPUT_TOKENS
    assert decision.request_cost_limit_usd == BUDGET_CEILING_USD
    assert decision.estimated_cost_usd <= BUDGET_CEILING_USD
    return decision, SYSTEM_PROMPT, user_prompt, coordinator, budget


def _assert_accounting(
    completion: ClaudeCompletion,
    decision: RoutingDecision,
    budget: AuditBudget,
    request_count: int,
    settings: Settings,
) -> None:
    assert request_count == 1
    telemetry = completion.telemetry
    usage = telemetry.usage
    assert telemetry.validation_succeeded
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0
    expected_cost = get_model_spec(settings, "fast").estimate_cost(
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_input_tokens,
        usage.cache_creation_5m_input_tokens,
        usage.cache_creation_1h_input_tokens,
        total_input_tokens=(
            usage.input_tokens
            + usage.cache_read_input_tokens
            + usage.cache_creation_input_tokens
        ),
    )
    assert telemetry.estimated_cost_usd == pytest.approx(expected_cost)
    assert budget.spent_usd == pytest.approx(expected_cost)
    assert budget.remaining_usd == pytest.approx(BUDGET_CEILING_USD - expected_cost)
    assert budget.spent_usd <= BUDGET_CEILING_USD
    assert decision.max_output_tokens == MAX_OUTPUT_TOKENS


def _offline_response() -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=VALID_ANALYSIS_JSON)],
        usage=SimpleNamespace(
            input_tokens=48,
            output_tokens=104,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            cache_creation=SimpleNamespace(
                ephemeral_5m_input_tokens=0,
                ephemeral_1h_input_tokens=0,
            ),
        ),
        stop_reason="end_turn",
    )


@pytest.mark.asyncio
async def test_haiku_live_test_path_is_verified_offline() -> None:
    settings = _settings(SecretStr("offline-test-only"))
    decision, system, user, coordinator, budget = _prepare_request(settings)
    endpoint = _CountingMessages(endpoint=None, response=_offline_response())
    adapter = AnthropicClaudeClient(
        settings,
        client=_CountingClient(endpoint),
        budget_coordinator=coordinator,
    )

    try:
        completion = await adapter.complete_json(
            system=system,
            user=user,
            response_schema=SeoAnalysis,
            decision=decision,
            budget=budget,
        )
        parsed = SeoAnalysis.model_validate_json(completion.text)
        assert parsed.findings[0].evidence_refs == ["http_status"]
        assert endpoint.last_request is not None
        assert endpoint.last_request["model"] == "claude-haiku-5-5"
        assert endpoint.last_request["max_tokens"] == MAX_OUTPUT_TOKENS
        _assert_accounting(
            completion,
            decision,
            budget,
            endpoint.request_count,
            settings,
        )
    finally:
        budget.close()


@pytest.mark.skipif(
    os.getenv(LIVE_ENVIRONMENT_VARIABLE) != "1" or not os.getenv("ANTHROPIC_API_KEY"),
    reason=(
        f"set {LIVE_ENVIRONMENT_VARIABLE}=1 and ANTHROPIC_API_KEY to run "
        "the explicitly authorized, potentially billable Haiku API test"
    ),
)
@pytest.mark.asyncio
async def test_live_claude_haiku_low_effort_structured_seo_response() -> None:
    api_key = os.environ["ANTHROPIC_API_KEY"]
    settings = _settings(SecretStr(api_key))
    decision, system, user, coordinator, budget = _prepare_request(settings)
    provider = anthropic.AsyncAnthropic(
        api_key=api_key,
        max_retries=0,
        timeout=settings.claude_api_timeout_seconds,
    )
    endpoint = _CountingMessages(cast(_MessagesEndpoint, provider.messages))
    adapter = AnthropicClaudeClient(
        settings,
        client=_CountingClient(endpoint),
        budget_coordinator=coordinator,
    )

    try:
        try:
            completion = await adapter.complete_json(
                system=system,
                user=user,
                response_schema=SeoAnalysis,
                decision=decision,
                budget=budget,
            )
        except (
            anthropic.APIError,
            ClaudeAuthenticationError,
            ClaudeBudgetExceededError,
            ClaudeConfigurationError,
            ClaudeRateLimitError,
            ClaudeTimeoutError,
            ClaudeUnavailableError,
            ModelOutputError,
        ) as exc:
            pytest.fail(
                "Live Claude test failed "
                f"({type(exc).__name__}); provider details omitted."
            )
        parsed = SeoAnalysis.model_validate_json(completion.text)
        assert parsed.findings[0].evidence_refs == ["http_status"]
        assert endpoint.last_request is not None
        assert endpoint.last_request["model"] == "claude-haiku-5-5"
        assert endpoint.last_request["max_tokens"] == MAX_OUTPUT_TOKENS
        _assert_accounting(
            completion,
            decision,
            budget,
            endpoint.request_count,
            settings,
        )
    finally:
        budget.close()
        await provider.close()
