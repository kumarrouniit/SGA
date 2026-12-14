"""Start SGA's private, single-worker HTTPS deployment on this Mac."""

import argparse
import os
from pathlib import Path

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--enable-crawler", action="store_true")
    tls = Path.home() / ".config/sga/local-tls"
    parser.add_argument("--cert", type=Path, default=tls / "localhost-cert.pem")
    parser.add_argument("--key", type=Path, default=tls / "localhost-key.pem")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    if not args.cert.is_file() or not args.key.is_file():
        parser.error("local TLS certificate and private key must exist")
    if args.key.stat().st_mode & 0o077:
        parser.error("TLS private key must not be accessible to group or other users")
    if args.enable_crawler:
        os.environ["SGA_CRAWLER_ENABLED"] = "true"

    from sga.config import get_settings

    settings = get_settings()
    if settings.database_url is None:
        parser.error("SGA_DATABASE_URL must be configured")
    if not settings.auth_cookie_secure or settings.auth_allow_insecure_dev:
        parser.error(
            "private deployment requires secure cookies and insecure dev disabled"
        )
    if f"127.0.0.1:{args.port}" not in settings.auth_allowed_hosts:
        parser.error("loopback host/port must be in SGA_AUTH_ALLOWED_HOSTS")
    if f"https://127.0.0.1:{args.port}" not in settings.auth_allowed_origins:
        parser.error("HTTPS loopback origin must be in SGA_AUTH_ALLOWED_ORIGINS")
    uvicorn.run(
        "sga.main:app",
        host="127.0.0.1",
        port=args.port,
        workers=1,
        proxy_headers=False,
        ssl_certfile=str(args.cert),
        ssl_keyfile=str(args.key),
    )


if __name__ == "__main__":
    main()
