from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import (
    AliasChoices,
    Field,
    PrivateAttr,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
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
    dataforseo_login: SecretStr | None = Field(default=None, repr=False)
    dataforseo_password: SecretStr | None = Field(default=None, repr=False)
    dataforseo_paid_requests_enabled: bool = False
    dataforseo_location_code: int | None = Field(default=None, ge=1)
    dataforseo_location_codes: list[int] = Field(default_factory=list, max_length=4)
    dataforseo_markets_by_host: dict[str, list[int]] = Field(default_factory=dict)

    @field_validator("dataforseo_location_codes")
    @classmethod
    def validate_search_markets(cls, value):
        if any(code < 1 for code in value) or len(set(value)) != len(value):
            raise ValueError("Search locations must be unique positive codes")
        return value

    @field_validator("dataforseo_markets_by_host")
    @classmethod
    def validate_host_markets(cls, value):
        for codes in value.values():
            if not 1 <= len(codes) <= 50:
                raise ValueError("Configure between one and 50 markets per host")
            cls.validate_search_markets(codes)
        return value

    def dataforseo_markets_for_url(self, url: str) -> list[int]:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        return self.dataforseo_markets_by_host.get(host, self.dataforseo_location_codes)

    lighthouse_node: Path | None = None
    lighthouse_cli: Path | None = None
    lighthouse_chrome: Path | None = None
    lighthouse_diagnostics_root: Path = Path.home() / ".local/state/sga/lighthouse"

    search_console_grants_file: Path | None = Field(
        default=None, exclude=True, repr=False
    )
    _search_console_connections: dict = PrivateAttr(default_factory=dict)
    search_console_access_token: SecretStr | None = Field(
        default=None, repr=False, exclude=True
    )
    search_console_inspection_limit: int = Field(default=3, ge=0, le=20)
    search_console_inspection_properties: dict[str, str] = Field(default_factory=dict)
    pagespeed_api_key: SecretStr | None = Field(default=None, repr=False)

    database_url: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SGA_DATABASE_URL", "DATABASE_URL"),
        repr=False,
    )
    migration_database_url: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "SGA_MIGRATION_DATABASE_URL", "migration_database_url"
        ),
        repr=False,
    )
    database_pool_size: int = Field(default=5, ge=1, le=20)
    database_max_overflow: int = Field(default=2, ge=0, le=20)
    database_pool_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)
    database_statement_timeout_ms: int = Field(default=15_000, ge=100, le=120_000)
    auth_session_lifetime_minutes: int = Field(default=480, ge=5, le=1440)
    auth_cookie_secure: bool = True
    auth_allow_insecure_dev: bool = False
    auth_allowed_hosts: list[str] = Field(
        default=["127.0.0.1:8000", "localhost:8000"], min_length=1, max_length=16
    )
    auth_allowed_origins: list[str] = Field(
        default=[
            "https://127.0.0.1:8000",
            "https://localhost:8000",
        ],
        min_length=1,
        max_length=16,
    )
    auth_password_min_length: int = Field(default=14, ge=12, le=64)
    auth_hash_concurrency: int = Field(default=2, ge=1, le=8)
    auth_login_window_seconds: int = Field(default=900, ge=60, le=3600)
    auth_login_max_attempts: int = Field(default=10, ge=3, le=30)
    auth_login_max_failures: int = Field(default=5, ge=3, le=10)
    auth_login_lockout_seconds: int = Field(default=900, ge=60, le=3600)
    auth_global_login_window_seconds: int = Field(default=60, ge=10, le=600)
    auth_global_login_max_attempts: int = Field(default=120, ge=10, le=1000)
    report_output_root: Path | None = None
    keyword_worker_lima_instance: str | None = Field(
        default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"
    )
    keyword_worker_lima_executable: str = "/usr/local/bin/limactl"
    keyword_worker_lima_python: str | None = None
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
    claude_fast_large_output_usd_per_million: float = Field(default=2.50, ge=0, le=1000)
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
    seo_content_max_chars: int = Field(default=160_000, ge=256, le=1_000_000)
    seo_content_max_blocks: int = Field(default=1200, ge=1, le=4096)
    seo_content_chunk_chars: int = Field(default=2000, ge=64, le=8000)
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
        max_length=len(ALLOWED_HOSTS),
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

    @field_validator("auth_allowed_hosts")
    @classmethod
    def validate_auth_allowed_hosts(cls, value: list[str]) -> list[str]:
        normalized = sorted({host.strip().casefold() for host in value})
        if not normalized or any(
            not host or "/" in host or "*" in host or "@" in host for host in normalized
        ):
            raise ValueError("auth allowed hosts must be exact host[:port] values")
        return normalized

    @field_validator("auth_allowed_origins")
    @classmethod
    def validate_auth_allowed_origins(cls, value: list[str]) -> list[str]:
        normalized = sorted({origin.rstrip("/") for origin in value})
        if not normalized:
            raise ValueError("at least one exact browser origin must be configured")
        for origin in normalized:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
                or "*" in origin
            ):
                raise ValueError("auth origins must be exact HTTP(S) origins")
        return normalized

    @model_validator(mode="after")
    def validate_auth_cookie_transport(self) -> "Settings":
        has_http_origin = any(
            urlsplit(origin).scheme == "http" for origin in self.auth_allowed_origins
        )
        if not self.auth_cookie_secure and not self.auth_allow_insecure_dev:
            raise ValueError(
                "insecure auth cookies require SGA_AUTH_ALLOW_INSECURE_DEV=true"
            )
        if has_http_origin and not (
            self.auth_allow_insecure_dev and not self.auth_cookie_secure
        ):
            raise ValueError(
                "HTTP auth origins require the explicit insecure-development settings"
            )
        return self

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
        "claude_fast_large_output_usd_per_million",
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

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def validate_database_url(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        setting_name = (
            "SGA_MIGRATION_DATABASE_URL"
            if info.field_name == "migration_database_url"
            else "SGA_DATABASE_URL"
        )
        if value is None:
            return value
        try:
            parsed = urlsplit(value.get_secret_value())
            hostname = parsed.hostname
            port = parsed.port
            database = parsed.path.removeprefix("/")
            decoded_database = unquote(database)
            query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        except ValueError as exc:
            raise ValueError(
                f"{setting_name} must be a valid local PostgreSQL URL"
            ) from exc

        if (
            parsed.scheme != "postgresql+psycopg"
            or not database
            or "/" in decoded_database
            or not parsed.username
            or parsed.fragment
        ):
            raise ValueError(
                f"{setting_name} must use postgresql+psycopg and include a user and database"
            )
        if {"hostaddr", "service", "servicefile", "options"} & query.keys():
            raise ValueError(
                f"{setting_name} contains a connection override that is not permitted"
            )
        if port is not None and not 1 <= port <= 65535:
            raise ValueError(f"{setting_name} contains an invalid port")

        socket_host = query.get("host")
        if hostname is not None and socket_host is not None:
            raise ValueError(f"{setting_name} has conflicting host settings")
        host = hostname or socket_host
        if not host:
            raise ValueError(
                f"{setting_name} must explicitly select a local host or socket"
            )
        if host.startswith("/"):
            if hostname is not None:
                raise ValueError(f"{setting_name} has conflicting host settings")
        elif host.casefold() not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError(f"{setting_name} must point to a local PostgreSQL host")
        return value


def get_migration_database_url(settings: Settings) -> SecretStr | None:
    """Prefer the migration-only URL, preserving legacy configuration fallback."""
    return settings.migration_database_url or settings.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
