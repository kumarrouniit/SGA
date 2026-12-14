"""Bounded, read-only URL Inspection for audited property URLs."""

from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from sga.auth.property_access import require_property_assignment
from sga.crawler.urls import active_hosts
from sga.search_console_auth import SearchConsoleAuthError, connection_for

SITES_URL = "https://www.googleapis.com/webmasters/v3/sites"
INSPECT_URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"


def _url_parts(url):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.username is None
            and parts.password is None
            and not parts.fragment
            and parts.port in (None, 443 if parts.scheme == "https" else 80)
        ):
            return parts
    except ValueError:
        pass
    return None


def _covers(site, url):
    page = _url_parts(url)
    if page is None:
        return False
    if site.startswith("sc-domain:"):
        domain = site.removeprefix("sc-domain:").lower()
        return bool(domain) and (
            page.hostname == domain or page.hostname.endswith("." + domain)
        )
    prefix = _url_parts(site)
    return bool(
        prefix
        and prefix.scheme == page.scheme
        and prefix.hostname == page.hostname
        and not prefix.query
        and (page.path or "/").startswith(prefix.path or "/")
    )


def _selected_urls(report, limit):
    audited = dict.fromkeys(report.get("coverage", {}).get("audited_urls", []))
    priority = {}
    for finding in (report.get("technical") or {}).get("findings", []):
        rule = finding.get("rule_id", "")
        if not rule.startswith(("CANONICAL_", "INDEXABILITY_", "META_ROBOTS_")):
            continue
        url = finding.get("affected_url")
        if url in audited:
            rank = 0 if finding.get("status") == "verified" else 1
            priority[url] = min(priority.get(url, 2), rank)
    if report.get("requested_url") in audited:
        priority[report["requested_url"]] = -1
    return sorted(audited, key=lambda url: priority.get(url, 2))[:limit]


def _error(response):
    status = response.status_code
    try:
        error = response.json().get("error") or {}
        reasons = {row.get("reason", "").lower() for row in error.get("errors", [])}
        reasons.add(error.get("status", "").lower())
        reasons.update(
            row.get("reason", "").lower() for row in error.get("details", [])
        )
    except (ValueError, AttributeError, TypeError):
        reasons = set()
    if status == 429 or reasons & {
        "quotaexceeded",
        "dailylimitexceeded",
        "ratelimitexceeded",
        "userratelimitexceeded",
        "resource_exhausted",
        "rate_limit_exceeded",
        "quota_exceeded",
    }:
        return f"Google URL Inspection quota exhausted (HTTP {status}).", True
    if status == 403:
        return (
            "Google denied access (HTTP 403). Check Search Console property permissions, OAuth scope, and API enablement.",
            False,
        )
    return f"Google returned HTTP {status} for the Search Console request.", False


def _fields(response):
    try:
        result = response.json()["inspectionResult"]["indexStatusResult"]
    except (KeyError, TypeError, ValueError):
        return {}
    if not isinstance(result, dict):
        return {}
    fields = {}
    for output, input_name, limit in (
        ("verdict", "verdict", 100),
        ("coverage_state", "coverageState", 500),
        ("last_crawl_time", "lastCrawlTime", 100),
        ("user_canonical", "userCanonical", 2048),
        ("google_canonical", "googleCanonical", 2048),
    ):
        value = result.get(input_name)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            continue
        if output.endswith("_canonical") and _url_parts(value) is None:
            continue
        if output == "last_crawl_time":
            try:
                if datetime.fromisoformat(value).tzinfo is None:
                    continue
            except ValueError:
                continue
        fields[output] = value
    return fields


