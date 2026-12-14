import json

import httpx
import pytest

from sga import history
from sga.config import Settings
from sga.search_console_inspection import inspect_audited_urls

ROOT = "https://playtambola.live/"
SITE = "sc-domain:playtambola.live"


@pytest.mark.asyncio
async def test_prioritized_inspection_preserves_dates_missing_fields_and_partial_quota(
    monkeypatch, tmp_path
):
    mismatch, missing, quota, skipped = (
        ROOT + name for name in ("new", "missing", "quota", "skipped")
    )
    calls = []
    fixtures = {
        mismatch: httpx.Response(
            200,
            json={
                "inspectionResult": {
                    "indexStatusResult": {
                        "verdict": "PASS",
                        "coverageState": "Submitted and indexed",
                        "lastCrawlTime": "2026-11-28T10:00:00Z",
                        "userCanonical": ROOT + "old",
                        "googleCanonical": ROOT + "old",
                    }
                }
            },
        ),
        missing: httpx.Response(
            200,
            json={
                "inspectionResult": {
                    "indexStatusResult": {
                        "coverageState": "No verdict supplied",
                    }
                }
            },
        ),
        quota: httpx.Response(
            403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}}
        ),
    }

    def respond(request):
        assert request.headers["Authorization"] == "Bearer fixture"
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "siteEntry": [
                        {
                            "siteUrl": "sc-domain:other.example",
                            "permissionLevel": "siteOwner",
                        },
                        {"siteUrl": SITE, "permissionLevel": "siteFullUser"},
                    ]
                },
            )
        payload = json.loads(request.content)
        assert payload["siteUrl"] == SITE
        calls.append(payload["inspectionUrl"])
        return fixtures[payload["inspectionUrl"]]

    report = {
        "coverage": {
            "audited_urls": [ROOT, mismatch, mismatch, missing, quota, skipped]
        },
        "technical": {
            "findings": [
                {
                    "rule_id": "CANONICAL_TARGET_UNRESOLVED",
                    "affected_url": url,
                    "status": "verified",
                }
                for url in (mismatch, missing, quota, skipped)
            ]
        },
        "canonical_indexability": {
            "pages_checked": 5,
            "counts": {},
            "observations": [
                {
                    "declaring_url": mismatch,
                    "crawl_ref": "crawl.pages[1]",
                    "crawled_at": "2026-12-10T10:00:00Z",
                    "conditions": [],
                    "canonical_declarations": [{"resolved_target": mismatch}],
                }
            ],
        },
    }
    settings = Settings(
        _env_file=None,
        search_console_access_token="fixture",
        search_console_inspection_limit=4,
    )
    result = await inspect_audited_urls(
        report,
        ROOT,
        settings,
        {"playtambola.live"},
        transport=httpx.MockTransport(respond),
    )
    assert calls == [mismatch, missing, quota]
    first, second, third, fourth = result["rows"]
    assert first["status"] == "observed" and first["google_canonical"] == ROOT + "old"
    assert "last_crawl_time" not in second and second["status"] == "not_assessed"
    assert "no usable indexing verdict" in second["reason"]
    assert "quota exhausted" in third["reason"] and "Skipped after" in fourth["reason"]
    assert "inspected_at" not in fourth
    assert first["property"] == SITE and first["inspected_at"]
    report["search_console_inspection"] = result

    async def get_run(run_id, request, response):
        return {"requested_url": ROOT, "run_id": str(run_id), "report": report}

    monkeypatch.setattr(history, "get_run", get_run)
    response = await history.download_markdown("inspection-fixture", None, None)
    markdown = response.body.decode()
    (tmp_path / "inspection-fixture.md").write_text(markdown, encoding="utf-8")
    assert "Google selected a different canonical" in markdown
    assert "Google’s last crawl predates the SGA observation" in markdown
    assert (
        "2026\\-11\\-28T10:00:00Z" in markdown
        and "2026\\-12\\-10T10:00:00Z" in markdown
    )
    assert "Google indexing status · **Not Assessed**" in markdown
    assert "Google last crawl · Not returned" in markdown
    assert "Ready to Implement" not in markdown


@pytest.mark.asyncio
async def test_inspection_skips_urls_outside_local_or_google_property():
    outside_google = "https://www.playtambola.live/"
    outside_sga = "https://external.example/"
    report = {"coverage": {"audited_urls": [ROOT, outside_google, outside_sga]}}
    settings = Settings(
        _env_file=None,
        search_console_access_token="fixture",
        search_console_inspection_properties={"playtambola.live": ROOT},
    )
    calls = []

    def respond(request):
        calls.append(json.loads(request.content)["inspectionUrl"])
        return httpx.Response(200, json={})

    result = await inspect_audited_urls(
        report,
        ROOT,
        settings,
        {"playtambola.live", "www.playtambola.live"},
        transport=httpx.MockTransport(respond),
    )
    assert calls == [ROOT]
    assert "no usable indexing verdict" in result["rows"][0]["reason"]
    assert "outside the selected Search Console property" in result["rows"][1]["reason"]
    assert "outside the authorized SGA property" in result["rows"][2]["reason"]
