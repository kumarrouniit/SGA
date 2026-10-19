import ipaddress
import threading
from collections.abc import Iterable
from itertools import cycle

import httpcore
import httpx
from httpcore._backends.anyio import AnyIOBackend

from sga.crawler.errors import DnsRejected


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connect to DNS-validated IPs while retaining the original TLS hostname."""

    def __init__(self) -> None:
        self._backend: httpcore.AsyncNetworkBackend = AnyIOBackend()
        self._pins: dict[str, tuple[str, ...]] = {}
        self._lock = threading.Lock()

    def set_pins(self, hostname: str, addresses: Iterable[str]) -> None:
        safe_addresses: list[str] = []
        for value in addresses:
            address = ipaddress.ip_address(value)
            if not address.is_global:
                raise DnsRejected("Cannot pin a non-public IP address")
            safe_addresses.append(str(address))
        if not safe_addresses:
            raise DnsRejected("Cannot pin an empty DNS address set")
        with self._lock:
            self._pins[hostname] = tuple(safe_addresses)

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        with self._lock:
            addresses = self._pins.get(host)
        if not addresses:
            raise httpcore.ConnectError("No validated DNS pin is available")
        address = next(cycle(addresses))
        return await self._backend.connect_tcp(
            address,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix socket connections are not permitted")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class PinnedHttpxTransport(httpx.AsyncHTTPTransport):
    def __init__(self, max_connections: int = 2) -> None:
        super().__init__(
            trust_env=False,
            proxy=None,
            limits=httpx.Limits(
                max_connections=max_connections,
                max_keepalive_connections=max_connections,
                keepalive_expiry=15,
            ),
            retries=0,
            http1=True,
            http2=False,
        )
        self.pinned_backend = PinnedNetworkBackend()
        self._pool._network_backend = self.pinned_backend
