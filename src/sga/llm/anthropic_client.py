import asyncio
import json
import logging
import random
import time
from typing import Protocol, cast

import anthropic
from pydantic import BaseModel, ValidationError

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
from sga.llm.model_registry import build_registry
from sga.llm.schemas import (
    ClaudeCompletion,
    ClaudeTelemetry,
    ClaudeUsage,
    RoutingDecision,
)

logger = logging.getLogger(__name__)


class MessagesEndpoint(Protocol):
    async def create(self, **kwargs: object) -> object: ...


class AsyncClientProtocol(Protocol):
    @property
    def messages(self) -> MessagesEndpoint: ...


class ClaudeJsonClient(Protocol):
    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
    ) -> ClaudeCompletion: ...


class AnthropicClaudeClient:
    """Bounded async adapter for Anthropic's Messages API."""

    def __init__(
        self,
        settings: Settings,
        client: AsyncClientProtocol | None = None,
    ) -> None:
        self.settings = settings
        self._client = client

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
    ) -> ClaudeCompletion:
        client = self._get_client()
        schema = response_schema.model_json_schema()
        request = {
            "model": decision.model_id,
            "max_tokens": decision.max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "format": {"type": "json_schema", "schema": schema},
                "effort": decision.effort,
            },
        }
        if decision.thinking_mode == "adaptive":
            request["thinking"] = {"type": "adaptive"}
        retries = 0
        started = time.perf_counter()
        while True:
            try:
                response = await asyncio.wait_for(
                    client.messages.create(**request),
                    timeout=self.settings.claude_api_timeout_seconds,
                )
                break
            except asyncio.CancelledError:
                logger.info(
                    "claude_request_cancelled",
                    extra={
                        "event": "claude_request_cancelled",
                        "model": decision.model_id,
                        "task_category": decision.task_category,
                    },
                )
                raise
            except (TimeoutError, anthropic.APITimeoutError) as exc:
                self._log_failure(decision, retries, "timeout", started)
                raise ClaudeTimeoutError from exc
            except anthropic.AuthenticationError as exc:
                self._log_failure(decision, retries, "authentication", started)
                raise ClaudeAuthenticationError from exc
            except anthropic.RateLimitError as exc:
                if retries < self.settings.claude_max_retries:
                    await self._backoff(retries, exc)
                    retries += 1
                    continue
                self._log_failure(decision, retries, "rate_limit", started)
                raise ClaudeRateLimitError from exc
            except anthropic.APIConnectionError as exc:
                if retries < self.settings.claude_max_retries:
                    await self._backoff(retries)
                    retries += 1
                    continue
                self._log_failure(decision, retries, "connection", started)
                raise ClaudeUnavailableError from exc
            except anthropic.APIStatusError as exc:
                if exc.status_code in {500, 502, 503, 504, 529} and retries < self.settings.claude_max_retries:
                    await self._backoff(retries)
                    retries += 1
                    continue
                self._log_failure(
                    decision,
                    retries,
                    "api_error",
                    started,
                )
                if exc.status_code in {401, 403}:
                    raise ClaudeAuthenticationError from exc
                raise ClaudeUnavailableError from exc

        latency_ms = (time.perf_counter() - started) * 1000
        usage = self._usage(response)
        spec = next(
            spec
            for spec in build_registry(self.settings).values()
            if spec.model_id == decision.model_id
        )
        cost = spec.estimate_cost(
            usage.input_tokens,
            usage.output_tokens,
            usage.cache_read_input_tokens,
            usage.cache_creation_input_tokens,
        )
        if cost > decision.request_cost_limit_usd:
            raise ClaudeBudgetExceededError(
                "Actual Claude usage exceeded the reconciled request budget"
            )
        raw_output = self._text(response)
        if getattr(response, "stop_reason", None) in {
            "max_tokens",
            "model_context_window_exceeded",
        }:
            self._log_validation(decision, usage, latency_ms, cost, retries, False)
            raise ModelOutputError("Claude response was incomplete or truncated")
        try:
            response_schema.model_validate_json(raw_output)
        except (ValidationError, ValueError, TypeError) as exc:
            self._log_validation(decision, usage, latency_ms, cost, retries, False)
            raise ModelOutputError(
                "Claude response did not match the required structured-output schema"
            ) from exc
        self._log_validation(decision, usage, latency_ms, cost, retries, True)
        return ClaudeCompletion(
            text=raw_output,
            telemetry=ClaudeTelemetry(
                model_id=decision.model_id,
                effort=decision.effort,
                task_category=decision.task_category,
                latency_ms=round(latency_ms, 2),
                usage=usage,
                estimated_cost_usd=round(cost, 8),
                retry_count=retries,
                validation_succeeded=True,
                escalation_count=decision.escalation_count,
            ),
        )

    def _get_client(self) -> AsyncClientProtocol:
        if self._client is not None:
            return self._client
        if self.settings.anthropic_api_key is None:
            raise ClaudeConfigurationError(
                "ANTHROPIC_API_KEY is required for Claude inference"
            )
        self._client = cast(
            AsyncClientProtocol,
            anthropic.AsyncAnthropic(
                api_key=self.settings.anthropic_api_key.get_secret_value(),
                timeout=self.settings.claude_api_timeout_seconds,
                max_retries=0,
            ),
        )
        return self._client

    async def _backoff(
        self,
        retry_index: int,
        error: anthropic.RateLimitError | None = None,
    ) -> None:
        retry_after = None
        if error is not None:
            value = error.response.headers.get("retry-after")
            if value is not None:
                try:
                    retry_after = float(value)
                except ValueError:
                    retry_after = None
        base = min(0.25 * (2**retry_index), 2.0)
        delay = min(retry_after if retry_after is not None else base, 5.0)
        await asyncio.sleep(delay + random.uniform(0, min(delay * 0.25, 0.25)))

    @staticmethod
    def _usage(response: object) -> ClaudeUsage:
        raw = getattr(response, "usage", None)

        def usage_count(name: str) -> int:
            value = getattr(raw, name, 0)
            return value if isinstance(value, int) and value >= 0 else 0

        return ClaudeUsage(
            input_tokens=usage_count("input_tokens"),
            output_tokens=usage_count("output_tokens"),
            cache_read_input_tokens=usage_count("cache_read_input_tokens"),
            cache_creation_input_tokens=usage_count("cache_creation_input_tokens"),
        )

    @staticmethod
    def _text(response: object) -> str:
        content = getattr(response, "content", None)
        if not isinstance(content, list):
            raise ModelOutputError("Claude response did not contain structured text")
        for block in content:
            if getattr(block, "type", None) == "text":
                value = getattr(block, "text", None)
                if isinstance(value, str) and value.strip():
                    return value
        raise ModelOutputError("Claude returned no complete text block")

    @staticmethod
    def _log_failure(
        decision: RoutingDecision,
        retries: int,
        category: str,
        started: float,
    ) -> None:
        logger.warning(
            "claude_request_failed",
            extra={
                "event": "claude_request_failed",
                "model": decision.model_id,
                "effort": decision.effort,
                "task_category": decision.task_category,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "retry_count": retries,
                "error_category": category,
            },
        )

    @staticmethod
    def _log_validation(
        decision: RoutingDecision,
        usage: ClaudeUsage,
        latency_ms: float,
        cost: float,
        retries: int,
        valid: bool,
    ) -> None:
        logger.info(
            "claude_request_completed",
            extra={
                "event": "claude_request_completed",
                "model": decision.model_id,
                "effort": decision.effort,
                "task_category": decision.task_category,
                "latency_ms": round(latency_ms, 2),
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_read_tokens": usage.cache_read_input_tokens,
                "cache_creation_tokens": usage.cache_creation_input_tokens,
                "estimated_cost_usd": round(cost, 8),
                "retry_count": retries,
                "validation_succeeded": valid,
                "escalation_count": decision.escalation_count,
            },
        )


def estimate_input_chars(system: str, user: str, schema: type[BaseModel]) -> int:
    return len(system) + len(user) + len(
        json.dumps(schema.model_json_schema(), separators=(",", ":"))
    )
