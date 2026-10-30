from math import isfinite

from sga.config import Settings
from sga.errors import ClaudeBudgetExceededError, ClaudeConfigurationError
from sga.llm.model_registry import (
    CAPABILITY_REGISTRY_VERSION,
    ModelSpec,
    build_registry,
)
from sga.llm.schemas import ModelTier, ReasoningEffort, RouteRequest, RoutingDecision

TIER_ORDER: tuple[ModelTier, ...] = ("fast", "balanced", "advanced")


class ModelRouter:
    """Select an approved Claude tier without making a model-selection call."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.registry = build_registry(settings)

    def route(self, request: RouteRequest) -> RoutingDecision:
        if request.prior_validation_failures:
            tier = self._escalation_tier(request)
        else:
            tier = self._initial_tier(request)
        spec = self.registry[tier]
        if not spec.configured:
            raise ClaudeConfigurationError(
                f"The {tier} Claude model tier is not configured"
            )
        if not spec.approved:
            raise ClaudeConfigurationError(
                f"Claude model {spec.model_id!r} is not in the approved "
                f"{CAPABILITY_REGISTRY_VERSION} registry"
            )
        effort = self._effort(request, tier)
        if effort not in spec.supported_efforts:
            raise ClaudeConfigurationError(
                f"Effort {effort!r} is unsupported for configured {tier} model"
            )
        thinking_mode = next(iter(spec.thinking_modes))
        if not spec.structured_outputs:
            raise ClaudeConfigurationError(
                f"Structured output is unsupported for configured {tier} model"
            )
        output_tokens = min(
            request.token_budget,
            self.settings.claude_max_output_tokens,
            spec.output_tokens,
        )
        if output_tokens < 1:
            raise ClaudeBudgetExceededError("No Claude output-token budget remains")
        estimated_input = request.estimated_input_tokens
        if estimated_input is None:
            if request.evidence_chars < 0:
                raise ClaudeBudgetExceededError("Invalid Claude input-size estimate")
            estimated_input = request.evidence_chars * 4 + 512
        if (
            not isinstance(estimated_input, int)
            or isinstance(estimated_input, bool)
            or estimated_input < 1
        ):
            raise ClaudeBudgetExceededError("Invalid Claude input-token bound")
        if estimated_input > self.settings.claude_max_input_tokens:
            raise ClaudeBudgetExceededError(
                "Estimated request tokens exceed the configured input-token budget"
            )

        if estimated_input + output_tokens > spec.context_tokens:
            raise ClaudeBudgetExceededError(
                "Estimated request tokens exceed the configured model context"
            )
        estimated_cost = spec.maximum_cost(estimated_input, output_tokens)
        if not isfinite(estimated_cost):
            raise ClaudeBudgetExceededError(
                "Unable to establish a finite Claude cost bound"
            )
        request_limits = [
            request.request_cost_limit_usd,
            self.settings.claude_request_cost_limit_usd,
            spec.maximum_request_cost_usd,
            self.settings.claude_audit_cost_limit_usd,
        ]
        if request.remaining_audit_budget_usd is not None:
            request_limits.append(request.remaining_audit_budget_usd)
        if any(not isfinite(limit) or limit <= 0 for limit in request_limits):
            raise ClaudeBudgetExceededError(
                "Invalid Claude request or audit cost budget"
            )
        cost_limit = min(
            *request_limits,
        )
        if estimated_cost > cost_limit:
            raise ClaudeBudgetExceededError(
                "Estimated Claude request cost exceeds the configured budget"
            )
        return RoutingDecision(
            task_category=request.task_category,
            tier=tier,
            model_id=spec.model_id,
            effort=effort,
            thinking_mode=thinking_mode,
            max_input_tokens=estimated_input,
            max_output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            request_cost_limit_usd=cost_limit,
            task_cost_limit_usd=request.request_cost_limit_usd,
            explanation=self._explanation(request, tier, effort, estimated_input),
            escalation_count=1 if request.prior_validation_failures else 0,
        )

    def _initial_tier(self, request: RouteRequest) -> ModelTier:
        if request.task_category in {"simple_classification", "keyword_intent"}:
            return "fast"
        if request.task_category == "complex_strategy" or (
            request.quality == "high" and request.evidence_chars > 12_000
        ):
            return "advanced"
        if request.latency == "low" and request.quality == "routine":
            return "fast"
        return "balanced"

    def _escalation_tier(self, request: RouteRequest) -> ModelTier:
        if request.prior_validation_failures != 1 or request.calls_made != 1:
            raise ClaudeConfigurationError(
                "Model escalation is limited to one validation failure after one call"
            )
        if request.quality != "high":
            raise ClaudeConfigurationError(
                "Validation escalation requires a high-quality task"
            )
        current = request.current_tier or self._initial_tier(request)
        next_index = TIER_ORDER.index(current) + 1
        if next_index >= len(TIER_ORDER):
            raise ClaudeConfigurationError("No approved Claude escalation tier remains")
        return TIER_ORDER[next_index]

    def _effort(self, request: RouteRequest, tier: ModelTier) -> ReasoningEffort:
        if request.quality == "routine":
            return "low"
        if request.quality == "high":
            return "high"
        if request.latency == "low":
            return "low"
        return "medium"

    @staticmethod
    def _explanation(
        request: RouteRequest,
        tier: ModelTier,
        effort: ReasoningEffort,
        input_tokens: int,
    ) -> str:
        return (
            f"{request.task_category}; tier={tier}; quality={request.quality}; "
            f"latency={request.latency}; estimated_input_tokens={input_tokens}; "
            f"effort={effort}; calls_made={request.calls_made}; "
            f"validation_failures={request.prior_validation_failures}"
        )


def get_model_spec(settings: Settings, tier: ModelTier) -> ModelSpec:
    return build_registry(settings)[tier]
