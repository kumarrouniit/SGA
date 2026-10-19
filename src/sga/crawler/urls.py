import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import SplitResult, urlsplit, urlunsplit

from sga.crawler.errors import DnsRejected, UrlRejected

ALLOWED_HOSTS = frozenset({"guavatrees.com", "www.guavatrees.com"})
AddressResolver = Callable[[str], Awaitable[list[str]]]


def parse_authorized_url(url: str) -> SplitResult:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise UrlRejected("URL is malformed") from exc

    if parsed.scheme.lower() != "https":
        raise UrlRejected("Only HTTPS URLs are permitted")
    if parsed.username is not None or parsed.password is not None:
        raise UrlRejected("URLs with embedded credentials are not permitted")
    if port not in (None, 443):
        raise UrlRejected("Only the default HTTPS port is permitted")
    hostname = parsed.hostname
    if hostname is None or hostname.lower() not in ALLOWED_HOSTS:
        raise UrlRejected("URL host is not authorized")
    if "%" in parsed.netloc or hostname.endswith("."):
        raise UrlRejected("Non-canonical URL hosts are not permitted")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise UrlRejected("IP-literal URLs are not permitted")
    if parsed.fragment:
        parsed = parsed._replace(fragment="")
    return parsed


def canonicalize_url(url: str) -> str:
    parsed = parse_authorized_url(url)
    hostname = parsed.hostname
    if hostname is None:
        raise UrlRejected("URL host is not authorized")
    path = parsed.path or "/"
    return urlunsplit(
        (
            "https",
            hostname.lower(),
            path,
            parsed.query,
            "",
        )
    )


async def system_resolve(hostname: str) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        records = await loop.getaddrinfo(
            hostname,
            443,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            proto=socket.IPPROTO_TCP,
        )
    except OSError as exc:
        raise DnsRejected("Authorized host DNS resolution failed") from exc
    addresses: list[str] = []
    for record in records:
        address = record[4][0]
        if not isinstance(address, str):
            raise DnsRejected("DNS returned an invalid address")
        addresses.append(address)
    return list(dict.fromkeys(addresses))


async def resolve_public_addresses(
    hostname: str,
    resolver: AddressResolver = system_resolve,
) -> list[str]:
    if hostname not in ALLOWED_HOSTS:
        raise UrlRejected("URL host is not authorized")
    try:
        addresses = await resolver(hostname)
    except DnsRejected:
        raise
    except Exception as exc:
        raise DnsRejected("Authorized host DNS resolution failed") from exc
    if not addresses:
        raise DnsRejected("Authorized host has no DNS addresses")

    normalized: list[str] = []
    for address in addresses:
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError as exc:
            raise DnsRejected("DNS returned an invalid address") from exc
        if not parsed_address.is_global:
            raise DnsRejected("DNS returned a non-public address")
        normalized.append(str(parsed_address))
    return list(dict.fromkeys(normalized))
