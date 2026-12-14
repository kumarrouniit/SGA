"""Install an offline Search Console grant without putting secrets in arguments."""

import argparse
import asyncio
import fcntl
import getpass
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from sga.config import Settings
from sga.search_console_auth import Connection, SearchConsoleAuthError, read_grants
from sga.search_console_inspection import SITES_URL, _covers


def save(path, host, site, grant):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_grants(path) if path.exists() else {}
        data.setdefault(host, {})[site] = grant
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, delete=False
        ) as temp:
            try:
                json.dump(data, temp)
                temp.flush()
                os.fsync(temp.fileno())
                os.replace(temp.name, path)
            finally:
                Path(temp.name).unlink(missing_ok=True)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("host")
    parser.add_argument("site")
    parser.add_argument("client_file", type=Path)
    args = parser.parse_args()
    path = Settings().search_console_grants_file
    if (
        not path
        or not path.is_absolute()
        or path.resolve().is_relative_to(Path(__file__).resolve().parents[1])
    ):
        sys.exit(
            "Set SGA_SEARCH_CONSOLE_GRANTS_FILE to a private absolute path outside the repository."
        )
    if not sys.stdin.isatty():
        sys.exit("Use an interactive terminal for hidden credential input.")
    target = "https://" + args.host + "/"
    if not args.site.startswith("sc-domain:"):
        prefix = urlsplit(args.site)
        target = prefix.scheme + "://" + args.host + (prefix.path or "/")
    if urlsplit(target).hostname != args.host or not _covers(args.site, target):
        sys.exit("Choose a Search Console property covering the website.")
    config = json.loads(args.client_file.read_text())
    client = config.get("web") or config["installed"]
    grant = {
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "refresh_token": getpass.getpass(
            "Read-only Google refresh token (hidden): "
        ).strip(),
    }
    await verify_and_save(path, args.host, args.site, grant)


async def verify_and_save(path, host, site, grant):
    connection = Connection(site, grant)
    async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
        response = await connection.request(
            http, "GET", SITES_URL + "/" + quote(site, safe="")
        )
        if not response.is_success or response.json().get("permissionLevel") not in {
            "siteOwner",
            "siteFullUser",
            "siteRestrictedUser",
        }:
            sys.exit("Check the Google account's permission for this property.")
    save(path, host, site, grant)
    print("Verified and saved the private Search Console grant.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SearchConsoleAuthError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
        sys.exit(
            "Could not verify or save the grant. Check the client file, network and private path."
        )
