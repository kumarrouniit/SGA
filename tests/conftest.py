import ipaddress
import os
import socket
from pathlib import Path
from typing import Any

import anthropic
import pytest

from sga.config import Settings

_LIVE_TEST_FLAGS = {
    "tests/test_live_claude.py::test_live_claude_seo_analysis": (
        "SGA_RUN_CLAUDE_INTEGRATION",
    ),
    "tests/test_live_claude_haiku.py::test_live_claude_haiku_low_effort_structured_seo_response": (
        "SGA_RUN_CLAUDE_HAIKU_LIVE",
    ),
}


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


def _is_loopback(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="ignore")
    if not isinstance(host, str):
        return False
    if host.rstrip(".").casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _is_exact_test_selected(config: pytest.Config, nodeid: str) -> bool:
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


@pytest.fixture(autouse=True)
def isolate_test_network(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    nodeid = request.node.nodeid
    flag_names = _LIVE_TEST_FLAGS.get(nodeid)
    live_flag_set = bool(
        flag_names
        and any(os.getenv(name) == "1" for name in flag_names)
        and os.getenv("ANTHROPIC_API_KEY")
    )
    live_test_selected = bool(
        flag_names and _is_exact_test_selected(request.config, nodeid)
    )
    allow_anthropic = live_flag_set and live_test_selected

    if live_flag_set and not live_test_selected:
        pytest.skip(
            "Live Claude tests require selecting the exact test node, not a file or suite"
        )

    monkeypatch.setattr(
        Settings,
        "model_config",
        {**Settings.model_config, "env_file": None},
    )

    original_getaddrinfo = socket.getaddrinfo
    allowed_anthropic_addresses: set[tuple[str, int]] = set()

    def guarded_getaddrinfo(
        host: str | bytes | None,
        port: int | str | None,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        if host is None or _is_loopback(host):
            return original_getaddrinfo(host, port, *args, **kwargs)
        if (
            allow_anthropic
            and isinstance(host, str)
            and host.casefold().rstrip(".") == "api.anthropic.com"
            and port in {443, "443", "https"}
        ):
            results = original_getaddrinfo(host, port, *args, **kwargs)
            for result in results:
                sockaddr = result[4]
                allowed_anthropic_addresses.add((str(sockaddr[0]), int(sockaddr[1])))
            return results
        raise ExternalNetworkAccessBlocked(
            f"External DNS lookup blocked by the test network guard: {host!r}"
        )

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_sendto = socket.socket.sendto
    original_sendmsg = socket.socket.sendmsg

    def network_address_allowed(address: object) -> bool:
        if not isinstance(address, tuple) or len(address) < 2:
            return True
        host, port = address[0], address[1]
        if _is_loopback(host):
            return True
        if isinstance(host, bytes):
            host = host.decode("ascii", errors="ignore")
        return (
            allow_anthropic
            and isinstance(host, str)
            and (host, int(port)) in allowed_anthropic_addresses
        )

    def guarded_connect(sock: socket.socket, address: Any) -> None:
        if not network_address_allowed(address):
            raise ExternalNetworkAccessBlocked(
                "External socket connection blocked by the test network guard"
            )
        original_connect(sock, address)

    def guarded_connect_ex(sock: socket.socket, address: Any) -> int:
        if not network_address_allowed(address):
            raise ExternalNetworkAccessBlocked(
                "External socket connection blocked by the test network guard"
            )
        return original_connect_ex(sock, address)

    def guarded_sendto(sock: socket.socket, data: Any, *args: Any) -> int:
        address = args[-1] if len(args) > 1 else args[0]
        if not network_address_allowed(address):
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
        if address is not None and not network_address_allowed(address):
            raise ExternalNetworkAccessBlocked(
                "External datagram send blocked by the test network guard"
            )
        return original_sendmsg(sock, buffers, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)
    monkeypatch.setattr(socket.socket, "sendmsg", guarded_sendmsg)

    if allow_anthropic:
        return

    monkeypatch.setattr(
        anthropic,
        "AsyncAnthropic",
        lambda **kwargs: _OfflineAnthropicClient(),
    )
