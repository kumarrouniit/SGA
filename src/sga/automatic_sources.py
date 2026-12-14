"""Server-side collection for automatic dashboard specialists."""

import json
from datetime import UTC, datetime

import httpx

from sga.crawler.urls import canonicalize_url
from sga.performance.schemas import PerformanceAuditRequest, PerformanceEvidenceSource


class SourceUnavailable(Exception):
    pass


async def pagespeed_input(url, settings, transport=None):
    url = canonicalize_url(url)
    params = {"url": url, "strategy": "mobile", "category": "performance"}
    if settings.pagespeed_api_key:
        params["key"] = settings.pagespeed_api_key.get_secret_value()
    # The endpoint is fixed. Never forward browser cookies or operator auth.
    async with httpx.AsyncClient(
        timeout=90, trust_env=False, follow_redirects=False, transport=transport
    ) as client:
        try:
            async with client.stream(
                "GET",
                "https://www.googleapis.com/pagespeedonline/v5/runPagespeed",
                params=params,
            ) as response:
                if response.status_code != 200:
                    raise SourceUnavailable(
                        f"PageSpeed Insights returned HTTP {response.status_code}. Configure a Google PageSpeed API key with available quota."
                    )
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 16_000_000:
                        raise SourceUnavailable(
                            "PageSpeed response exceeded the collection limit."
                        )
        except httpx.HTTPError:
            raise SourceUnavailable(
                "PageSpeed Insights could not be reached. Retry or check the connection."
            ) from None
    try:
        raw = json.loads(data)
        lighthouse = raw["lighthouseResult"]
        if lighthouse.get("runtimeError"):
            raise SourceUnavailable(
                "PageSpeed could not measure the page; no performance score was fabricated."
            )
        audited = canonicalize_url(lighthouse["finalUrl"])
        if len(json.dumps(raw).encode()) > 240_000:
            # Keep original numeric measurements, category scores and field data;
            # explicitly mark omitted diagnostics as truncated evidence.
            metrics = {
                "largest-contentful-paint",
                "interactive",
                "cumulative-layout-shift",
                "server-response-time",
                "first-contentful-paint",
                "total-blocking-time",
                "speed-index",
            }
            lighthouse = {
                k: v
                for k, v in lighthouse.items()
                if k
                in {
                    "requestedUrl",
                    "finalUrl",
                    "fetchTime",
                    "lighthouseVersion",
                    "configSettings",
                    "categories",
                }
            } | {
                "audits": {
                    k: v
                    for k, v in lighthouse.get("audits", {}).items()
                    if k in metrics
                }
            }
            raw = {
                k: v
                for k, v in raw.items()
                if k
                in {
                    "loadingExperience",
                    "originLoadingExperience",
                    "analysisUTCTimestamp",
                }
            } | {"lighthouseResult": lighthouse}
            completeness = "truncated"
        else:
            completeness = "complete"
        source = PerformanceEvidenceSource(
            source_type="pagespeed_insights_json",
            source_id="automatic-pagespeed-mobile",
            requested_url=url,
            audited_url=audited,
            device_strategy="mobile",
            captured_at=datetime.now(UTC),
            source_version=lighthouse.get("lighthouseVersion", "Google PageSpeed v5"),
            completeness=completeness,
            raw_evidence=raw,
        )
        return PerformanceAuditRequest(requested_url=url, evidence_sources=[source])
    except (KeyError, TypeError, ValueError):
        raise SourceUnavailable(
            "PageSpeed returned evidence that could not be safely validated."
        ) from None
