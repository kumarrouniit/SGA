from dataclasses import replace

import pytest
from pydantic import ValidationError

from sga.config import Settings
from sga.errors import ClaudeBudgetExceededError, ClaudeConfigurationError
from sga.llm.model_registry import build_registry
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
        replace(
            _request(),
            task_category="complex_strategy",
            quality="high",
            request_cost_limit_usd=0.50,
        )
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
        request_cost_limit_usd=0.50,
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


def test_global_request_limit_is_included_in_the_effective_limit() -> None:
    settings = Settings(
        claude_request_cost_limit_usd=0.003,
        claude_audit_cost_limit_usd=0.50,
        claude_fast_request_cost_limit_usd=0.02,
    )

    decision = ModelRouter(settings).route(_request())

    assert decision.request_cost_limit_usd == 0.003


def test_router_uses_strictest_task_tier_audit_and_remaining_limit() -> None:
    settings = Settings(
        claude_request_cost_limit_usd=0.10,
        claude_audit_cost_limit_usd=0.08,
        claude_fast_request_cost_limit_usd=0.02,
    )
    decision = ModelRouter(settings).route(
        replace(_request(), request_cost_limit_usd=0.01)
    )
    assert decision.request_cost_limit_usd == 0.01

    with pytest.raises(ClaudeBudgetExceededError, match="configured budget"):
        ModelRouter(settings).route(
            replace(_request(), remaining_audit_budget_usd=0.00001)
        )


def test_high_quality_effort_is_not_downgraded_for_low_latency() -> None:
    decision = ModelRouter(Settings()).route(
        replace(
            _request(),
            task_category="content_evaluation",
            quality="high",
            latency="low",
            request_cost_limit_usd=0.50,
        )
    )

    assert decision.tier == "balanced"
    assert decision.effort == "high"


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"claude_fast_model": "claude-unknown-9"}, "not in the approved"),
        ({"claude_fast_model": "   "}, "not configured"),
        ({"claude_fast_structured_outputs": False}, "Structured output"),
        ({"claude_fast_efforts": ["low"]}, "unsupported for configured"),
    ],
)
def test_router_fails_closed_for_missing_or_unapproved_capabilities(
    settings: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ClaudeConfigurationError, match=message):
        ModelRouter(Settings.model_validate(settings)).route(_request())


def test_token_budget_exact_boundary_and_overflow() -> None:
    router = ModelRouter(Settings(claude_max_input_tokens=256))

    decision = router.route(replace(_request(), estimated_input_tokens=256))
    assert decision.max_input_tokens == 256

    with pytest.raises(ClaudeBudgetExceededError, match="input-token budget"):
        router.route(replace(_request(), estimated_input_tokens=257))


def test_configuration_rejects_nonfinite_or_unsupported_values() -> None:
    with pytest.raises(ValidationError):
        Settings(claude_fast_input_usd_per_million=float("nan"))
    with pytest.raises(ValidationError):
        Settings(claude_request_cost_limit_usd=float("inf"))
    with pytest.raises(ValidationError):
        Settings.model_validate({"claude_fast_thinking_mode": "disabled"})


def test_cache_pricing_handles_duration_and_large_prompt_modifiers() -> None:
    fast = build_registry(Settings())["fast"]

    assert fast.estimate_cost(
        0,
        0,
        cache_write_5m_tokens=1000,
        total_input_tokens=1000,
    ) == pytest.approx(0.000125)
    assert fast.estimate_cost(
        0,
        0,
        cache_write_1h_tokens=1000,
        total_input_tokens=1000,
    ) == pytest.approx(0.0002)
    assert fast.estimate_cost(
        0,
        0,
        cache_read_tokens=100_001,
        total_input_tokens=100_001,
    ) == pytest.approx(0.00500005)


def test_large_prompt_output_price_is_used_for_cost_and_reservation() -> None:
    fast = build_registry(Settings())["fast"]

    assert fast.estimate_cost(
        100_001,
        1_000,
        total_input_tokens=100_001,
    ) == pytest.approx(0.0525005)
    assert fast.maximum_cost(100_001, 1_000) == pytest.approx(0.102501)


def test_reservation_covers_the_highest_configured_input_category() -> None:
    fast = replace(
        build_registry(Settings())["fast"],
        cache_read_usd_per_million=2.0,
    )

    assert fast.maximum_cost(1_000, 0) == pytest.approx(0.002)
