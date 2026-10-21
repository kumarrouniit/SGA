import asyncio
import logging
from types import SimpleNamespace
from typing import Any, Literal

import anthropic
import httpx2
import pytest
from pydantic import BaseModel, Field, SecretStr

from sga.config import Settings
from sga.errors import (
    ClaudeBudgetExceededError,
    ClaudeConfigurationError,
    ClaudeRateLimitError,
    ClaudeSchemaError,
    ClaudeTimeoutError,
    ClaudeUnavailableError,
    ModelOutputError,
)
from sga.llm.anthropic_client import (
    AnthropicClaudeClient,
    estimate_request_input_tokens,
)
from sga.llm.budget import BudgetCoordinator
from sga.llm.model_registry import build_registry
from sga.llm.schemas import RoutingDecision
from sga.llm.structured_schema import anthropic_schema_for


class JsonResult(BaseModel):
    result: str = Field(min_length=1)


class ConstrainedResult(BaseModel):
    values: list[Literal["supported"]] = Field(max_length=1)


def _decision(**overrides: Any) -> RoutingDecision:
    values: dict[str, Any] = {
        "task_category": "simple_classification",
        "tier": "fast",
        "model_id": "claude-haiku-5-5",
        "effort": "medium",
        "thinking_mode": "adaptive",
        "max_input_tokens": 4096,
        "max_output_tokens": 128,
        "estimated_cost_usd": 0.001,
        "request_cost_limit_usd": 0.02,
        "explanation": "test",
        "escalation_count": 0,
    }
    values.update(overrides)
    return RoutingDecision(**values)


def _response(
    text: str,
    stop_reason: str = "end_turn",
    *,
    input_tokens: int = 20,
    output_tokens: int = 10,
    cache_read_tokens: int = 0,
    cache_creation_5m_tokens: int = 0,
    cache_creation_1h_tokens: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=cache_read_tokens,
            cache_creation_input_tokens=(
                cache_creation_5m_tokens + cache_creation_1h_tokens
            ),
            cache_creation=SimpleNamespace(
                ephemeral_5m_input_tokens=cache_creation_5m_tokens,
                ephemeral_1h_input_tokens=cache_creation_1h_tokens,
            ),
        ),
        stop_reason=stop_reason,
    )


class FakeMessages:
    def __init__(self, response: object | Exception):
        self.response = response
        self.request: dict[str, Any] | None = None
        self.calls = 0

    async def create(self, **kwargs: object) -> object:
        self.calls += 1
        self.request = kwargs
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeClient:
    def __init__(self, response: object | Exception):
        self.endpoint = FakeMessages(response)

    @property
    def messages(self) -> FakeMessages:
        return self.endpoint


@pytest.mark.asyncio
async def test_adapter_uses_structured_output_and_validates_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="sga.llm.anthropic_client")
    client = FakeClient(_response('{"result":"ok"}'))
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=client,
    )

    completion = await adapter.complete_json(
        system="Use only supplied evidence.",
        user='{"evidence":"test"}',
        response_schema=JsonResult,
        decision=_decision(),
    )

    assert JsonResult.model_validate_json(completion.text).result == "ok"
    assert completion.telemetry.validation_succeeded
    assert completion.telemetry.usage.input_tokens == 20
    assert client.endpoint.request is not None
    assert client.endpoint.request["model"] == "claude-haiku-5-5"
    assert client.endpoint.request["output_config"] == {
        "format": {
            "type": "json_schema",
            "schema": anthropic_schema_for(JsonResult),
        },
        "effort": "medium",
    }
    assert client.endpoint.request["thinking"] == {"type": "adaptive"}
    assert not hasattr(client.endpoint, "count_tokens")
    diagnostic = next(
        record
        for record in caplog.records
        if getattr(record, "event", None) == "claude_request_completed"
    )
    assert diagnostic.__dict__["model"] == "claude-haiku-5-5"
    assert diagnostic.__dict__["effort"] == "medium"
    assert diagnostic.__dict__["stop_reason"] == "end_turn"
    assert diagnostic.__dict__["input_tokens"] == 20
    assert diagnostic.__dict__["output_tokens"] == 10
    assert diagnostic.__dict__["latency_ms"] >= 0
    assert diagnostic.__dict__["reserved_cost_usd"] > 0
    assert (
        diagnostic.__dict__["reconciled_estimated_cost_usd"]
        == diagnostic.__dict__["estimated_cost_usd"]
    )


