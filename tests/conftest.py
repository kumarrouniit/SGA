import ipaddress
import os
import socket
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import anthropic
import pytest
from fastapi import FastAPI

from sga.config import Settings

_LIVE_TEST_FLAGS = {
    "tests/test_live_claude.py::test_live_claude_seo_analysis": (
        "SGA_RUN_CLAUDE_INTEGRATION",
    ),
    "tests/test_live_claude_haiku.py::test_live_claude_haiku_low_effort_structured_seo_response": (
        "SGA_RUN_CLAUDE_HAIKU_LIVE",
    ),
}
_API_BEHAVIOR_TEST_MODULES = frozenset(
    {
        "test_advanced_content.py",
        "test_backlink_audit.py",
        "test_competitor_intelligence.py",
        "test_crawler.py",
        "test_keyword_audit.py",
        "test_keyword_research_api.py",
        "test_link_audit.py",
        "test_live_claude.py",
        "test_onpage_audit.py",
        "test_performance_evidence.py",
        "test_structured_data.py",
        "test_structured_data_agent.py",
        "test_technical_audit.py",
    }
)


class _TestConfig(Protocol):
    @property
    def rootpath(self) -> Path: ...

    @property
    def args(self) -> Sequence[str]: ...


class ExternalNetworkAccessBlocked(RuntimeError):
    """Raised when a test attempts an unauthorized external network call."""


class _BlockedAnthropicMessages:
    async def create(self, **kwargs: object) -> object:
        _ = kwargs
        raise ExternalNetworkAccessBlocked(
            "Anthropic SDK request blocked by the test network guard"
        )


class _OfflineAnthropicClient:
    messages = _BlockedAnthropicMessages()


def _selected_exactly(config: _TestConfig, nodeid: str) -> bool:
    expected_file, expected_test = nodeid.split("::", maxsplit=1)
    root = Path(str(config.rootpath))
    expected_path = (root / expected_file).resolve()
    for argument in config.args:
        selected = str(argument)
        if "::" not in selected:
            continue
        selected_file, selected_test = selected.split("::", maxsplit=1)
        if selected_test != expected_test:
            continue
        selected_path = Path(selected_file)
        if not selected_path.is_absolute():
            selected_path = root / selected_path
        if selected_path.resolve() == expected_path:
            return True
    return False


def _authorized_anthropic_test(
    config: _TestConfig,
    nodeid: str,
    environ: Mapping[str, str],
) -> bool:
    flag_names = _LIVE_TEST_FLAGS.get(nodeid)
    return bool(
        flag_names
        and _selected_exactly(config, nodeid)
        and any(environ.get(name) == "1" for name in flag_names)
        and environ.get("ANTHROPIC_API_KEY")
    )


def _normalized_host(host: object) -> str | None:
    if isinstance(host, bytes):
        try:
            host = host.decode("ascii")
        except UnicodeDecodeError:
            return None
    if isinstance(host, str):
        return host.rstrip(".").casefold()
    return None


def _is_loopback(host: object) -> bool:
    normalized = _normalized_host(host)
    if normalized is None:
        return False
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _ip_port(address: object) -> tuple[str, int] | None:
    if not isinstance(address, tuple) or len(address) < 2:
        return None
    host, port = address[0], address[1]
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="ignore")
    if not isinstance(host, str) or isinstance(port, bool):
        return None
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).compressed, int(port)
    except (ValueError, TypeError):
        return None


