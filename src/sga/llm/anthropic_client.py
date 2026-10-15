import asyncio
import json
import logging
import random
import time
from math import isfinite
from typing import Protocol, cast

import anthropic
from pydantic import BaseModel, ValidationError

from sga.config import Settings
from sga.errors import (
    ClaudeAuthenticationError,
    ClaudeBudgetExceededError,
    ClaudeConfigurationError,
    ClaudeRateLimitError,
    ClaudeSchemaError,
    ClaudeTimeoutError,
    ClaudeUnavailableError,
    ModelOutputError,
)
from sga.llm.budget import AuditBudget, BudgetCoordinator
from sga.llm.model_registry import build_registry
from sga.llm.schemas import (
    ClaudeCompletion,
    ClaudeTelemetry,
    ClaudeUsage,
    RoutingDecision,
)
from sga.llm.structured_schema import anthropic_schema_for

logger = logging.getLogger(__name__)
REQUEST_TOKEN_OVERHEAD = 512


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
        budget: AuditBudget | None = None,
    ) -> ClaudeCompletion: ...


class AnthropicClaudeClient:
    """Bounded async adapter for Anthropic's Messages API."""

    def __init__(
        self,
        settings: Settings,
        client: AsyncClientProtocol | None = None,
        budget_coordinator: BudgetCoordinator | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self.budget_coordinator = budget_coordinator or BudgetCoordinator(
            settings.claude_audit_cost_limit_usd,
            settings.claude_request_cost_limit_usd,
        )

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
        budget: AuditBudget | None = None,
    ) -> ClaudeCompletion:
        owns_budget = budget is None
        active_budget = budget or self.budget_coordinator.begin_audit()
        try:
            return await self._complete_json(
                system=system,
                user=user,
                response_schema=response_schema,
                decision=decision,
                budget=active_budget,
            )
        finally:
            if owns_budget:
                active_budget.close()

    async def _complete_json(
        self,
        *,
        system: str,
        user: str,
        response_schema: type[BaseModel],
        decision: RoutingDecision,
        budget: AuditBudget,
    ) -> ClaudeCompletion:
        schema = anthropic_schema_for(response_schema)
        client = self._get_client()
        spec = build_registry(self.settings)[decision.tier]
        if spec.model_id != decision.model_id or not spec.approved:
            raise ClaudeConfigurationError(
                f"Claude model {decision.model_id!r} is not approved"
            )
        if (
            decision.effort not in spec.supported_efforts
            or decision.thinking_mode not in spec.thinking_modes
            or not spec.structured_outputs
            or decision.max_output_tokens > spec.output_tokens
        ):
            raise ClaudeConfigurationError(
                "Claude route uses unsupported model capabilities"
            )
        input_token_bound = estimate_request_input_tokens(system, user, schema)
        if (
            input_token_bound > decision.max_input_tokens
            or input_token_bound > self.settings.claude_max_input_tokens
            or input_token_bound + decision.max_output_tokens > spec.context_tokens
        ):
            raise ClaudeBudgetExceededError(
                "Conservative request-content token bound exceeds the routed input or context budget"
            )
        maximum_cost = spec.maximum_cost(
            input_token_bound,
            decision.max_output_tokens,
        )
        if (
            not isfinite(maximum_cost)
            or maximum_cost > decision.request_cost_limit_usd
        ):
            raise ClaudeBudgetExceededError(
                "Conservative Claude request reservation exceeds the configured budget"
            )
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
        usage: ClaudeUsage | None = None
        cost = 0.0
        while True:
            reservation = budget.reserve(
                maximum_cost,
                decision.request_cost_limit_usd,
            )
            try:
                try:
                    response = await asyncio.wait_for(
                        client.messages.create(**request),
                        timeout=self.settings.claude_api_timeout_seconds,
                    )
                except BaseException:
                    reservation.reconcile(None)
                    raise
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
                if exc.status_code == 400:
                    invalid_schema = self._is_invalid_schema_error(exc)
                    category = "invalid_schema" if invalid_schema else "invalid_request"
                    self._log_failure(decision, retries, category, started)
                    if invalid_schema:
                        raise ClaudeSchemaError(
                            "Anthropic rejected the structured-output schema (HTTP 400)"
                        ) from exc
                    raise ClaudeConfigurationError(
                        "Anthropic rejected the Claude request as invalid (HTTP 400)"
                    ) from exc
                self._log_failure(
                    decision,
                    retries,
                    "api_error",
                    started,
                )
                if exc.status_code in {401, 403}:
                    raise ClaudeAuthenticationError from exc
                raise ClaudeUnavailableError from exc

            try:
                usage = self._usage(response)
                cost = spec.estimate_cost(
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
            except BaseException:
                reservation.reconcile(None)
                raise
            reservation.reconcile(cost)
            if cost > decision.request_cost_limit_usd:
                raise ClaudeBudgetExceededError(
                    "Actual Claude usage exceeded the reconciled request budget"
                )
            break

        assert usage is not None
        latency_ms = (time.perf_counter() - started) * 1000
        raw_stop_reason = getattr(response, "stop_reason", None)
        stop_reason = raw_stop_reason if isinstance(raw_stop_reason, str) else None
        if stop_reason in {
            "max_tokens",
            "model_context_window_exceeded",
        }:
            self._log_validation(
                decision,
                usage,
                latency_ms,
                cost,
                maximum_cost,
                retries,
                False,
                stop_reason,
            )
            raise ModelOutputError("Claude response was incomplete or truncated")
        raw_output = self._text(response)
        try:
            response_schema.model_validate_json(raw_output)
        except (ValidationError, ValueError, TypeError) as exc:
            self._log_validation(
                decision,
                usage,
                latency_ms,
                cost,
                maximum_cost,
                retries,
                False,
                stop_reason,
            )
            raise ModelOutputError(
                "Claude response did not match the required structured-output schema"
            ) from exc
        self._log_validation(
            decision,
            usage,
            latency_ms,
            cost,
            maximum_cost,
            retries,
            True,
            stop_reason,
        )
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
    def _is_invalid_schema_error(error: anthropic.APIStatusError) -> bool:
        if error.status_code != 400 or not isinstance(error.body, dict):
            return False
        provider_error = error.body.get("error")
        if not isinstance(provider_error, dict):
            return False
        message = provider_error.get("message")
        error_type = provider_error.get("type")
        return (
            isinstance(message, str)
            and "schema" in message.casefold()
            and error_type in {None, "invalid_request_error"}
        )

    @staticmethod
    def _usage(response: object) -> ClaudeUsage:
        raw = getattr(response, "usage", None)
        if raw is None:
            raise ModelOutputError("Claude response did not include usage data")

        def usage_count(name: str, *, required: bool = False) -> int:
            value = getattr(raw, name, None)
            if value is None and not required:
                return 0
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
            ):
                raise ModelOutputError(
                    f"Claude response contained invalid {name} usage"
                )
            return value

        input_tokens = usage_count("input_tokens", required=True)
        output_tokens = usage_count("output_tokens", required=True)
        cache_creation_total = usage_count("cache_creation_input_tokens")
        cache_creation = getattr(raw, "cache_creation", None)
        if cache_creation is None:
            cache_creation_5m = 0
            cache_creation_1h = cache_creation_total
        else:
            cache_creation_5m = usage_count_from(
                cache_creation, "ephemeral_5m_input_tokens"
            )
            cache_creation_1h = usage_count_from(
                cache_creation, "ephemeral_1h_input_tokens"
            )
            duration_total = cache_creation_5m + cache_creation_1h
            if cache_creation_total and cache_creation_total != duration_total:
                raise ModelOutputError(
                    "Claude cache-creation usage totals do not reconcile"
                )
            cache_creation_total = duration_total

        return ClaudeUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=usage_count("cache_read_input_tokens"),
            cache_creation_input_tokens=cache_creation_total,
            cache_creation_5m_input_tokens=cache_creation_5m,
            cache_creation_1h_input_tokens=cache_creation_1h,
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
        reserved_cost: float,
        retries: int,
        valid: bool,
        stop_reason: str | None,
    ) -> None:
        logger.info(
            "claude_request_completed",
            extra={
                "event": "claude_request_completed",
                "model": decision.model_id,
                "effort": decision.effort,
                "task_category": decision.task_category,
                "latency_ms": round(latency_ms, 2),
                "stop_reason": stop_reason,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_read_tokens": usage.cache_read_input_tokens,
                "cache_creation_tokens": usage.cache_creation_input_tokens,
                "reserved_cost_usd": round(reserved_cost, 8),
                "estimated_cost_usd": round(cost, 8),
                "reconciled_estimated_cost_usd": round(cost, 8),
                "retry_count": retries,
                "validation_succeeded": valid,
                "escalation_count": decision.escalation_count,
            },
        )


def estimate_input_chars(system: str, user: str, schema: type[BaseModel]) -> int:
    return len(system) + len(user) + len(
        json.dumps(schema.model_json_schema(), separators=(",", ":"))
    )


def estimate_request_input_tokens(
    system: str,
    user: str,
    schema: dict[str, object],
) -> int:
    schema_text = json.dumps(schema, separators=(",", ":"), ensure_ascii=True)
    request_bytes = sum(
        len(value.encode("utf-8"))
        for value in (system, user, schema_text)
    )
    return request_bytes + REQUEST_TOKEN_OVERHEAD


def usage_count_from(raw: object, name: str) -> int:
    value = getattr(raw, name, None)
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ModelOutputError(f"Claude response contained invalid {name} usage")
    return value