@pytest.mark.asyncio
async def test_original_pydantic_constraints_remain_authoritative() -> None:
    client = FakeClient(_response('{"values":["supported","supported"]}'))
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=client,
    )

    with pytest.raises(ModelOutputError, match="did not match"):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=ConstrainedResult,
            decision=_decision(),
        )

    assert client.endpoint.request is not None
    provider_schema = client.endpoint.request["output_config"]["format"]["schema"]
    assert "maxItems" not in provider_schema["properties"]["values"]


@pytest.mark.asyncio
async def test_invalid_schema_http_400_is_not_retried() -> None:
    error_body = {
        "error": {
            "type": "invalid_request_error",
            "message": "output_config.format.schema: maxItems is unsupported",
        }
    }
    response = httpx2.Response(
        400,
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
    )
    failure = anthropic.APIStatusError(
        "invalid schema",
        response=response,
        body=error_body,
    )
    client = FakeClient(failure)
    adapter = AnthropicClaudeClient(
        Settings(
            anthropic_api_key=SecretStr("test-only"),
            claude_max_retries=2,
        ),
        client=client,
    )

    with pytest.raises(ClaudeSchemaError):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )

    assert client.endpoint.request is not None
    assert client.endpoint.response is failure
    assert client.endpoint.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "message"),
    [
        (_response('{"result":""}'), "did not match"),
        (_response('{"result":'), "did not match"),
        (_response('{"result":"partial"}', "max_tokens"), "incomplete or truncated"),
    ],
)
async def test_adapter_rejects_invalid_or_truncated_output(
    response: SimpleNamespace,
    message: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="sga.llm.anthropic_client")
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=FakeClient(response),
    )

    with pytest.raises(ModelOutputError, match=message):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )
    diagnostic = next(
        record
        for record in caplog.records
        if getattr(record, "event", None) == "claude_request_completed"
    )
    assert diagnostic.__dict__["stop_reason"] == response.stop_reason
    assert diagnostic.__dict__["input_tokens"] == response.usage.input_tokens
    assert diagnostic.__dict__["output_tokens"] == response.usage.output_tokens
    assert diagnostic.__dict__["reserved_cost_usd"] > 0
    assert (
        diagnostic.__dict__["reconciled_estimated_cost_usd"]
        == diagnostic.__dict__["estimated_cost_usd"]
    )


@pytest.mark.asyncio
async def test_adapter_reconciles_actual_cost_against_request_limit() -> None:
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=FakeClient(_response('{"result":"ok"}', output_tokens=1_000_000)),
    )

    with pytest.raises(ClaudeBudgetExceededError, match="Actual Claude usage"):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(request_cost_limit_usd=0.001),
        )


@pytest.mark.asyncio
async def test_adapter_enforces_request_timeout() -> None:
    class SlowMessages(FakeMessages):
        async def create(self, **kwargs: object) -> object:
            self.request = kwargs
            await asyncio.sleep(0.1)
            return self.response

    class SlowClient(FakeClient):
        def __init__(self) -> None:
            self.endpoint = SlowMessages(_response('{"result":"ok"}'))

    adapter = AnthropicClaudeClient(
        Settings(
            anthropic_api_key=SecretStr("test-only"),
            claude_api_timeout_seconds=0.001,
        ),
        client=SlowClient(),
    )

    with pytest.raises(ClaudeTimeoutError):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )


@pytest.mark.asyncio
async def test_adapter_requires_key_before_initializing_provider_client() -> None:
    adapter = AnthropicClaudeClient(Settings())

    with pytest.raises(ClaudeConfigurationError, match="ANTHROPIC_API_KEY"):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )


def test_adapter_constructs_sdk_managed_http_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    sentinel_client = object()

    def fake_async_anthropic(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel_client

    monkeypatch.setattr(
        "sga.llm.anthropic_client.anthropic.AsyncAnthropic",
        fake_async_anthropic,
    )
    adapter = AnthropicClaudeClient(
        Settings(
            anthropic_api_key=SecretStr("test-only"),
            claude_api_timeout_seconds=17,
        )
    )

    assert adapter._get_client() is sentinel_client
    assert captured == {
        "api_key": "test-only",
        "timeout": 17,
        "max_retries": 0,
    }
    assert "http_client" not in captured


@pytest.mark.asyncio
async def test_adapter_preflight_counts_prompt_schema_and_framing_before_dispatch() -> (
    None
):
    client = FakeClient(_response('{"result":"ok"}'))
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=client,
    )

    with pytest.raises(ClaudeBudgetExceededError, match="request-content token bound"):
        await adapter.complete_json(
            system="system prompt",
            user="supplied evidence",
            response_schema=JsonResult,
            decision=_decision(max_input_tokens=512),
        )

    assert client.endpoint.request is None


