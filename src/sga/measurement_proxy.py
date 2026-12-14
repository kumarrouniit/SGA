"""Disposable HTTPS tunnel proxy that pins only public DNS destinations."""

import asyncio
import ipaddress

from sga.crawler.errors import DnsRejected
from sga.crawler.urls import system_resolve


class MeasurementProxy:
    def __init__(self, resolver=system_resolve):
        self.resolver = resolver
        self.tasks = set()
        self.count = 0
        self.slots = asyncio.Semaphore(32)

    async def __aenter__(self):
        self.server = await asyncio.start_server(
            self.handle, "127.0.0.1", 0, limit=8192
        )
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *args):
        self.server.close()
        await self.server.wait_closed()
        pending = list(self.tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def addresses(self, hostname):
        if (
            not hostname
            or len(hostname) > 253
            or hostname.endswith(".")
            or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in hostname)
        ):
            raise ValueError("Invalid tunnel hostname")
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            raise ValueError("IP literal tunnels are forbidden")
        addresses = await self.resolver(hostname)
        if not addresses or any(
            not ipaddress.ip_address(address).is_global for address in addresses
        ):
            raise ValueError("Non-public DNS destination")
        return addresses

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        remote = None
        try:
            self.count += 1
            if self.count > 1000:
                return
            async with self.slots, asyncio.timeout(160):
                header = await reader.readuntil(b"\r\n\r\n")
                method, target, _ = (
                    header.split(b"\r\n", 1)[0].decode("ascii").split(" ")
                )
                hostname, port = target.rsplit(":", 1)
                if method != "CONNECT" or port != "443":
                    raise ValueError("Only HTTPS tunnels are permitted")
                addresses = await self.addresses(hostname.lower())
                for address in addresses:
                    try:
                        remote_reader, remote = await asyncio.wait_for(
                            asyncio.open_connection(address, 443), timeout=5
                        )
                        break
                    except OSError:
                        continue
                if remote is None:
                    raise ValueError("Public destination unavailable")
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()

                async def relay(source, target):
                    while chunk := await source.read(65536):
                        target.write(chunk)
                        await target.drain()
                    target.close()

                await asyncio.gather(
                    relay(reader, remote), relay(remote_reader, writer)
                )
        except (
            ValueError,
            DnsRejected,
            OSError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            if not writer.is_closing():
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
        finally:
            if remote:
                remote.close()
            writer.close()
            self.tasks.discard(task)
