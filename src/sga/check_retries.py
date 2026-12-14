"""Resume saved research/performance checks into a new, property-scoped report."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, Response

from sga.automatic_audit import (
    AutomaticReport,
    research_batch_failure,
    research_findings,
    research_with_recovery,
)
from sga.automatic_history import save_research_batch
from sga.automatic_sources import SourceUnavailable, pagespeed_input
from sga.keyword_research_v2.saved_report import (
    research_from_report,
    research_source_batches,
)
from sga.local_performance import lighthouse_input


@dataclass
class SavedChecksRetry:
    source: dict
    providers: bool = False
    failed_only: bool = False
    business_competitors: bool = False
    expand_market: int | None = None


async def retry_saved_checks(payload, request):
    from sga.api import keyword_research_v23, performance_evidence_audit
    from sga.history import get_run

    if payload.providers:
        return await retry_providers(
            payload.source,
            request,
            failed_only=payload.failed_only,
            business_competitors=payload.business_competitors,
            expand_market=payload.expand_market,
        )

    started_at = datetime.now(UTC).isoformat()
    saved = payload.source
    report = dict(saved["report"])
    states = dict(report.get("source_status") or {})
    failures = [
        f
        for f in report.get("failures", [])
        if f.get("module") not in {"research", "performance"}
    ]
    source_batches = list(research_source_batches(report))
    existing = report.get("research") or {}
    batches, source_ids = [], set()
    original = (report.get("retry_context") or {}).get(
        "original_run_id", saved["run_id"]
    )
    parent_ids = {saved["run_id"], original}
    if report.get("source_run_id"):
        parent_ids.add(report["source_run_id"])
    for batch in existing.get("batches", []):
        child = await get_run(UUID(batch["run_id"]), request, Response())
        child_report = child.get("report") or {}
        if (
            child["property_id"] != saved["property_id"]
            or child["status"] != "completed"
            or child_report.get("source_run_id") not in parent_ids
        ):
            raise HTTPException(
                422, "Saved research lineage does not match the source audit"
            )
        summaries = (
            child_report.get("research", {})
            .get("foundation", {})
            .get("source_response", {})
            .get("existing_audit_summaries", [])
        )
        audit_ids = [
            s["audit_id"]
            for s in summaries
            if s.get("module") == "M5" and s.get("audit_id")
        ]
        if len(audit_ids) != 1 or audit_ids[0] in source_ids:
            raise HTTPException(422, "Saved research batch references are inconsistent")
        matching = [
            index
            for index, source, _ in source_batches
            if source.get("audit_id") == audit_ids[0]
        ]
        if len(matching) != 1:
            raise HTTPException(
                422, "Saved research batch is outside the source evidence"
            )
        source_ids.add(audit_ids[0])
        batches.append(
            {**batch, "source_audit_id": audit_ids[0], "batch_index": matching[0]}
        )
    findings = list(existing.get("findings", []))
    reused = len(batches)
    rerun = []
    failed_details = []
    for batch_index, m5, m6 in source_batches:
        if m5.get("audit_id") in source_ids:
            continue
        rerun.append(batch_index)
        try:
            source = research_from_report(
                request.state.audit_run_id,
                {
                    "keywords": m5,
                    "content": m6,
                },
            )
            result = await research_with_recovery(source, request, keyword_research_v23)
            child_id = await save_research_batch(request, result, source.requested_url)
            data = result.model_dump(mode="json")
            for item in research_findings(data):
                findings.append(
                    {
                        k: v
                        for k, v in item.items()
                        if k
                        in {
                            "finding_id",
                            "title",
                            "priority",
                            "recommendation",
                            "description",
                            "rationale",
                            "page_urls",
                        }
                    }
                    | {"evidence_run_id": child_id}
                )
            batches.append(
                {
                    "run_id": child_id,
                    "source_audit_id": m5["audit_id"],
                    "batch_index": batch_index,
                    "pages_analyzed": len(
                        source.contract().request.authorized_target_pages
                    ),
                    "candidate_observations": len(
                        result.foundation.source_response.keyword_topic_candidates
                    ),
                    "page_mappings": len(result.foundation.page_mappings),
                }
            )
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise
            failed_details.append(
                research_batch_failure(batch_index, m5, exc.status_code)
            )
        except ValueError:
            failed_details.append(research_batch_failure(batch_index, m5, 422))
    batches.sort(key=lambda b: b["batch_index"])
    report["research"] = {
        "batches": batches,
        "findings": findings,
        "limitations": existing.get("limitations", []),
    }
    states["research"] = {
        "status": ("partial" if batches else "unavailable")
        if failed_details
        else "completed",
        "source": "SGA saved keyword/content evidence → protected Linux worker",
        "completed_batches": len(batches),
        "failed_batches": len(failed_details),
        "failed_batch_details": failed_details,
        "reused_batches": reused,
    }
    if failed_details:
        failures.append(
            {
                "module": "research",
                "status_code": 503,
                "reason": f"{len(failed_details)} research batches remain incomplete after bounded recovery.",
            }
        )
    measured_now = False
    if (
        not report.get("performance")
        or states.get("performance", {}).get("status") != "completed"
    ):
        try:
            settings = request.app.state.settings
            evidence = (
                await lighthouse_input(saved["requested_url"], settings)
                if settings.lighthouse_node
                else await pagespeed_input(saved["requested_url"], settings)
            )
            measured = await performance_evidence_audit(evidence, request)
            report["performance"] = measured.model_dump(mode="json")
            states["performance"] = {
                "status": "completed",
                "source": "Local Lighthouse mobile measurement"
                if settings.lighthouse_node
                else "Google PageSpeed Insights",
                "scope": "requested URL, mobile",
                "measured_pages": 1,
            }
            measured_now = True
        except (SourceUnavailable, TimeoutError) as exc:
            reason = (
                str(exc)
                if isinstance(exc, SourceUnavailable)
                else "Performance measurement exceeded its total 150-second limit."
            )
            states["performance"] = {"status": "unavailable", "reason": reason}
            failures.append(
                {"module": "performance", "status_code": 503, "reason": reason}
            )
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise
            states["performance"] = {
                "status": "unavailable",
                "reason": "Collected performance evidence could not be analyzed.",
            }
            failures.append(
                {
                    "module": "performance",
                    "status_code": exc.status_code,
                    "reason": "Collected performance evidence could not be analyzed.",
                }
            )
    report.update(
        source_run_id=saved["run_id"], source_status=states, failures=failures
    )
    report["retry_context"] = {
        "original_run_id": original,
        "source_run_id": saved["run_id"],
        "source_audit_created_at": (report.get("retry_context") or {}).get(
            "source_audit_created_at", saved["created_at"]
        ),
        "retry_started_at": started_at,
        "crawl_reused": True,
        "research_reused_batches": reused,
        "research_rerun_batches": rerun,
        "performance_refreshed": measured_now,
    }
    complete_crawl = not report.get("crawl_failures") and (
        not report.get("full_site")
        or report.get("coverage", {}).get("stop_reason") == "discovery_exhausted"
    )
    report["status"] = "completed" if complete_crawl and not failures else "partial"
    return AutomaticReport(**report)


async def retry_providers(
    saved, request, *, failed_only=False, business_competitors=False, expand_market=None
):
    from types import SimpleNamespace

    from sga.api import (
        competitor_intelligence_audit,
        crawl_website,
        external_backlink_seo_audit,
    )
    from sga.automatic_audit import enrich_providers
    from sga.crawler.schemas import CrawlRequest

    report = dict(saved["report"])
    states = dict(report.get("source_status") or {})
    modules = {
        m
        for m in ("competitors", "backlinks")
        if not failed_only or states.get(m, {}).get("status") != "completed"
    }
    if business_competitors:
        modules = {"competitors"}
    failures = [f for f in report.get("failures", []) if f.get("module") not in modules]
    # Preserve completed checks on a selective retry, including their evidence dates.
    for module in modules:
        report.pop(module, None)
        states.pop(module, None)
    started_at = datetime.now(UTC).isoformat()
    evidence = await crawl_website(
        CrawlRequest(url=saved["requested_url"], max_pages=1, max_depth=0), request
    )
    await enrich_providers(
        report,
        states,
        failures,
        saved["requested_url"],
        SimpleNamespace(
            crawl_evidence=evidence,
            business_competitors=business_competitors,
            retained_competitor_batches=(saved["report"].get("competitors") or {}).get(
                "batches", []
            )
            if failed_only and not business_competitors
            else [],
            saved_provider_discovery={
                **{
                    b["discovery_location_code"]: b.get("homepage_collection", {})
                    for b in (saved["report"].get("competitors") or {}).get(
                        "batches", []
                    )
                    if business_competitors
                },
                **{
                    f["location_code"]: {
                        **f["homepage_collection"],
                        "provider_error": f.get("reason", ""),
                        "expand_service_search": f["location_code"] == expand_market
                        or (
                            expand_market is None
                            and f["homepage_collection"].get("serp_results")
                            and f.get("reason", "").startswith(
                                "No candidate met all business qualification"
                            )
                        ),
                    }
                    for f in saved["report"]
                    .get("source_status", {})
                    .get("competitors", {})
                    .get("failed_markets", [])
                    if failed_only and "homepage_collection" in f
                },
            },
        ),
        request,
        competitor_intelligence_audit,
        external_backlink_seo_audit,
        modules=modules,
    )
    report.update(
        source_run_id=saved["run_id"], source_status=states, failures=failures
    )
    if "competitors" in modules and report.get("keyword_strategy"):
        from sga.keyword_audit.strategy import refresh_competition

        refresh_competition(report["keyword_strategy"], report, saved["requested_url"])
    report["retry_context"] = {
        "original_run_id": (report.get("retry_context") or {}).get(
            "original_run_id", saved["run_id"]
        ),
        "source_run_id": saved["run_id"],
        "source_audit_created_at": (report.get("retry_context") or {}).get(
            "source_audit_created_at", saved["created_at"]
        ),
        "retry_started_at": started_at,
        "crawl_reused": True,
        "research_reused_batches": len(
            (report.get("research") or {}).get("batches", [])
        ),
        "research_rerun_batches": [],
        "performance_refreshed": False,
        "providers_refreshed": True,
        "provider_homepage_collected_at": started_at,
        "provider_modules_refreshed": sorted(modules),
        "backlinks_refreshed": "backlinks" in modules,
        "business_competitors": business_competitors,
    }
    complete_crawl = not report.get("crawl_failures") and (
        not report.get("full_site")
        or report.get("coverage", {}).get("stop_reason") == "discovery_exhausted"
    )
    report["status"] = "completed" if complete_crawl and not failures else "partial"
    return AutomaticReport(**report)
