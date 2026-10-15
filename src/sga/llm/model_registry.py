
from dataclasses import dataclass
from math import isfinite

from sga.config import Settings
from sga.llm.schemas import (
    ModelTier,
    ReasoningEffort,
    ThinkingMode,
)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Configuration and pricing for a Claude model tier."""

    tier: ModelTier
    model_id: str
    supported_efforts: frozenset[ReasoningEffort]
    thinking_modes: frozenset[ThinkingMode]
    context_tokens: int
    output_tokens: int

    input_usd_per_million: float
    output_usd_per_million: float
    cache_read_usd_per_million: float
    cache_write_usd_per_million: float

    maximum_request_cost_usd: float
    default_tasks: frozenset[str]
    structured_outputs: bool
    configured: bool

    def __post_init__(self) -> None:
        """Validate basic model configuration and pricing."""

        prices = (
            self.input_usd_per_million,
            self.output_usd_per_million,
            self.cache_read_usd_per_million,
            self.cache_write_usd_per_million,
            self.maximum_request_cost_usd,
        )

        if any(
            not isfinite(price) or price < 0
            for price in prices
        ):
            raise ValueError(
                "Model prices and cost limits must be "
                "finite, non-negative values."
            )

        if self.context_tokens <= 0:
            raise ValueError(
                "Model context_tokens must be positive."
            )

        if self.output_tokens <= 0:
            raise ValueError(
                "Model output_tokens must be positive."
            )

        if self.output_tokens > self.context_tokens:
            raise ValueError(
                "Output token limit cannot exceed "
                "the configured context window."
            )

        if self.configured and not self.model_id.strip():
            raise ValueError(
                "A configured model requires a model ID."
            )

        if not self.supported_efforts:
            raise ValueError(
                "At least one reasoning effort must be configured."
            )

        if not self.thinking_modes:
            raise ValueError(
                "At least one thinking mode must be configured."
            )

    def estimate_cost(
        self,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> float:
        """
        Estimate Claude API usage cost in USD.

        input_tokens represents UNCACHED input tokens
        as reported by Anthropic's Messages API.

        Cache reads and cache writes are separate
        usage categories and must not be subtracted
        again from input_tokens.
        """

        token_counts = (
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
        )

        if any(
            not isinstance(count, int)
            or isinstance(count, bool)
            or count < 0
            for count in token_counts
        ):
            raise ValueError(
                "Token counts must be non-negative integers."
            )

        cost = (
            input_tokens * self.input_usd_per_million
            + output_tokens * self.output_usd_per_million
            + cache_read_tokens
            * self.cache_read_usd_per_million
            + cache_write_tokens
            * self.cache_write_usd_per_million
        ) / 1_000_000

        return cost


def build_registry(
    settings: Settings,
) -> dict[ModelTier, ModelSpec]:
    """
    Build the SGA Claude model registry.

    Model IDs, effort settings, thinking modes,
    token limits and pricing come from Settings.

    This function does not make network requests
    and does not verify provider-side availability.
    """

    tier_settings = {
        "fast": {
            "model_id": settings.claude_fast_model,
            "efforts": settings.claude_fast_efforts,
            "thinking_mode": settings.claude_fast_thinking_mode,
            "context_tokens": settings.claude_fast_context_tokens,
            "output_tokens": (
                settings.claude_fast_output_limit_tokens
            ),
            "structured_outputs": (
                settings.claude_fast_structured_outputs
            ),
            "input_price": (
                settings.claude_fast_input_usd_per_million
            ),
            "output_price": (
                settings.claude_fast_output_usd_per_million
            ),
            "cache_read_price": (
                settings.claude_fast_cache_read_usd_per_million
            ),
            "cache_write_price": (
                settings.claude_fast_cache_write_usd_per_million
            ),
            "max_cost": (
                settings.claude_fast_request_cost_limit_usd
            ),
            "default_tasks": frozenset(
                {
                    "simple_classification",
                    "keyword_intent",
                }
            ),
        },
        "balanced": {
            "model_id": settings.claude_balanced_model,
            "efforts": settings.claude_balanced_efforts,
            "thinking_mode": (
                settings.claude_balanced_thinking_mode
            ),
            "context_tokens": (
                settings.claude_balanced_context_tokens
            ),
            "output_tokens": (
                settings.claude_balanced_output_limit_tokens
            ),
            "structured_outputs": (
                settings.claude_balanced_structured_outputs
            ),
            "input_price": (
                settings.claude_balanced_input_usd_per_million
            ),
            "output_price": (
                settings.claude_balanced_output_usd_per_million
            ),
            "cache_read_price": (
                settings.claude_balanced_cache_read_usd_per_million
            ),
            "cache_write_price": (
                settings.claude_balanced_cache_write_usd_per_million
            ),
            "max_cost": (
                settings.claude_balanced_request_cost_limit_usd
            ),
            "default_tasks": frozenset(
                {
                    "content_evaluation",
                }
            ),
        },
        "advanced": {
            "model_id": settings.claude_advanced_model,
            "efforts": settings.claude_advanced_efforts,
            "thinking_mode": (
                settings.claude_advanced_thinking_mode
            ),
            "context_tokens": (
                settings.claude_advanced_context_tokens
            ),
            "output_tokens": (
                settings.claude_advanced_output_limit_tokens
            ),
            "structured_outputs": (
                settings.claude_advanced_structured_outputs
            ),
            "input_price": (
                settings.claude_advanced_input_usd_per_million
            ),
            "output_price": (
                settings.claude_advanced_output_usd_per_million
            ),
            "cache_read_price": (
                settings.claude_advanced_cache_read_usd_per_million
            ),
            "cache_write_price": (
                settings.claude_advanced_cache_write_usd_per_million
            ),
            "max_cost": (
                settings.claude_advanced_request_cost_limit_usd
            ),
            "default_tasks": frozenset(
                {
                    "complex_strategy",
                }
            ),
        },
    }

    registry: dict[ModelTier, ModelSpec] = {}

    for tier in ("fast", "balanced", "advanced"):
        config = tier_settings[tier]

        model_id = str(config["model_id"]).strip()

        registry[tier] = ModelSpec(
            tier=tier,
            model_id=model_id,
            supported_efforts=frozenset(
                config["efforts"]
            ),
            thinking_modes=frozenset(
                {config["thinking_mode"]}
            ),
            context_tokens=config["context_tokens"],
            output_tokens=config["output_tokens"],
            input_usd_per_million=config["input_price"],
            output_usd_per_million=config["output_price"],
            cache_read_usd_per_million=(
                config["cache_read_price"]
            ),
            cache_write_usd_per_million=(
                config["cache_write_price"]
            ),
            maximum_request_cost_usd=config["max_cost"],
            default_tasks=config["default_tasks"],
            structured_outputs=config["structured_outputs"],
            configured=bool(model_id),
        )

    return registry
