import asyncio
import ipaddress
import shutil
import ssl
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpcore
import pytest
from httpcore._backends.anyio import AnyIOBackend

from sga.crawler.urls import resolve_public_addresses

TLS_HOSTNAME = "guavatrees.com"
TEST_PIN = "8.8.8.8"


@runtime_checkable
class _SocketHandle(Protocol):
    def fileno(self) -> int: ...


@dataclass(frozen=True)
class _Certificate:
    certificate: Path
    private_key: Path


@dataclass(frozen=True)
class _CertificateBundle:
    trusted_ca: Path
    matching: _Certificate
    mismatched: _Certificate
    untrusted_ca: Path
    untrusted: _Certificate
    expired: _Certificate


@dataclass
class _Trace:
    received_tcp_origins: list[tuple[str, int]] = field(default_factory=list)
    mapped_pinned_destinations: list[tuple[str, int]] = field(default_factory=list)
    tls_server_hostnames: list[str | None] = field(default_factory=list)
    server_sni: list[str | None] = field(default_factory=list)
    raw_socket: _SocketHandle | None = None
    socket_fd_after_tls_failure: int | None = None
    socket_fds_after_close: list[int] = field(default_factory=list)


def _run_openssl(openssl: str, *arguments: str) -> None:
    result = subprocess.run(
        [openssl, *arguments],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if result.returncode:
        raise RuntimeError(
            f"OpenSSL command failed ({result.returncode}): {result.stderr.strip()}"
        )


def _create_ca(openssl: str, directory: Path, label: str) -> tuple[Path, Path]:
    key = directory / f"{label}-ca.key"
    certificate = directory / f"{label}-ca.pem"
    _run_openssl(
        openssl,
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-sha256",
        "-keyout",
        str(key),
        "-out",
        str(certificate),
        "-days",
        "2",
        "-subj",
        f"/CN=SGA temporary {label} test CA",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    return certificate, key


def _create_ca_database(directory: Path, certificate: Path, private_key: Path) -> Path:
    directory.mkdir()
    new_certificates = directory / "newcerts"
    new_certificates.mkdir()
    (directory / "index.txt").write_text("", encoding="ascii")
    (directory / "serial").write_text("1000\n", encoding="ascii")
    config = directory / "ca.cnf"
    config.write_text(
        "\n".join(
            (
                "[ ca ]",
                "default_ca = CA_default",
                "[ CA_default ]",
                f"database = {directory / 'index.txt'}",
                f"new_certs_dir = {new_certificates}",
                f"certificate = {certificate}",
                f"private_key = {private_key}",
                f"serial = {directory / 'serial'}",
                "default_md = sha256",
                "policy = policy_any",
                "unique_subject = no",
                "copy_extensions = copy",
                "x509_extensions = server_cert",
                "[ policy_any ]",
                "commonName = supplied",
                "[ server_cert ]",
                "basicConstraints = critical,CA:FALSE",
                "keyUsage = critical,digitalSignature,keyEncipherment",
                "extendedKeyUsage = serverAuth",
                "",
            )
        ),
        encoding="ascii",
    )
    return config


def _issue_certificate(
    openssl: str,
    directory: Path,
    config: Path,
    hostname: str,
    label: str,
    *,
    expired: bool = False,
) -> _Certificate:
    key = directory / f"{label}.key"
    request = directory / f"{label}.csr"
    certificate = directory / f"{label}.pem"
    _run_openssl(
        openssl,
        "req",
        "-new",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-sha256",
        "-keyout",
        str(key),
        "-out",
        str(request),
        "-subj",
        f"/CN={hostname}",
        "-addext",
        f"subjectAltName=DNS:{hostname}",
    )
    arguments = [
        "ca",
        "-batch",
        "-config",
        str(config),
        "-in",
        str(request),
        "-out",
        str(certificate),
        "-extensions",
        "server_cert",
    ]
    if expired:
        arguments.extend(
            ("-startdate", "20200101000000Z", "-enddate", "20200102000000Z")
        )
    else:
        arguments.extend(("-days", "2"))
    _run_openssl(openssl, *arguments)
    return _Certificate(certificate, key)


@pytest.fixture(scope="module")
def test_certificates(tmp_path_factory: pytest.TempPathFactory) -> _CertificateBundle:
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip(
            "OpenSSL executable is required to generate temporary test certificates"
        )

    directory = tmp_path_factory.mktemp("crawler-tls-certificates")
    trusted_certificate, trusted_key = _create_ca(openssl, directory, "trusted")
    trusted_config = _create_ca_database(
        directory / "trusted-ca",
        trusted_certificate,
        trusted_key,
    )
    matching = _issue_certificate(
        openssl,
        directory,
        trusted_config,
        TLS_HOSTNAME,
        "matching",
    )
    mismatched = _issue_certificate(
        openssl,
        directory,
        trusted_config,
        "other.test",
        "mismatched",
    )
    expired = _issue_certificate(
        openssl,
        directory,
        trusted_config,
        TLS_HOSTNAME,
        "expired",
        expired=True,
    )

    untrusted_ca, untrusted_key = _create_ca(openssl, directory, "untrusted")
    untrusted_config = _create_ca_database(
        directory / "untrusted-ca",
        untrusted_ca,
        untrusted_key,
    )
    untrusted = _issue_certificate(
        openssl,
        directory,
        untrusted_config,
        TLS_HOSTNAME,
        "untrusted-leaf",
    )
    return _CertificateBundle(
        trusted_ca=trusted_certificate,
        matching=matching,
        mismatched=mismatched,
        untrusted_ca=untrusted_ca,
        untrusted=untrusted,
        expired=expired,
    )


class _TrackingStream(httpcore.AsyncNetworkStream):
    def __init__(self, stream: httpcore.AsyncNetworkStream, trace: _Trace) -> None:
        self._stream = stream
        self._trace = trace

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return await self._stream.read(max_bytes, timeout)

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        await self._stream.write(buffer, timeout)

    async def aclose(self) -> None:
        await self._stream.aclose()
        raw_socket = self._trace.raw_socket
        if raw_socket is not None:
            self._trace.socket_fds_after_close.append(raw_socket.fileno())

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self._trace.tls_server_hostnames.append(server_hostname)
        try:
            secured_stream = await self._stream.start_tls(
                ssl_context,
                server_hostname,
                timeout,
            )
        except BaseException:
            raw_socket = self._trace.raw_socket
            if raw_socket is not None:
                self._trace.socket_fd_after_tls_failure = raw_socket.fileno()
            raise
        return _TrackingStream(secured_stream, self._trace)

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


class _LoopbackMappedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, hostname: str, pinned_address: str, local_port: int) -> None:
        self.hostname = hostname
        self.pinned_address = pinned_address
        self.local_port = local_port
        self._backend = AnyIOBackend()
        self.trace = _Trace()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if host != self.hostname or port != 443:
            raise httpcore.ConnectError("TLS test connector rejected unexpected origin")
        if not ipaddress.ip_address(self.pinned_address).is_global:
            raise httpcore.ConnectError("TLS test connector requires a public test pin")
        self.trace.received_tcp_origins.append((host, port))
        self.trace.mapped_pinned_destinations.append((self.pinned_address, port))
        stream = await self._backend.connect_tcp(
            "127.0.0.1",
            self.local_port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )
        raw_socket = stream.get_extra_info("socket")
        if isinstance(raw_socket, _SocketHandle):
            self.trace.raw_socket = raw_socket
        return _TrackingStream(stream, self.trace)

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError(
            "Unix sockets are disabled in the TLS test connector"
        )

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


@dataclass(frozen=True)
class _HandshakeResult:
    status: int | None
    body: bytes | None
    error: Exception | None
    trace: _Trace
    ssl_context: ssl.SSLContext


async def _perform_handshake(
    certificate: _Certificate,
    trusted_ca: Path,
    hostname: str,
) -> _HandshakeResult:
    async def controlled_resolver(requested_hostname: str) -> list[str]:
        assert requested_hostname == TLS_HOSTNAME
        return [TEST_PIN]

    pinned_addresses = await resolve_public_addresses(
        TLS_HOSTNAME,
        controlled_resolver,
    )
    assert pinned_addresses == [TEST_PIN]

    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(
        certfile=str(certificate.certificate),
        keyfile=str(certificate.private_key),
    )
    server_sni: list[str | None] = []
    server_context.set_servername_callback(
        lambda _ssl, server_name, _context: server_sni.append(server_name)
    )

    async def respond(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
            )
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, ssl.SSLError):
                pass

    server = await asyncio.start_server(respond, "127.0.0.1", 0, ssl=server_context)
    server_socket = server.sockets[0]
    assert server_socket.getsockname()[0] == "127.0.0.1"
    local_port = int(server_socket.getsockname()[1])

    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_context.load_verify_locations(cafile=str(trusted_ca))
    assert client_context.verify_mode == ssl.CERT_REQUIRED
    assert client_context.check_hostname

    backend = _LoopbackMappedBackend(TLS_HOSTNAME, pinned_addresses[0], local_port)
    pool = httpcore.AsyncConnectionPool(
        ssl_context=client_context,
        max_connections=1,
        max_keepalive_connections=0,
        retries=0,
        network_backend=backend,
    )
    status: int | None = None
    body: bytes | None = None
    error: Exception | None = None
    try:
        try:
            response = await pool.request("GET", f"https://{hostname}/tls-test")
            status = response.status
            body = await response.aread()
        except httpcore.ConnectError as exc:
            error = exc
    finally:
        await pool.aclose()
        server.close()
        await server.wait_closed()
    backend.trace.server_sni.extend(server_sni)
    return _HandshakeResult(status, body, error, backend.trace, client_context)


