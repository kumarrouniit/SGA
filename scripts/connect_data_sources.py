"""Configure private provider credentials without printing secrets."""

import argparse
import getpass
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pagespeed", action="store_true")
    parser.add_argument("--dataforseo", action="store_true")
    parser.add_argument(
        "--four-markets", action="store_true", help="US, India, UAE and Saudi Arabia"
    )
    args = parser.parse_args()
    if not (args.pagespeed or args.dataforseo):
        parser.error("Choose --pagespeed or --dataforseo")
    if not os.isatty(0):
        parser.error("Run this in your private interactive terminal")
    values = {}
    if args.pagespeed:
        values["SGA_PAGESPEED_API_KEY"] = getpass.getpass(
            "Google PageSpeed API key: "
        ).strip()
    if args.dataforseo:
        values["SGA_DATAFORSEO_LOGIN"] = getpass.getpass(
            "DataForSEO API login: "
        ).strip()
        values["SGA_DATAFORSEO_PASSWORD"] = getpass.getpass(
            "DataForSEO API password: "
        ).strip()
        raw = (
            "2840,2356,2784,2682"
            if args.four_markets
            else input(
                "Search location codes, comma-separated (maximum four): "
            ).strip()
        )
        parts = raw.split(",")
        if not 1 <= len(parts) <= 4 or any(
            not p.strip().isdecimal() or int(p) < 1 for p in parts
        ):
            parser.error("Use one to four positive location codes")
        locations = list(dict.fromkeys(int(p.strip()) for p in parts))
        values["SGA_DATAFORSEO_LOCATION_CODES"] = json.dumps(
            locations, separators=(",", ":")
        )
        print(
            f"Markets: {locations}. Each automatic audit can make up to {2 * len(locations)} billable competitor requests (one domain-overlap lookup and at most one service-search fallback per market) and one 100-record backlink request. Provider prices, balance and API access apply. No paid retries are made."
        )
        if input("Type ENABLE to permit these paid requests: ").strip() != "ENABLE":
            parser.error("Paid requests were not enabled; no settings saved")
        values["SGA_DATAFORSEO_PAID_REQUESTS_ENABLED"] = "true"
    for key, value in values.items():
        if key == "SGA_DATAFORSEO_LOCATION_CODES":
            continue
        if not value or any(
            char
            not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._@+/=:"
            for char in value
        ):
            parser.error(
                "A credential is empty or contains unsupported characters; no settings saved"
            )
    path = Path(__file__).resolve().parents[1] / ".env"
    lines = path.read_text().splitlines() if path.exists() else []
    lines = [line for line in lines if line.partition("=")[0].strip() not in values]
    lines.extend(key + "=" + value for key, value in values.items())
    temporary = path.with_name(".env.connecting")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w") as stream:
            stream.write("\n".join(lines) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(
        "Connection settings saved privately. Restart SGA: launchctl kickstart -k gui/$(id -u)/com.sga.private"
    )


if __name__ == "__main__":
    main()
