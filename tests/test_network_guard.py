import socket

import pytest

from sga.config import Settings
from sga.llm.anthropic_client import (
    AnthropicClaudeClient,
    estimate_request_input_tokens,
)
from sga.llm.budget import BudgetCoordinator
from sga.llm.model_router import ModelRouter
from sga.llm.schemas import RouteRequest
from sga.schemas import SeoAnalysis


def test_external_dns_lookup_is_blocked_by_default() -> None:
    with pytest.raises(RuntimeError, match="External DNS lookup blocked"):
        socket.getaddrinfo("api.anthropic.com", 443)


def test_external_socket_connection_is_blocked_by_default() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as outbound,
        pytest.raises(RuntimeError, match="External socket connection blocked"),
    ):
        outbound.connect(("203.0.113.1", 443))


@pytest.mark.asyncio
async def test_dotenv_api_key_cannot_enable_anthropic_network_access() -> None:
    settings = Settings(_env_file=".env")
    if settings.anthropic_api_key is None:
        pytest.skip("No Anthropic key is configured in the repository .env file")
    assert settings.anthropic_api_key is not None

    budget_coordinator = BudgetCoordinator(
        settings.claude_audit_cost_limit_usd,
        settings.claude_request_cost_limit_usd,
    )
    budget = budget_coordinator.begin_audit()
    system = "Analyze only the supplied evidence."
    user = '{"http_status":404}'
    decision = ModelRouter(settings).route(
        RouteRequest(
            task_category="simple_classification",
            evidence_chars=len(user),
            quality="routine",
            latency="standard",
            token_budget=settings.claude_max_output_tokens,
            request_cost_limit_usd=settings.claude_request_cost_limit_usd,
            estimated_input_tokens=estimate_request_input_tokens(
                system,
                user,
                SeoAnalysis.model_json_schema(),
            ),
        )
    )
    adapter = AnthropicClaudeClient(
        settings,
        budget_coordinator=budget_coordinator,
    )
    try:
        with pytest.raises(RuntimeError, match="Anthropic SDK request blocked"):
            await adapter.complete_json(
                system=system,
                user=user,
                response_schema=SeoAnalysis,
                decision=decision,
                budget=budget,
            )
    finally:
        budget.close()
