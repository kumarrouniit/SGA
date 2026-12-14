"""Server-side, property-bound Search Console OAuth grants."""

import asyncio
import json
import os
import re
import stat
import time
from pathlib import Path

import httpx
from pydantic import SecretStr

TOKEN_URL = "https://oauth2.googleapis.com/token"
READ_ONLY = "https://www.googleapis.com/auth/webmasters.readonly"
RECONNECT = (
    "Reconnect this property with read-only Search Console access and offline consent. "
    "Save the refresh grant with scripts/connect_search_console.py."
)


class SearchConsoleAuthError(Exception):
    """Only fixed, safe messages may leave the authentication boundary."""


def _valid(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[!-~]+", value))


def read_grants(path: Path):
    try:
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
            ):
                raise SearchConsoleAuthError(
                    "Restrict the Search Console grant file to its owner (chmod 600)."
                )
            data = json.load(stream)
            if not isinstance(data, dict):
                raise TypeError
            return data
    except (OSError, ValueError, TypeError):
        raise SearchConsoleAuthError(
            "Cannot read the private Search Console grants. " + RECONNECT
        ) from None


class Connection:
    def __init__(self, site, grant, access=None):
        self.site = site
        self.access = access
        self.expires = None
        self.lock = asyncio.Lock()
        self.grant = {key: SecretStr(value) for key, value in grant.items()}

    async def _token(self, client, rejected=None):
        async with self.lock:
            if (
                self.access
                and self.access is not rejected
                and (self.expires is None or self.expires > time.monotonic() + 60)
            ):
                return self.access
            if not self.grant:
                raise SearchConsoleAuthError(
                    "Google rejected the access token (HTTP 401). " + RECONNECT
                )
            self.access = None
            started = time.monotonic()
            try:
                response = await client.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        **{
                            key: value.get_secret_value()
                            for key, value in self.grant.items()
                        },
                    },
                )
            except httpx.HTTPError:
                raise SearchConsoleAuthError(
                    "Google OAuth renewal was unreachable. Retry later."
                ) from None
            if response.status_code == 429 or response.status_code >= 500:
                raise SearchConsoleAuthError(
                    "Google OAuth renewal is temporarily unavailable. Retry later."
                )
            try:
                data = response.json()
                if not isinstance(data, dict):
                    raise TypeError
                if data.get("error") == "invalid_client":
                    raise SearchConsoleAuthError(
                        "Google rejected the OAuth client. Check its client ID and secret. "
                        + RECONNECT
                    )
                if data.get("error") == "invalid_grant":
                    raise SearchConsoleAuthError(
                        "The Google refresh grant expired or was revoked. " + RECONNECT
                    )
                if not response.is_success:
                    raise SearchConsoleAuthError(
                        "Google rejected OAuth renewal. " + RECONNECT
                    )
                token = data["access_token"]
                ttl = data["expires_in"]
                if not _valid(token) or type(ttl) is not int or ttl <= 0:
                    raise ValueError
                if data.get("scope", READ_ONLY) != READ_ONLY:
                    raise SearchConsoleAuthError(
                        "The OAuth grant has the wrong scope. " + RECONNECT
                    )
            except (KeyError, ValueError, TypeError):
                raise SearchConsoleAuthError(
                    "Google returned an unusable OAuth response. Retry later."
                ) from None
            self.access = SecretStr(token)
            self.expires = started + ttl
            return self.access

    async def request(self, client, method, url, **kwargs):
        token = await self._token(client)
        for attempt in range(2):
            if not _valid(token.get_secret_value()):
                raise SearchConsoleAuthError(
                    "Invalid Search Console credential. " + RECONNECT
                )
            result = await client.request(
                method,
                url,
                headers={"Authorization": "Bearer " + token.get_secret_value()},
                **kwargs,
            )
            if result.status_code != 401:
                return result
            if attempt:
                if self.access is token:
                    self.access = None
                raise SearchConsoleAuthError(
                    "Google rejected the renewed token (HTTP 401). " + RECONNECT
                )
            token = await self._token(client, rejected=token)


def connection_for(settings, host, site):
    path = settings.search_console_grants_file
    if path is None:
        if not settings.search_console_access_token:
            raise SearchConsoleAuthError(
                "Search Console access token is not configured. " + RECONNECT
            )
        return Connection(site, {}, settings.search_console_access_token)
    grants = read_grants(path).get(host)
    if not isinstance(grants, dict) or not grants:
        raise SearchConsoleAuthError(
            "No Search Console grant for this website. " + RECONNECT
        )
    if not site and len(grants) == 1:
        site = next(iter(grants))
    if not site:
        raise SearchConsoleAuthError(
            "Select the exact Search Console property in SGA_SEARCH_CONSOLE_INSPECTION_PROPERTIES."
        )
    grant = grants.get(site)
    if (
        not isinstance(grant, dict)
        or set(grant) != {"client_id", "client_secret", "refresh_token"}
        or not all(map(_valid, grant.values()))
    ):
        raise SearchConsoleAuthError(
            "Missing or invalid Search Console grant for this property. " + RECONNECT
        )
    key = (host, site)
    cached = settings._search_console_connections.get(key)
    if cached is None or any(
        cached.grant[k].get_secret_value() != v for k, v in grant.items()
    ):
        cached = Connection(site, grant)
        settings._search_console_connections[key] = cached
    return cached
