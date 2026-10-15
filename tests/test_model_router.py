from dataclasses import replace

import pytest

from sga.config import Settings
from sga.errors import ClaudeBudgetExceededError, ClaudeConfigurationError
from sga.llm.model_router import ModelRouter
from sga.llm.schemas import RouteRequest


def _request() -> RouteRequest:
    return RouteRequest(
        task_category="simple_classification",
        evidence_chars=400,
        quality="normal",
        latency="standard",
        token_budget=256,
        request_cost_limit_usd=0.02,
    )


def test_simple_task_routes_to_configured_fast_tier_without_a_model_call() -> None:
    decision = ModelRouter(Settings()).route(_request())

    assert decision.tier == "fast"
    assert decision.model_id == "claude-haiku-5-5"
    assert decision.effort == "medium"
    assert decision.estimated_cost_usd < decision.request_cost_limit_usd


def test_complex_high_quality_task_routes_to_advanced_tier() -> None:
    decision = ModelRouter(Settings()).route(
        replace(_request(), task_category="complex_strategy", quality="high")
    )

    assert decision.tier == "advanced"
    assert decision.effort == "high"


def test_router_rejects_input_over_the_configured_token_budget() -> None:
    router = ModelRouter(Settings(claude_max_input_tokens=256))

    with pytest.raises(ClaudeBudgetExceededError, match="input-token budget"):
        router.route(replace(_request(), evidence_chars=2048))


def test_router_rejects_unsupported_effort_for_configured_tier() -> None:
    settings = Settings(claude_fast_efforts=["low"])

    with pytest.raises(ClaudeConfigurationError, match="unsupported for configured"):
        ModelRouter(settings).route(_request())


def test_router_only_escalates_once_after_a_single_failed_validation() -> None:
    router = ModelRouter(Settings())
    request = replace(
        _request(),
        task_category="content_evaluation",
        quality="high",
        prior_validation_failures=1,
        calls_made=1,
    )

    decision = router.route(request)
    assert decision.tier == "advanced"
    assert decision.escalation_count == 1

    with pytest.raises(ClaudeConfigurationError, match="limited to one"):
        router.route(
            replace(
                _request(),
                task_category="content_evaluation",
                quality="high",
                prior_validation_failures=1,
                calls_made=2,
            )
        )
