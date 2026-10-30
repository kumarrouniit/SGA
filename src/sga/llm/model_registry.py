from dataclasses import dataclass
from math import isfinite

from sga.config import ClaudeEffortSetting, ClaudeThinkingSetting, Settings
from sga.llm.schemas import ModelTier, ReasoningEffort, ThinkingMode

CAPABILITY_REGISTRY_VERSION = "anthropic-models-2026-10-15"
PROMPT_CACHE_PRICING_VERSION = "anthropic-pricing-2026-10-15"
_CURRENT_EFFORTS: frozenset[ReasoningEffort] = frozenset(
    {"low", "medium", "high", "max"}
)


@dataclass(frozen=True, slots=True)
class ModelCapability:
    context_tokens: int
    output_tokens: int
    efforts: frozenset[ReasoningEffort]
    thinking_modes: frozenset[ThinkingMode]
    structured_outputs: bool


@dataclass(frozen=True, slots=True)
class _TierConfig:
    model_id: str
    efforts: tuple[ClaudeEffortSetting, ...]
    thinking_mode: ClaudeThinkingSetting
    context_tokens: int
    output_tokens: int
    structured_outputs: bool
    input_price: float
    output_price: float
    cache_read_price: float
    cache_write_price: float
    cache_write_1h_price: float
    maximum_cost: float
    default_tasks: frozenset[str]
    large_input_price: float
    large_output_price: float
    large_cache_read_price: float
    large_cache_write_price: float
    large_cache_write_1h_price: float


