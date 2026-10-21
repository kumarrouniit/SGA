from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from sga.crawler.urls import ALLOWED_HOSTS

ClaudeEffortSetting = Literal["low", "medium", "high", "max"]
ClaudeThinkingSetting = Literal["adaptive", "none"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SGA_",
        env_file=".env",
        extra="ignore",
    )

    anthropic_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ANTHROPIC_API_KEY", "SGA_ANTHROPIC_API_KEY"),
        repr=False,
    )
    report_output_root: Path | None = None
    worker_count: Literal[1] = 1
    coordination_lock_file: Path = Path("/tmp/sga-agentic-seo.lock")
    claude_fast_model: str = Field(
        default="claude-haiku-5-5", min_length=1, max_length=120
    )
    claude_balanced_model: str = Field(
        default="claude-sonnet-5-5", min_length=1, max_length=120
    )
    claude_advanced_model: str = Field(
        default="claude-opus-5-5", min_length=1, max_length=120
    )
    claude_fast_efforts: list[ClaudeEffortSetting] = Field(
        default=["low", "medium", "high", "max"]
    )
    claude_balanced_efforts: list[ClaudeEffortSetting] = Field(
        default=["low", "medium", "high", "max"]
    )
    claude_advanced_efforts: list[ClaudeEffortSetting] = Field(
        default=["low", "medium", "high", "max"]
    )
    claude_fast_thinking_mode: ClaudeThinkingSetting = Field(default="adaptive")
    claude_balanced_thinking_mode: ClaudeThinkingSetting = Field(default="adaptive")
    claude_advanced_thinking_mode: ClaudeThinkingSetting = Field(default="adaptive")
    claude_fast_context_tokens: int = Field(default=1_000_000, ge=256, le=1_000_000)
    claude_balanced_context_tokens: int = Field(default=1_000_000, ge=256, le=1_000_000)
    claude_advanced_context_tokens: int = Field(default=1_000_000, ge=256, le=1_000_000)
    claude_fast_output_limit_tokens: int = Field(default=128_000, ge=128, le=128_000)
    claude_balanced_output_limit_tokens: int = Field(
        default=128_000, ge=128, le=128_000
    )
    claude_advanced_output_limit_tokens: int = Field(
        default=128_000, ge=128, le=128_000
    )
    claude_fast_structured_outputs: bool = True
    claude_balanced_structured_outputs: bool = True
    claude_advanced_structured_outputs: bool = True
    claude_api_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    claude_max_output_tokens: int = Field(default=1024, ge=128, le=8192)
    claude_max_input_tokens: int = Field(default=32_000, ge=256, le=128_000)
    claude_max_retries: int = Field(default=2, ge=0, le=3)
    claude_request_cost_limit_usd: float = Field(default=0.10, gt=0, le=10)
    claude_audit_cost_limit_usd: float = Field(default=0.50, gt=0, le=50)
    claude_fast_request_cost_limit_usd: float = Field(default=0.02, gt=0, le=10)
    claude_balanced_request_cost_limit_usd: float = Field(default=0.10, gt=0, le=10)
    claude_advanced_request_cost_limit_usd: float = Field(default=0.50, gt=0, le=50)
    claude_fast_input_usd_per_million: float = Field(default=0.10, ge=0, le=1000)
    claude_fast_output_usd_per_million: float = Field(default=0.50, ge=0, le=1000)
    claude_fast_cache_read_usd_per_million: float = Field(default=0.01, ge=0, le=1000)
    claude_fast_cache_write_usd_per_million: float = Field(default=0.125, ge=0, le=1000)
    claude_fast_cache_write_1h_usd_per_million: float = Field(
        default=0.20, ge=0, le=1000
    )
    claude_fast_large_input_usd_per_million: float = Field(default=0.50, ge=0, le=1000)
    claude_fast_large_cache_read_usd_per_million: float = Field(
        default=0.05, ge=0, le=1000
    )
    claude_fast_large_cache_write_usd_per_million: float = Field(
        default=0.625, ge=0, le=1000
    )
    claude_fast_large_cache_write_1h_usd_per_million: float = Field(
        default=1.0, ge=0, le=1000
    )
    claude_balanced_input_usd_per_million: float = Field(default=2.0, ge=0, le=1000)
    claude_balanced_output_usd_per_million: float = Field(default=10.0, ge=0, le=1000)
    claude_balanced_cache_read_usd_per_million: float = Field(
        default=0.10, ge=0, le=1000
    )
    claude_balanced_cache_write_usd_per_million: float = Field(
        default=2.50, ge=0, le=1000
    )
    claude_balanced_cache_write_1h_usd_per_million: float = Field(
        default=4.0, ge=0, le=1000
    )
    claude_advanced_input_usd_per_million: float = Field(default=4.0, ge=0, le=1000)
    claude_advanced_output_usd_per_million: float = Field(default=20.0, ge=0, le=1000)
    claude_advanced_cache_read_usd_per_million: float = Field(
        default=0.20, ge=0, le=1000
    )
    claude_advanced_cache_write_usd_per_million: float = Field(
        default=5.0, ge=0, le=1000
    )
    claude_advanced_cache_write_1h_usd_per_million: float = Field(
        default=8.0, ge=0, le=1000
    )
    crawler_enabled: bool = False
    crawler_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    crawler_total_timeout_seconds: float = Field(default=60.0, gt=0, le=120)
    crawler_max_response_bytes: int = Field(default=1_000_000, ge=1024, le=5_000_000)
    crawler_cache_ttl_seconds: int = Field(default=60, ge=0, le=600)
    crawler_user_agent: str = Field(
        default="SGAReadOnlyCrawler/1.0 (+https://guavatrees.com/robots)",
        min_length=10,
        max_length=200,
    )
    backlink_approved_destination_hosts: list[str] = Field(
        default_factory=lambda: sorted(ALLOWED_HOSTS),
        min_length=1,
        max_length=2,
    )

    @field_validator("backlink_approved_destination_hosts")
    @classmethod
    def validate_backlink_destination_hosts(cls, value: list[str]) -> list[str]:
        normalized = sorted({host.casefold() for host in value})
        if not normalized or not set(normalized).issubset(ALLOWED_HOSTS):
            raise ValueError(
                "backlink destinations must use explicitly approved M2 Guava Trees hosts"
            )
        return normalized

    @field_validator(
        "claude_fast_efforts", "claude_balanced_efforts", "claude_advanced_efforts"
    )
    @classmethod
    def validate_claude_efforts(
        cls,
        value: list[ClaudeEffortSetting],
    ) -> list[ClaudeEffortSetting]:
        if not value:
            raise ValueError("Claude effort settings must use supported effort names")
        return sorted(set(value))

    @field_validator(
        "claude_fast_thinking_mode",
        "claude_balanced_thinking_mode",
        "claude_advanced_thinking_mode",
    )
    @classmethod
    def validate_thinking_mode(
        cls, value: ClaudeThinkingSetting
    ) -> ClaudeThinkingSetting:
        return value

    @field_validator(
        "claude_request_cost_limit_usd",
        "claude_audit_cost_limit_usd",
        "claude_fast_request_cost_limit_usd",
        "claude_balanced_request_cost_limit_usd",
        "claude_advanced_request_cost_limit_usd",
        "claude_fast_input_usd_per_million",
        "claude_fast_output_usd_per_million",
        "claude_fast_cache_read_usd_per_million",
        "claude_fast_cache_write_usd_per_million",
        "claude_fast_cache_write_1h_usd_per_million",
        "claude_fast_large_input_usd_per_million",
        "claude_fast_large_cache_read_usd_per_million",
        "claude_fast_large_cache_write_usd_per_million",
        "claude_fast_large_cache_write_1h_usd_per_million",
        "claude_balanced_input_usd_per_million",
        "claude_balanced_output_usd_per_million",
        "claude_balanced_cache_read_usd_per_million",
        "claude_balanced_cache_write_usd_per_million",
        "claude_balanced_cache_write_1h_usd_per_million",
        "claude_advanced_input_usd_per_million",
        "claude_advanced_output_usd_per_million",
        "claude_advanced_cache_read_usd_per_million",
        "claude_advanced_cache_write_usd_per_million",
        "claude_advanced_cache_write_1h_usd_per_million",
    )
    @classmethod
    def validate_finite_claude_costs(cls, value: float) -> float:
        if not isfinite(value):
            raise ValueError("Claude prices and cost limits must be finite")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
