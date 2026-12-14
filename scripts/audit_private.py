"""Log in locally, run a bounded SEO workflow, and save its JSON report."""

import argparse
import getpass
import json
import ssl
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="An already enrolled and authorized HTTPS URL")
    parser.add_argument("--login", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-pages", type=int, choices=range(1, 11), default=10)
    parser.add_argument(
        "--cert",
        type=Path,
        default=Path.home() / ".config/sga/local-tls/localhost-cert.pem",
    )
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("output must be a new file in an existing directory")
    context = ssl.create_default_context(cafile=str(args.cert))
    origin = "https://127.0.0.1:8000"
    password = getpass.getpass("Administrator/operator password: ")
    with httpx.Client(
        base_url=origin,
        verify=context,
        trust_env=False,
        headers={"Origin": origin},
        timeout=120,
    ) as client:
        try:
            response = client.post(
                "/api/v1/auth/login",
                json={
                    "login_name": args.login,
                    "password": password,
                },
            )
            del password
            if response.status_code != 200:
                raise SystemExit(f"Login failed (HTTP {response.status_code}).")
            token = client.cookies.get("__Host-sga_csrf")
            if not token:
                raise SystemExit("The server did not issue a secure CSRF cookie.")
            client.headers["X-CSRF-Token"] = token
            response = client.post(
                "/api/v1/seo/audit",
                json={
                    "crawl_request": {
                        "url": args.url,
                        "max_pages": args.max_pages,
                        "max_depth": 1,
                    },
                },
            )
            if response.status_code != 200:
                raise SystemExit(
                    f"Audit failed (HTTP {response.status_code}); check property enrollment and server configuration."
                )
            report = response.json()
            with args.output.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2, ensure_ascii=False)
                output.write("\n")
            print(
                f"Audit {report['status']}: {report['pages_collected']} pages. Report: {args.output.resolve()}"
            )
        except httpx.HTTPError:
            raise SystemExit(
                "Local HTTPS request failed; verify the service and certificate."
            ) from None
        finally:
            if "X-CSRF-Token" in client.headers:
                try:
                    client.post("/api/v1/auth/logout")
                except httpx.HTTPError:
                    pass


if __name__ == "__main__":
    main()
