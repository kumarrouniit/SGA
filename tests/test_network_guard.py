import os
import socket
from dataclasses import dataclass
from pathlib import Path

import pytest
from conftest import (
    ExternalNetworkAccessBlocked,
    _authorized_anthropic_test,
    _NetworkPolicy,
)

from sga.config import Settings
from sga.llm.anthropic_client import (
    AnthropicClaudeClient,
    estimate_request_input_tokens,
)
from sga.llm.budget import BudgetCoordinator
from sga.llm.model_router import ModelRouter
from sga.llm.schemas import RouteRequest
from sga.llm.structured_schema import anthropic_schema_for
from sga.schemas import SeoAnalysis

HAIKU_NODEID = (
    "tests/test_live_claude_haiku.py::"
    "test_live_claude_haiku_low_effort_structured_seo_response"
)
SAMPLE_DNS_RESULTS = [
    (
        socket.AF_INET,
        socket.SOCK_STREAM,
        socket.IPPROTO_TCP,
        "",
        ("192.0.2.9", 443),
    )
]


@dataclass
class FakeNetworkTestConfig:
    rootpath: Path
    args: list[str]


def test_external_dns_lookup_is_blocked_by_default() -> None:
    with pytest.raises(RuntimeError, match="External DNS lookup blocked"):
        socket.getaddrinfo("api.anthropic.com", 443)


@pytest.mark.parametrize("hostname", ["api.anthropic.com", b"api.anthropic.com"])
def test_anthropic_dns_is_blocked_for_regular_tests(hostname: str | bytes) -> None:
    with pytest.raises(RuntimeError, match="External DNS lookup blocked"):
        socket.getaddrinfo(hostname, 443)


def test_external_socket_connection_is_blocked_by_default() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as outbound,
        pytest.raises(RuntimeError, match="External socket connection blocked"),
    ):
        outbound.connect(("203.0.113.1", 443))


@pytest.mark.parametrize("hostname", ["api.anthropic.com", b"api.anthropic.com"])
def test_authorized_policy_allows_anthropic_hostname_and_resolved_tcp_address(
    hostname: str | bytes,
) -> None:
    policy = _NetworkPolicy(allow_anthropic=True)

    def resolver(
        host: str | bytes | None,
        port: int | str | None,
        *_: object,
        **__: object,
    ) -> list[
        tuple[
            socket.AddressFamily,
            socket.SocketKind,
            int,
            str,
            tuple[str, int],
        ]
    ]:
        assert host == hostname
        assert port == 443
        return SAMPLE_DNS_RESULTS

    assert policy.resolve(resolver, hostname, 443) == SAMPLE_DNS_RESULTS
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream_socket:
        assert policy.permits_connection(stream_socket, ("192.0.2.9", 443))


@pytest.mark.parametrize("hostname", ["example.com", b"example.com"])
def test_authorized_policy_still_blocks_other_dns_hosts(
    hostname: str | bytes,
) -> None:
    policy = _NetworkPolicy(allow_anthropic=True)

    with pytest.raises(
        ExternalNetworkAccessBlocked, match="External DNS lookup blocked"
    ):
        policy.resolve(socket.getaddrinfo, hostname, 443)


def test_authorized_policy_blocks_non_tls_or_unresolved_tcp_connections() -> None:
    policy = _NetworkPolicy(allow_anthropic=True)
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream_socket,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as datagram_socket,
    ):
        assert not policy.permits_connection(stream_socket, ("192.0.2.9", 443))
        assert not policy.permits_connection(datagram_socket, ("192.0.2.9", 443))
        assert not policy.permits_connection(stream_socket, ("192.0.2.9", 80))


@pytest.mark.parametrize(
    ("selected", "environment", "expected"),
    [
        (
            [HAIKU_NODEID],
            {"SGA_RUN_CLAUDE_HAIKU_LIVE": "1", "ANTHROPIC_API_KEY": "test"},
            True,
        ),
        (
            ["tests/test_live_claude_haiku.py"],
            {"SGA_RUN_CLAUDE_HAIKU_LIVE": "1", "ANTHROPIC_API_KEY": "test"},
            False,
        ),
        (
            [HAIKU_NODEID],
            {"SGA_RUN_CLAUDE_INTEGRATION": "1", "ANTHROPIC_API_KEY": "test"},
            False,
        ),
        (
            [HAIKU_NODEID],
            {"SGA_RUN_CLAUDE_HAIKU_LIVE": "1"},
            False,
        ),
        (
            ["tests/test_live_claude.py::test_live_claude_seo_analysis"],
            {"SGA_RUN_CLAUDE_HAIKU_LIVE": "1", "ANTHROPIC_API_KEY": "test"},
            False,
        ),
    ],
)
def test_live_permission_requires_exact_test_flag_and_key(
    selected: list[str],
    environment: dict[str, str],
    expected: bool,
) -> None:
    config = FakeNetworkTestConfig(rootpath=Path("/workspace"), args=selected)

    assert _authorized_anthropic_test(config, HAIKU_NODEID, environment) is expected


def test_live_permission_is_revoked_after_test_scope() -> None:
    policy = _NetworkPolicy(allow_anthropic=True)
    policy._approved_addresses.add(("192.0.2.9", 443))

    policy.revoke()

    assert not policy.allow_anthropic
    assert not policy._approved_addresses
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream_socket:
        assert not policy.permits_connection(stream_socket, ("192.0.2.9", 443))


@pytest.mark.asyncio
async def test_dotenv_api_key_cannot_enable_anthropic_network_access(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(
        "ANTHROPIC_API_KEY=synthetic-network-guard-test-key\n",
        encoding="utf-8",
    )
    for environment_name in list(os.environ):
        if (
            environment_name.startswith("SGA_")
            or environment_name == "ANTHROPIC_API_KEY"
        ):
            monkeypatch.delenv(environment_name, raising=False)
    monkeypatch.setattr(
        Settings,
        "model_config",
        {**Settings.model_config, "env_file": dotenv_file},
    )
    settings = Settings()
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
                anthropic_schema_for(SeoAnalysis),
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