@pytest.mark.parametrize(
    ("hostname", "port", "pinned_address"),
    (
        ("attacker.invalid", 443, TEST_PIN),
        (TLS_HOSTNAME, 443, "127.0.0.1"),
        (TLS_HOSTNAME, 444, TEST_PIN),
    ),
)
def test_tls_test_connector_rejects_destinations_outside_fixture_scope(
    hostname: str,
    port: int,
    pinned_address: str,
) -> None:
    backend = _LoopbackMappedBackend(TLS_HOSTNAME, pinned_address, 1)

    async def attempt_connection() -> None:
        with pytest.raises(httpcore.ConnectError):
            await backend.connect_tcp(hostname, port)

    asyncio.run(attempt_connection())
    assert backend.trace.received_tcp_origins == []
    assert backend.trace.mapped_pinned_destinations == []


def test_trusted_matching_certificate_succeeds_and_preserves_sni(
    test_certificates: _CertificateBundle,
) -> None:
    result = asyncio.run(
        _perform_handshake(
            test_certificates.matching,
            test_certificates.trusted_ca,
            TLS_HOSTNAME,
        )
    )

    assert result.error is None
    assert result.status == 200
    assert result.body == b"ok"
    assert result.trace.received_tcp_origins == [(TLS_HOSTNAME, 443)]
    assert result.trace.mapped_pinned_destinations == [(TEST_PIN, 443)]
    assert result.trace.tls_server_hostnames == [TLS_HOSTNAME]
    assert result.trace.server_sni == [TLS_HOSTNAME]
    assert result.ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert result.ssl_context.check_hostname
    assert result.trace.raw_socket is not None
    assert result.trace.raw_socket.fileno() == -1


