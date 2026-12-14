import asyncio
import json
import logging
from urllib.parse import parse_qs

import httpx
import pytest

from sga.config import Settings
from sga.markdown_report import render_markdown
from sga.search_console_auth import TOKEN_URL, connection_for
from sga.search_console_inspection import inspect_audited_urls

HOST = "example.org"
ROOT = "https://example.org/"
SITE = "sc-domain:example.org"
GRANT = {
    "client_id": "id",
    "client_secret": "private-client",
    "refresh_token": "private-refresh",
}


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "grants.json"
    path.write_text(json.dumps({HOST: {SITE: GRANT}}))
    path.chmod(0o600)
    return Settings(
        _env_file=None,
        search_console_grants_file=path,
        search_console_access_token="private-legacy",
    )


async def inspect(settings, handler, host=HOST):
    root = f"https://{host}/"
    return await inspect_audited_urls(
        {"coverage": {"audited_urls": [root]}},
        root,
        settings,
        {host},
        transport=httpx.MockTransport(handler),
    )


def success():
    return httpx.Response(
        200, json={"inspectionResult": {"indexStatusResult": {"verdict": "PASS"}}}
    )


@pytest.mark.asyncio
async def test_expiry_renewal_and_shutdown(settings):
    issued = []

    def handler(req):
        if str(req.url) == TOKEN_URL:
            assert "authorization" not in req.headers
            assert parse_qs(req.content.decode())["refresh_token"] == [
                "private-refresh"
            ]
            issued.append(f"private-access-{len(issued)}")
            return httpx.Response(
                200, json={"access_token": issued[-1], "expires_in": 3600}
            )
        assert req.headers["authorization"] == "Bearer " + issued[-1]
        return success()

    await asyncio.gather(inspect(settings, handler), inspect(settings, handler))
    assert len(issued) == 1
    connection_for(settings, HOST, SITE).expires = 0
    assert (await inspect(settings, handler))["rows"][0]["status"] == "observed"
    assert len(issued) == 2
    restarted = Settings(
        _env_file=None, search_console_grants_file=settings.search_console_grants_file
    )
    assert (await inspect(restarted, handler))["rows"][0]["status"] == "observed"
    assert len(issued) == 3
    assert "private-access" not in settings.search_console_grants_file.read_text()
    assert "private-" not in settings.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_status", [200, 401])
async def test_one_refresh_on_401(settings, retry_status):
    requests = []

    def handler(req):
        if str(req.url) == TOKEN_URL:
            requests.append("refresh")
            return httpx.Response(
                200,
                json={"access_token": f"private-{len(requests)}", "expires_in": 3600},
            )
        requests.append("inspection")
        if len(requests) == 2 or retry_status == 401:
            return httpx.Response(401, text="private-error")
        return success()

    row = (await inspect(settings, handler))["rows"][0]
    assert requests == ["refresh", "inspection", "refresh", "inspection"]
    if retry_status == 401:
        assert "Reconnect" in row["reason"] and "HTTP 401" in row["reason"]
    else:
        assert row["status"] == "observed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,reason",
    [
        ("invalid_grant", "revoked"),
        ("invalid_client", "client ID"),
        ("denied", "403"),
        ("unavailable", "Retry later"),
    ],
)
async def test_auth_errors_are_safe(settings, error, reason, caplog):
    caplog.set_level(logging.DEBUG)

    def handler(req):
        if str(req.url) == TOKEN_URL:
            if error == "denied":
                return httpx.Response(
                    200, json={"access_token": "private-access", "expires_in": 3600}
                )
            return httpx.Response(
                503 if error == "unavailable" else 400,
                json={"error": error, "error_description": "private-error"},
            )
        return httpx.Response(403, text="private-error")

    result = await inspect(settings, handler)
    row = result["rows"][0]
    assert row["status"] == "not_assessed" and reason in row["reason"]
    report = {"coverage": {"audited_urls": [ROOT]}, "search_console_inspection": result}
    markdown = render_markdown(
        {"report": report, "requested_url": ROOT, "run_id": "fixture"}
    )
    assert reason in markdown
    assert "private-" not in markdown + repr(result) + caplog.text + repr(settings)