class _NetworkPolicy:
    def __init__(self, allow_anthropic: bool) -> None:
        self.allow_anthropic = allow_anthropic
        self._approved_addresses: set[tuple[str, int]] = set()

    def resolve(
        self,
        original: Callable[..., Any],
        host: str | bytes | None,
        port: int | str | None,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        if host is None or _is_loopback(host):
            return original(host, port, *args, **kwargs)
        normalized = _normalized_host(host)
        if not (
            self.allow_anthropic and normalized == "api.anthropic.com" and port == 443
        ):
            raise ExternalNetworkAccessBlocked(
                f"External DNS lookup blocked by the test network guard: {host!r}"
            )
        results = original(host, port, *args, **kwargs)
        for result in results:
            if len(result) < 5 or result[1] != socket.SOCK_STREAM:
                continue
            address = _ip_port(result[4])
            if address is not None and address[1] == 443:
                self._approved_addresses.add(address)
        return results

    def permits_connection(self, sock: socket.socket, address: object) -> bool:
        if _is_loopback(
            address[0] if isinstance(address, tuple) and address else address
        ):
            return True
        if not self.allow_anthropic or sock.type & 0xF != socket.SOCK_STREAM:
            return False
        normalized = _ip_port(address)
        return normalized is not None and normalized in self._approved_addresses

    def revoke(self) -> None:
        self.allow_anthropic = False
        self._approved_addresses.clear()


@pytest.fixture(autouse=True)
def isolate_test_network(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> Iterator[None]:
    nodeid = request.node.nodeid
    flag_names = _LIVE_TEST_FLAGS.get(nodeid)
    live_flag_set = bool(
        flag_names
        and any(os.getenv(name) == "1" for name in flag_names)
        and os.getenv("ANTHROPIC_API_KEY")
    )
    live_test_selected = bool(flag_names and _selected_exactly(request.config, nodeid))
    allow_anthropic = _authorized_anthropic_test(
        request.config,
        nodeid,
        os.environ,
    )

    if live_flag_set and not live_test_selected:
        pytest.skip(
            "Live Claude tests require selecting the exact test node, not a file or suite"
        )

    monkeypatch.setattr(
        Settings,
        "model_config",
        {**Settings.model_config, "env_file": None},
    )

    policy = _NetworkPolicy(allow_anthropic)
    original_getaddrinfo = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_sendto = socket.socket.sendto
    original_sendmsg = socket.socket.sendmsg

    def guarded_connect(sock: socket.socket, address: Any) -> None:
        if not policy.permits_connection(sock, address):
            raise ExternalNetworkAccessBlocked(
                "External socket connection blocked by the test network guard"
            )
        original_connect(sock, address)

    def guarded_connect_ex(sock: socket.socket, address: Any) -> int:
        if not policy.permits_connection(sock, address):
            raise ExternalNetworkAccessBlocked(
                "External socket connection blocked by the test network guard"
            )
        return original_connect_ex(sock, address)

    def guarded_sendto(sock: socket.socket, data: Any, *args: Any) -> int:
        address = next(iter(args[-1:]), None)
        if not _is_loopback(address[0] if isinstance(address, tuple) else address):
            raise ExternalNetworkAccessBlocked(
                "External datagram send blocked by the test network guard"
            )
        return original_sendto(sock, data, *args)

    def guarded_sendmsg(
        sock: socket.socket,
        buffers: Any,
        *args: Any,
        **kwargs: Any,
    ) -> int:
        address = kwargs.get("address")
        if address is None and len(args) >= 3:
            address = args[2]
        if address is not None and not _is_loopback(
            address[0] if isinstance(address, tuple) else address
        ):
            raise ExternalNetworkAccessBlocked(
                "External datagram send blocked by the test network guard"
            )
        return original_sendmsg(sock, buffers, *args, **kwargs)

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: policy.resolve(
            original_getaddrinfo,
            host,
            port,
            *args,
            **kwargs,
        ),
    )
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)
    monkeypatch.setattr(socket.socket, "sendmsg", guarded_sendmsg)

    if allow_anthropic:
        yield
    else:
        monkeypatch.setattr(
            anthropic,
            "AsyncAnthropic",
            lambda **kwargs: _OfflineAnthropicClient(),
        )
        yield
    policy.revoke()


@pytest.fixture(autouse=True)
def authorize_existing_api_behavior_tests(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    if request.path.name not in _API_BEHAVIOR_TEST_MODULES:
        return

    from sga import api
    from sga.auth.router import get_authenticated_account, validate_browser_request

    original_init = FastAPI.__init__

    def initialize_test_app(app: FastAPI, *args: Any, **kwargs: Any) -> None:
        original_init(app, *args, **kwargs)
        app.dependency_overrides[get_authenticated_account] = lambda: object()
        app.dependency_overrides[validate_browser_request] = lambda: None

    async def allow_test_property_scope(
        _request: object,
        _urls: list[str],
    ) -> None:
        return None

    monkeypatch.setattr(FastAPI, "__init__", initialize_test_app)
    monkeypatch.setattr(api, "require_property_assignment", allow_test_property_scope)
