from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ModelTier = Literal["fast", "balanced", "advanced"]
ReasoningEffort = Literal["low", "medium", "high", "max"]
ThinkingMode = Literal["adaptive", "none"]
TaskCategory = Literal[
    "simple_classification",
    "keyword_intent",
    "content_evaluation",
    "complex_strategy",
]


class RoutingDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_category: TaskCategory
    tier: ModelTier
    model_id: str = Field(min_length=1, max_length=120)
    effort: ReasoningEffort
    thinking_mode: ThinkingMode
    max_input_tokens: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)
    estimated_cost_usd: float = Field(ge=0)
    request_cost_limit_usd: float = Field(gt=0)
    explanation: str = Field(min_length=1, max_length=500)
    escalation_count: int = Field(ge=0, le=1)
    task_cost_limit_usd: float | None = Field(default=None, gt=0)


@dataclass(frozen=True, slots=True)
class RouteRequest:
    task_category: TaskCategory
    evidence_chars: int
    quality: Literal["routine", "normal", "high"]
    latency: Literal["relaxed", "standard", "low"]
    token_budget: int
    request_cost_limit_usd: float
    prior_validation_failures: int = 0
    calls_made: int = 0
    estimated_input_tokens: int | None = None
    remaining_audit_budget_usd: float | None = None
    current_tier: ModelTier | None = None


class ClaudeUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)
    cache_creation_input_tokens: int = Field(default=0, ge=0)
    cache_creation_5m_input_tokens: int = Field(default=0, ge=0)
    cache_creation_1h_input_tokens: int = Field(default=0, ge=0)


class ClaudeTelemetry(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    effort: ReasoningEffort
    task_category: TaskCategory
    latency_ms: float = Field(ge=0)
    usage: ClaudeUsage
    estimated_cost_usd: float = Field(ge=0)
    retry_count: int = Field(ge=0)
    validation_succeeded: bool
    error_category: str | None = None
    escalation_count: int = Field(default=0, ge=0, le=1)


@dataclass(frozen=True, slots=True)
class ClaudeCompletion:
    text: str
    telemetry: ClaudeTelemetry