async def inspect_audited_urls(
    report, requested_url, settings, authorized_hosts, *, transport=None
):
    limit = settings.search_console_inspection_limit
    urls = _selected_urls(report, limit)
    if not limit:
        return {
            "limit": limit,
            "reason": "URL Inspection is disabled by the configured limit.",
            "rows": [],
        }
    if not urls:
        return {
            "limit": limit,
            "reason": "No audited URLs were available for inspection.",
            "rows": [],
        }

    host = urlsplit(requested_url).hostname
    site = settings.search_console_inspection_properties.get(host)
    rows = [
        {
            "url": url,
            "property": site,
            "status": "not_assessed",
            "evidence_reference": f"search_console_inspection.rows[{index}]",
        }
        for index, url in enumerate(urls)
    ]
    allowed = []
    for row in rows:
        parsed = _url_parts(row["url"])
        if not parsed or parsed.hostname not in authorized_hosts:
            row["reason"] = "URL is outside the authorized SGA property."
        else:
            allowed.append(row)

    if not allowed:
        return {"limit": limit, "rows": rows}
    try:
        if host not in authorized_hosts:
            raise SearchConsoleAuthError("URL is outside the authorized SGA property.")
        connection = connection_for(settings, host, site)
        site = connection.site
    except SearchConsoleAuthError as exc:
        for row in allowed:
            row["reason"] = str(exc)
        return {"limit": limit, "rows": rows}

    async with httpx.AsyncClient(
        timeout=10, trust_env=False, transport=transport
    ) as client:
        if not site:
            try:
                response = await connection.request(client, "GET", SITES_URL)
                if not response.is_success:
                    reason, _ = _error(response)
                    properties = []
                else:
                    properties = [
                        entry["siteUrl"]
                        for entry in response.json().get("siteEntry", [])
                        if isinstance(entry.get("siteUrl"), str)
                        and entry.get("permissionLevel")
                        in {"siteOwner", "siteFullUser", "siteRestrictedUser"}
                        and _covers(entry["siteUrl"], requested_url)
                    ]
                    reason = (
                        "No accessible Search Console property covers the audit URL."
                    )
            except SearchConsoleAuthError as exc:
                properties = []
                reason = str(exc)
            except (httpx.RequestError, ValueError, AttributeError, TypeError):
                properties = []
                reason = "Could not read the authorized Search Console property list."
            if not properties:
                for row in allowed:
                    row["reason"] = reason
                return {"limit": limit, "rows": rows}
            site = max(
                properties,
                key=lambda prop: (
                    sum(_covers(prop, row["url"]) for row in allowed),
                    prop.startswith("sc-domain:"),
                    prop,
                ),
            )
        for row in rows:
            row["property"] = site
        stop_reason = None
        for row in allowed:
            if not _covers(site, requested_url) or not _covers(site, row["url"]):
                row["reason"] = "URL is outside the selected Search Console property."
                continue
            if stop_reason:
                row["reason"] = "Skipped after: " + stop_reason
                continue
            try:
                row["inspected_at"] = datetime.now(UTC).isoformat()
                response = await connection.request(
                    client,
                    "POST",
                    INSPECT_URL,
                    json={
                        "siteUrl": site,
                        "inspectionUrl": row["url"],
                        "languageCode": "en-US",
                    },
                )
            except SearchConsoleAuthError as exc:
                stop_reason = row["reason"] = str(exc)
                continue
            except httpx.RequestError as exc:
                row["reason"] = f"URL Inspection request failed ({type(exc).__name__})."
                continue
            if not response.is_success:
                row["reason"], stop = _error(response)
                if stop:
                    stop_reason = row["reason"]
                continue
            fields = _fields(response)
            row.update(fields)
            if fields.get("verdict") not in {"PASS", "PARTIAL", "FAIL", "NEUTRAL"}:
                row["reason"] = "Google returned no usable indexing verdict."
                continue
            row["status"] = "observed"
    return {"limit": limit, "rows": rows}


async def inspect_for_audit(report, requested_url, request):
    settings = request.app.state.settings
    try:
        await require_property_assignment(request, [requested_url])
    except HTTPException as exc:
        reason = f"SGA could not verify the current property assignment (HTTP {exc.status_code})."
        return {
            "limit": settings.search_console_inspection_limit,
            "rows": [
                {"url": url, "status": "not_assessed", "reason": reason}
                for url in _selected_urls(
                    report, settings.search_console_inspection_limit
                )
            ],
            "reason": reason,
        }
    return await inspect_audited_urls(report, requested_url, settings, active_hosts())