@pytest.mark.asyncio
async def test_isolation_and_legacy_rejection(settings):
    def unexpected(req):
        pytest.fail("No cross-property credential fallback")

    assert (
        "No Search Console grant"
        in (await inspect(settings, unexpected, "other.org"))["rows"][0]["reason"]
    )
    settings.search_console_inspection_properties = {HOST: ROOT}
    assert (
        "invalid Search Console grant"
        in (await inspect(settings, unexpected))["rows"][0]["reason"]
    )
    path = settings.search_console_grants_file
    path.chmod(0o644)
    assert "chmod 600" in (await inspect(settings, unexpected))["rows"][0]["reason"]
    legacy = Settings(_env_file=None, search_console_access_token="private-legacy")
    calls = []

    def denied(req):
        calls.append(req.method)
        return httpx.Response(401)

    row = (await inspect(legacy, denied))["rows"][0]
    assert calls == ["GET"] and "Reconnect" in row["reason"] and "401" in row["reason"]


@pytest.mark.asyncio
async def test_properties_keep_independent_tokens_and_reload_rotated_grants(settings):
    path = settings.search_console_grants_file
    grants = json.loads(path.read_text())
    grants[HOST][ROOT] = {**GRANT, "refresh_token": "prefix"}
    grants["other.org"] = {"sc-domain:other.org": {**GRANT, "refresh_token": "other"}}
    path.write_text(json.dumps(grants))
    issued = []

    def handler(req):
        if str(req.url) == TOKEN_URL:
            refresh = parse_qs(req.content.decode())["refresh_token"][0]
            issued.append(refresh)
            return httpx.Response(
                200, json={"access_token": "new-" + refresh, "expires_in": 3600}
            )
        site = json.loads(req.content)["siteUrl"]
        expected = {
            "sc-domain:other.org": "other",
            SITE: "private-refresh",
            ROOT: grants[HOST][ROOT]["refresh_token"],
        }
        assert req.headers["authorization"] == "Bearer new-" + expected[site]
        return success()

    for site in [ROOT, SITE, ROOT]:
        settings.search_console_inspection_properties = {HOST: site}
        await inspect(settings, handler)
    await inspect(settings, handler, "other.org")
    grants[HOST][ROOT]["refresh_token"] = "rotated"
    path.write_text(json.dumps(grants))
    await inspect(settings, handler)
    assert issued == ["prefix", "private-refresh", "other", "rotated"]


@pytest.mark.asyncio
async def test_history_refreshes_once_and_sanitizes_renewal_error(settings):
    from fastapi import HTTPException

    from sga.search_console_history import SearchConsoleRefresh, fetch_daily_rows

    payload = SearchConsoleRefresh(
        site_url=SITE, start_date="2026-11-01", end_date="2026-11-02"
    )
    connection = connection_for(settings, HOST, SITE)
    calls = []

    def handler(req):
        calls.append(str(req.url))
        if len(calls) == 1:
            return httpx.Response(
                200, json={"access_token": "private-access", "expires_in": 3600}
            )
        if str(req.url) == TOKEN_URL:
            return httpx.Response(
                400,
                json={"error": "invalid_grant", "error_description": "private-refresh"},
            )
        return httpx.Response(401)

    with pytest.raises(HTTPException) as exc:
        await fetch_daily_rows(payload, connection, httpx.MockTransport(handler))
    assert (
        len(calls) == 3
        and "Reconnect" in exc.value.detail
        and "private-" not in exc.value.detail
    )


@pytest.mark.asyncio
async def test_private_grant_survives_service_settings_reload(tmp_path, monkeypatch):
    from pathlib import Path

    from sga.config import get_settings

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts.connect_search_console import save

    path = tmp_path / "private" / "grants.json"
    save(path, HOST, SITE, GRANT)
    save(path, "other.org", "sc-domain:other.org", {**GRANT, "refresh_token": "second"})
    assert path.stat().st_mode & 0o777 == 0o600
    assert set(json.loads(path.read_text())) == {HOST, "other.org"}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SGA_SEARCH_CONSOLE_GRANTS_FILE", str(path))
    calls = []

    def handler(req):
        if str(req.url) == TOKEN_URL:
            calls.append("renew")
            return httpx.Response(
                200, json={"access_token": "private-session", "expires_in": 3600}
            )
        return success()

    try:
        for _ in range(2):
            get_settings.cache_clear()
            for _ in range(2):
                assert (await inspect(get_settings(), handler))["rows"][0][
                    "status"
                ] == "observed"
        assert calls == ["renew", "renew"]
    finally:
        get_settings.cache_clear()