@pytest.mark.asyncio
async def test_adapter_retries_only_within_configured_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TransientConnectionError(Exception):
        pass

    monkeypatch.setattr(
        "sga.llm.anthropic_client.anthropic.APIConnectionError",
        TransientConnectionError,
    )
    calls = 0

    class FlakyMessages(FakeMessages):
        async def create(self, **kwargs: object) -> object:
            nonlocal calls
            self.request = kwargs
            calls += 1
            if calls == 1:
                raise TransientConnectionError
            return self.response

    class FlakyClient(FakeClient):
        def __init__(self) -> None:
            self.endpoint = FlakyMessages(_response('{"result":"ok"}'))

    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only"), claude_max_retries=1),
        client=FlakyClient(),
    )

    async def no_delay(
        retry_index: int,
        error: object = None,
    ) -> None:
        _ = retry_index, error

    monkeypatch.setattr(adapter, "_backoff", no_delay)
    budget = BudgetCoordinator(0.02).begin_audit()
    completion = await adapter.complete_json(
        system="system",
        user="input",
        response_schema=JsonResult,
        decision=_decision(),
        budget=budget,
    )

    assert JsonResult.model_validate_json(completion.text).result == "ok"
    assert calls == 2
    assert completion.telemetry.retry_count == 1
    input_bound = estimate_request_input_tokens(
        "system",
        "input",
        anthropic_schema_for(JsonResult),
    )
    one_attempt_max = build_registry(adapter.settings)["fast"].maximum_cost(
        input_bound,
        128,
    )
    assert budget.spent_usd > completion.telemetry.estimated_cost_usd
    assert budget.spent_usd == pytest.approx(
        one_attempt_max + completion.telemetry.estimated_cost_usd
    )
    budget.close()


@pytest.mark.asyncio
async def test_adapter_stops_after_rate_limit_retry_exhaustion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TransientRateLimitError(Exception):
        pass

    monkeypatch.setattr(
        "sga.llm.anthropic_client.anthropic.RateLimitError",
        TransientRateLimitError,
    )
    client = FakeClient(TransientRateLimitError())
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only"), claude_max_retries=1),
        client=client,
    )

    async def no_delay(
        retry_index: int,
        error: object = None,
    ) -> None:
        _ = retry_index, error

    monkeypatch.setattr(adapter, "_backoff", no_delay)
    with pytest.raises(ClaudeRateLimitError):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )

    assert client.endpoint.calls == 2


@pytest.mark.asyncio
async def test_adapter_prices_cache_read_and_both_write_durations_separately() -> None:
    response = _response(
        '{"result":"ok"}',
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=1000,
        cache_creation_5m_tokens=2000,
        cache_creation_1h_tokens=3000,
    )
    adapter = AnthropicClaudeClient(
        Settings(anthropic_api_key=SecretStr("test-only")),
        client=FakeClient(response),
    )

    completion = await adapter.complete_json(
        system="system",
        user="input",
        response_schema=JsonResult,
        decision=_decision(),
    )

    assert completion.telemetry.estimated_cost_usd == pytest.approx(0.00086)
    assert completion.telemetry.usage.cache_read_input_tokens == 1000
    assert completion.telemetry.usage.cache_creation_5m_input_tokens == 2000
    assert completion.telemetry.usage.cache_creation_1h_input_tokens == 3000


@pytest.mark.asyncio
async def test_adapter_reports_provider_connection_failure_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ConnectionFailure(Exception):
        pass

    monkeypatch.setattr(
        "sga.llm.anthropic_client.anthropic.APIConnectionError",
        ConnectionFailure,
    )
    adapter = AnthropicClaudeClient(
        Settings(
            anthropic_api_key=SecretStr("test-only"),
            claude_max_retries=0,
        ),
        client=FakeClient(ConnectionFailure()),
    )

    with pytest.raises(ClaudeUnavailableError):
        await adapter.complete_json(
            system="system",
            user="input",
            response_schema=JsonResult,
            decision=_decision(),
        )