def test_trusted_certificate_for_wrong_hostname_is_rejected(
    test_certificates: _CertificateBundle,
) -> None:
    result = asyncio.run(
        _perform_handshake(
            test_certificates.mismatched,
            test_certificates.trusted_ca,
            TLS_HOSTNAME,
        )
    )

    assert isinstance(result.error, httpcore.ConnectError)
    assert "Hostname mismatch" in str(result.error)
    assert result.trace.received_tcp_origins == [(TLS_HOSTNAME, 443)]
    assert result.trace.mapped_pinned_destinations == [(TEST_PIN, 443)]
    assert result.trace.tls_server_hostnames == [TLS_HOSTNAME]
    assert result.trace.server_sni == [TLS_HOSTNAME]
    assert result.trace.socket_fd_after_tls_failure == -1


def test_untrusted_certificate_authority_is_rejected(
    test_certificates: _CertificateBundle,
) -> None:
    result = asyncio.run(
        _perform_handshake(
            test_certificates.untrusted,
            test_certificates.trusted_ca,
            TLS_HOSTNAME,
        )
    )

    assert isinstance(result.error, httpcore.ConnectError)
    assert "CERTIFICATE_VERIFY_FAILED" in str(result.error)
    assert result.trace.tls_server_hostnames == [TLS_HOSTNAME]
    assert result.trace.server_sni == [TLS_HOSTNAME]
    assert result.trace.socket_fd_after_tls_failure == -1


def test_expired_certificate_is_rejected(
    test_certificates: _CertificateBundle,
) -> None:
    result = asyncio.run(
        _perform_handshake(
            test_certificates.expired,
            test_certificates.trusted_ca,
            TLS_HOSTNAME,
        )
    )

    assert isinstance(result.error, httpcore.ConnectError)
    assert "certificate has expired" in str(result.error).lower()
    assert result.trace.tls_server_hostnames == [TLS_HOSTNAME]
    assert result.trace.server_sni == [TLS_HOSTNAME]
    assert result.trace.socket_fd_after_tls_failure == -1