# Verified against Anthropic's model, effort, thinking, and structured-output
# documentation on 2026-10-15. Unknown IDs deliberately have no capabilities.
APPROVED_MODEL_CAPABILITIES: dict[str, ModelCapability] = {
    "claude-haiku-5-5": ModelCapability(
        context_tokens=1_000_000,
        output_tokens=128_000,
        efforts=_CURRENT_EFFORTS,
        thinking_modes=frozenset({"adaptive", "none"}),
        structured_outputs=True,
    ),
    "claude-sonnet-5-5": ModelCapability(
        context_tokens=1_000_000,
        output_tokens=128_000,
        efforts=_CURRENT_EFFORTS,
        thinking_modes=frozenset({"adaptive", "none"}),
        structured_outputs=True,
    ),
    "claude-opus-5-5": ModelCapability(
        context_tokens=1_000_000,
        output_tokens=128_000,
        efforts=_CURRENT_EFFORTS,
        thinking_modes=frozenset({"adaptive", "none"}),
        structured_outputs=True,
    ),
}


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Approved provider capabilities and operator pricing for one tier."""

    tier: ModelTier
    model_id: str
    supported_efforts: frozenset[ReasoningEffort]
    thinking_modes: frozenset[ThinkingMode]
    context_tokens: int
    output_tokens: int
    input_usd_per_million: float
    output_usd_per_million: float
    large_output_usd_per_million: float
    cache_read_usd_per_million: float
    cache_write_usd_per_million: float
    cache_write_1h_usd_per_million: float
    large_input_usd_per_million: float
    large_cache_read_usd_per_million: float
    large_cache_write_usd_per_million: float
    large_cache_write_1h_usd_per_million: float
    large_prompt_threshold_tokens: int
    maximum_request_cost_usd: float
    default_tasks: frozenset[str]
    structured_outputs: bool
    configured: bool
    approved: bool

    def __post_init__(self) -> None:
        prices = (
            self.input_usd_per_million,
            self.output_usd_per_million,
            self.large_output_usd_per_million,
            self.cache_read_usd_per_million,
            self.cache_write_usd_per_million,
            self.cache_write_1h_usd_per_million,
            self.large_input_usd_per_million,
            self.large_cache_read_usd_per_million,
            self.large_cache_write_usd_per_million,
            self.large_cache_write_1h_usd_per_million,
            self.maximum_request_cost_usd,
        )
        if any(not isfinite(price) or price < 0 for price in prices):
            raise ValueError(
                "Model prices and cost limits must be finite and non-negative"
            )
        if self.context_tokens <= 0 or self.output_tokens <= 0:
            raise ValueError("Model context and output limits must be positive")
        if self.output_tokens > self.context_tokens:
            raise ValueError(
                "Output token limit cannot exceed the configured context window"
            )
        if not self.supported_efforts or not self.thinking_modes:
            raise ValueError(
                "At least one supported effort and thinking mode is required"
            )

    def estimate_cost(
        self,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_5m_tokens: int = 0,
        cache_write_1h_tokens: int = 0,
        *,
        total_input_tokens: int | None = None,
    ) -> float:
        counts = (
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_5m_tokens,
            cache_write_1h_tokens,
        )
        if any(
            not isinstance(count, int) or isinstance(count, bool) or count < 0
            for count in counts
        ):
            raise ValueError("Token counts must be non-negative integers")
        total = (
            input_tokens
            + cache_read_tokens
            + cache_write_5m_tokens
            + cache_write_1h_tokens
            if total_input_tokens is None
            else total_input_tokens
        )
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise ValueError("Total input tokens must be a non-negative integer")
        large_prompt = total > self.large_prompt_threshold_tokens
        input_price = (
            self.large_input_usd_per_million
            if large_prompt
            else self.input_usd_per_million
        )
        cache_read_price = (
            self.large_cache_read_usd_per_million
            if large_prompt
            else self.cache_read_usd_per_million
        )
        cache_write_5m_price = (
            self.large_cache_write_usd_per_million
            if large_prompt
            else self.cache_write_usd_per_million
        )
        cache_write_1h_price = (
            self.large_cache_write_1h_usd_per_million
            if large_prompt
            else self.cache_write_1h_usd_per_million
        )
        output_price = (
            self.large_output_usd_per_million
            if large_prompt
            else self.output_usd_per_million
        )
        cost = (
            input_tokens * input_price
            + output_tokens * output_price
            + cache_read_tokens * cache_read_price
            + cache_write_5m_tokens * cache_write_5m_price
            + cache_write_1h_tokens * cache_write_1h_price
        ) / 1_000_000
        if not isfinite(cost):
            raise ValueError("Estimated Claude cost is not finite")
        return cost

    def maximum_cost(self, input_tokens: int, output_tokens: int) -> float:
        if any(
            not isinstance(count, int) or isinstance(count, bool) or count < 0
            for count in (input_tokens, output_tokens)
        ):
            raise ValueError("Token counts must be non-negative integers")
        large_prompt = input_tokens > self.large_prompt_threshold_tokens
        prices = (
            (
                self.large_input_usd_per_million,
                self.large_cache_read_usd_per_million,
                self.large_cache_write_usd_per_million,
                self.large_cache_write_1h_usd_per_million,
            )
            if large_prompt
            else (
                self.input_usd_per_million,
                self.cache_read_usd_per_million,
                self.cache_write_usd_per_million,
                self.cache_write_1h_usd_per_million,
            )
        )
        output_price = (
            self.large_output_usd_per_million
            if large_prompt
            else self.output_usd_per_million
        )
        return (input_tokens * max(prices) + output_tokens * output_price) / 1_000_000


def build_registry(settings: Settings) -> dict[ModelTier, ModelSpec]:
    tier_settings: dict[ModelTier, _TierConfig] = {
        "fast": _TierConfig(
            settings.claude_fast_model,
            tuple(settings.claude_fast_efforts),
            settings.claude_fast_thinking_mode,
            settings.claude_fast_context_tokens,
            settings.claude_fast_output_limit_tokens,
            settings.claude_fast_structured_outputs,
            settings.claude_fast_input_usd_per_million,
            settings.claude_fast_output_usd_per_million,
            settings.claude_fast_cache_read_usd_per_million,
            settings.claude_fast_cache_write_usd_per_million,
            settings.claude_fast_cache_write_1h_usd_per_million,
            settings.claude_fast_request_cost_limit_usd,
            frozenset({"simple_classification", "keyword_intent"}),
            settings.claude_fast_large_input_usd_per_million,
            settings.claude_fast_large_output_usd_per_million,
            settings.claude_fast_large_cache_read_usd_per_million,
            settings.claude_fast_large_cache_write_usd_per_million,
            settings.claude_fast_large_cache_write_1h_usd_per_million,
        ),
        "balanced": _TierConfig(
            settings.claude_balanced_model,
            tuple(settings.claude_balanced_efforts),
            settings.claude_balanced_thinking_mode,
            settings.claude_balanced_context_tokens,
            settings.claude_balanced_output_limit_tokens,
            settings.claude_balanced_structured_outputs,
            settings.claude_balanced_input_usd_per_million,
            settings.claude_balanced_output_usd_per_million,
            settings.claude_balanced_cache_read_usd_per_million,
            settings.claude_balanced_cache_write_usd_per_million,
            settings.claude_balanced_cache_write_1h_usd_per_million,
            settings.claude_balanced_request_cost_limit_usd,
            frozenset({"content_evaluation"}),
            settings.claude_balanced_input_usd_per_million,
            settings.claude_balanced_output_usd_per_million,
            settings.claude_balanced_cache_read_usd_per_million,
            settings.claude_balanced_cache_write_usd_per_million,
            settings.claude_balanced_cache_write_1h_usd_per_million,
        ),
        "advanced": _TierConfig(
            settings.claude_advanced_model,
            tuple(settings.claude_advanced_efforts),
            settings.claude_advanced_thinking_mode,
            settings.claude_advanced_context_tokens,
            settings.claude_advanced_output_limit_tokens,
            settings.claude_advanced_structured_outputs,
            settings.claude_advanced_input_usd_per_million,
            settings.claude_advanced_output_usd_per_million,
            settings.claude_advanced_cache_read_usd_per_million,
            settings.claude_advanced_cache_write_usd_per_million,
            settings.claude_advanced_cache_write_1h_usd_per_million,
            settings.claude_advanced_request_cost_limit_usd,
            frozenset({"complex_strategy"}),
            settings.claude_advanced_input_usd_per_million,
            settings.claude_advanced_output_usd_per_million,
            settings.claude_advanced_cache_read_usd_per_million,
            settings.claude_advanced_cache_write_usd_per_million,
            settings.claude_advanced_cache_write_1h_usd_per_million,
        ),
    }
    specs: dict[ModelTier, ModelSpec] = {}
    for tier, config in tier_settings.items():
        model_id = config.model_id.strip()
        capability = APPROVED_MODEL_CAPABILITIES.get(model_id)
        approved = capability is not None
        supported_efforts: frozenset[ReasoningEffort]
        thinking_modes: frozenset[ThinkingMode]
        if capability is None:
            supported_efforts = frozenset(config.efforts)
            thinking_modes = frozenset((config.thinking_mode,))
            registered_context = config.context_tokens
            registered_output = config.output_tokens
            registered_structured = False
        else:
            if (
                config.context_tokens > capability.context_tokens
                or config.output_tokens > capability.output_tokens
            ):
                raise ValueError(
                    f"Configured limits exceed approved capabilities for {model_id}"
                )
            requested_efforts = frozenset(config.efforts)
            if not requested_efforts.issubset(capability.efforts):
                raise ValueError(f"Configured effort is unsupported for {model_id}")
            thinking_mode = config.thinking_mode
            if thinking_mode not in capability.thinking_modes:
                raise ValueError(
                    f"Configured thinking mode is unsupported for {model_id}"
                )
            registered_context = config.context_tokens
            registered_output = config.output_tokens
            registered_structured = (
                config.structured_outputs and capability.structured_outputs
            )
            supported_efforts = requested_efforts
            thinking_modes = frozenset({thinking_mode})
        specs[tier] = ModelSpec(
            tier=tier,
            model_id=model_id,
            supported_efforts=supported_efforts,
            thinking_modes=thinking_modes,
            context_tokens=registered_context,
            output_tokens=registered_output,
            input_usd_per_million=config.input_price,
            output_usd_per_million=config.output_price,
            large_output_usd_per_million=config.large_output_price,
            cache_read_usd_per_million=config.cache_read_price,
            cache_write_usd_per_million=config.cache_write_price,
            cache_write_1h_usd_per_million=config.cache_write_1h_price,
            large_input_usd_per_million=config.large_input_price,
            large_cache_read_usd_per_million=config.large_cache_read_price,
            large_cache_write_usd_per_million=config.large_cache_write_price,
            large_cache_write_1h_usd_per_million=config.large_cache_write_1h_price,
            large_prompt_threshold_tokens=100_000,
            maximum_request_cost_usd=config.maximum_cost,
            default_tasks=config.default_tasks,
            structured_outputs=registered_structured,
            configured=bool(model_id),
            approved=approved,
        )
    return specs
