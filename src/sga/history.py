"""Durable property-scoped run history and bounded in-process execution."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import Field
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import aliased
from starlette.concurrency import run_in_threadpool

from sga.audit_workflow import AuditWorkflowRequest
from sga.auth.property_access import require_property_assignment
from sga.auth.router import (
    _raise_admin_revalidation_failure,
    get_authenticated_account,
    get_authenticated_admin,
    validate_browser_request,
)
from sga.auth.service import AuthConflict, AuthenticationRejected
from sga.check_retries import SavedChecksRetry, retry_saved_checks
from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.urls import (
    parse_public_url,
    provider_crawl_host,
    resolve_public_addresses,
)
from sga.database import DatabaseConfigurationError, DatabaseOperationError
from sga.database.models import (
    AccountPropertyAssignment,
    AuditRun,
    Property,
    PropertyHost,
)
from sga.handoff_verification import (
    HandoffRecheck,
    verification_plan,
    verification_urls,
    verify_handoff,
)
from sga.keyword_research_v2.topic_intelligence_worker import KeywordResearchWorkerError
from sga.report_storage import pack_report, unpack_report
from sga.schemas import StrictModel
from sga.specialists import CONTRACTS, SpecialistRunRequest, catalog, submission_urls

router = APIRouter(
    prefix="/api/v1",
    tags=["Audit history"],
    dependencies=[
        Depends(validate_browser_request),
        Depends(get_authenticated_account),
    ],
)
logger = logging.getLogger(__name__)


def assigned_properties(request):
    account_id = request.state.authenticated_account.account.account_id
    return (
        select(Property.property_id)
        .join(
            AccountPropertyAssignment,
            AccountPropertyAssignment.property_id == Property.property_id,
        )
        .where(
            Property.state == "active",
            AccountPropertyAssignment.state == "active",
            AccountPropertyAssignment.account_id == account_id,
        )
    )


def summary(run):
    return {
        "run_id": str(run.run_id),
        "run_kind": getattr(run, "run_kind", "audit"),
        "parent_run_id": str(run.parent_run_id)
        if getattr(run, "parent_run_id", None)
        else None,
        "child_count": getattr(run, "child_count", 0),
        "property_id": str(run.property_id),
        "requested_url": run.requested_url,
        "status": run.status,
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "error": run.error,
    }


async def recover_interrupted(database):
    """Called under the application's single-worker lock, never at import."""
    async with database.transaction() as session:
        await session.execute(
            update(AuditRun)
            .where(AuditRun.status == "running")
            .values(
                status="interrupted",
                finished_at=datetime.now(UTC),
                error="The service stopped before this audit finished. Start a new audit.",
            )
        )


class WebsiteEnrollment(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    display_name: str = Field(default="", max_length=160)
    include_www_alias: bool = True


@router.post("/properties", status_code=201)
async def enroll_website(
    payload: WebsiteEnrollment,
    request: Request,
    principal: Annotated[object, Depends(get_authenticated_admin)],
):
    try:
        hostname = parse_public_url(payload.url).hostname
        with provider_crawl_host(hostname):
            await resolve_public_addresses(hostname)
        property_id = await request.app.state.auth_service.provision_property(
            principal,
            payload.display_name.strip() or hostname,
            hostname,
            include_www_alias=payload.include_www_alias,
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except AuthConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (UrlRejected, DnsRejected, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            503, "Website enrollment is temporarily unavailable"
        ) from exc
    return {"property_id": str(property_id), "hostname": hostname}


@router.get("/properties")
async def properties(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    async with request.app.state.database.transaction() as session:
        rows = (
            await session.execute(
                select(
                    Property.property_id, Property.display_name, PropertyHost.hostname
                )
                .join(PropertyHost, PropertyHost.property_id == Property.property_id)
                .where(Property.property_id.in_(assigned_properties(request)))
                .order_by(Property.display_name, PropertyHost.hostname)
                .limit(500)
            )
        ).all()
    grouped = {}
    for property_id, display_name, hostname in rows:
        item = grouped.setdefault(
            str(property_id),
            {
                "property_id": str(property_id),
                "display_name": display_name,
                "hosts": [],
            },
        )
        item["hosts"].append(hostname)
    return list(grouped.values())


@router.get("/audit-runs")
async def list_runs(
    request: Request,
    response: Response,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    response.headers["Cache-Control"] = "no-store"
    child = aliased(AuditRun)
    child_count = (
        select(func.count())
        .where(
            child.parent_run_id == AuditRun.run_id,
            child.property_id == AuditRun.property_id,
        )
        .correlate(AuditRun)
        .scalar_subquery()
    )
    # Fetch summaries only; never load all JSON reports for a history page.
    async with request.app.state.database.transaction() as session:
        rows = (
            await session.execute(
                select(
                    AuditRun.run_id,
                    AuditRun.property_id,
                    AuditRun.requested_url,
                    AuditRun.status,
                    AuditRun.created_at,
                    AuditRun.finished_at,
                    AuditRun.error,
                    AuditRun.run_kind,
                    AuditRun.parent_run_id,
                    child_count.label("child_count"),
                )
                .where(
                    AuditRun.property_id.in_(assigned_properties(request)),
                    AuditRun.parent_run_id.is_(None),
                )
                .order_by(
                    case((AuditRun.run_kind == "website", 0), else_=1),
                    AuditRun.created_at.desc(),
                    AuditRun.run_id.desc(),
                )
                .limit(limit)
                .offset(offset)
            )
        ).all()
    return [summary(row) for row in rows]


@router.get("/audit-runs/{run_id}/children")
async def child_runs(
    run_id: UUID,
    request: Request,
    response: Response,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    response.headers["Cache-Control"] = "no-store"
    async with request.app.state.database.transaction() as session:
        property_id = await session.scalar(
            select(AuditRun.property_id).where(
                AuditRun.run_id == run_id,
                AuditRun.property_id.in_(assigned_properties(request)),
            )
        )
        if property_id is None:
            raise HTTPException(404, "Audit not found or no longer accessible")
        rows = (
            await session.execute(
                select(
                    AuditRun.run_id,
                    AuditRun.property_id,
                    AuditRun.requested_url,
                    AuditRun.status,
                    AuditRun.created_at,
                    AuditRun.finished_at,
                    AuditRun.error,
                    AuditRun.run_kind,
                    AuditRun.parent_run_id,
                )
                .where(
                    AuditRun.parent_run_id == run_id,
                    AuditRun.property_id == property_id,
                )
                .order_by(AuditRun.created_at, AuditRun.run_id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    return [summary(row) for row in rows]


@router.get("/audit-runs/{run_id}")
async def get_run(run_id: UUID, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    async with request.app.state.database.transaction() as session:
        run = await session.scalar(
            select(AuditRun).where(
                AuditRun.run_id == run_id,
                AuditRun.property_id.in_(assigned_properties(request)),
            )
        )
        if run is None:
            raise HTTPException(404, "Audit not found or no longer accessible")
        return {
            **summary(run),
            "report": await run_in_threadpool(unpack_report, run.report_json),
        }


@router.get("/audit-runs/{run_id}/markdown")
async def download_markdown(run_id: UUID, request: Request, response: Response):
    from sga.markdown_report import render_markdown

    run = await get_run(run_id, request, response)
    if not run["report"]:
        raise HTTPException(409, "This audit has no report to export yet")
    return Response(
        await run_in_threadpool(render_markdown, run),
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="sga-audit-{run_id}.md"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/audit-runs/{run_id}/handoff.md")
async def download_handoff(run_id: UUID, request: Request, response: Response):
    from sga.website_handoff import render_handoff

    run = await get_run(run_id, request, response)
    if not run["report"]:
        raise HTTPException(409, "This audit has no report to export yet")
    return Response(
        await run_in_threadpool(render_handoff, run),
        media_type="text/handoff.md",
        headers={
            "Content-Disposition": f'attachment; filename="sga-website-handoff-{run_id}.md"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/audit-runs/{run_id}/view")
async def report_view(run_id: UUID, request: Request, response: Response):
    from sga.report_summary import summarize
    from sga.website_handoff import specialist_checks

    run = await get_run(run_id, request, response)
    if not run["report"]:
        return run
    report = run["report"]
    digest = await run_in_threadpool(summarize, report)
    # Per-finding citations belong in the Markdown export. Keep the dashboard
    # response bounded to grouped counts, examples, and action status.
    for action in digest["actions"]:
        action.pop("finding_details", None)
    compact = {
        key: report[key]
        for key in (
            "status",
            "pages_collected",
            "crawl_failures",
            "source_status",
            "limitations",
            "full_site",
            "failures",
            "source_run_id",
            "site_profile",
            "retry_context",
            "handoff_verification",
        )
        if key in report
    }
    compact["can_verify_handoff"] = bool(report.get("broken_link_changes")) or any(
        specialist_checks(digest)
    )
    compact["action_plan"] = digest
    if report.get("site_comparisons"):
        comparison = report["site_comparisons"]
        compact["site_comparisons"] = {
            key: comparison.get(key)
            for key in ("scope", "pages_compared", "internal_links_examined")
        }
        compact["site_comparisons"]["finding_count"] = len(
            comparison.get("findings", [])
        )
    for row in digest["coverage"]:
        name = row["module"]
        if report.get(name):
            compact[name] = {
                "findings": [
                    dict(
                        action,
                        status=action["evidence_label"],
                        affected_url=action["affected_urls"][0]
                        if action["affected_urls"]
                        else "",
                        description=action["business_consequence"],
                    )
                    for action in digest["actions"]
                    if action["module"] == name
                ],
                "summary": report[name].get(
                    "summary",
                    "Grouped actions; complete specialist evidence is available in JSON",
                ),
            }
            if name == "competitors":
                compact[name]["business_markets"] = [
                    {
                        "location_code": b.get("discovery_location_code"),
                        "qualifications": b.get("qualifications", []),
                        "businesses": b.get("homepage_collection", {}).get(
                            "qualified_businesses", []
                        ),
                        "first_party_service_urls": b.get(
                            "homepage_collection", {}
                        ).get("first_party_service_urls", []),
                    }
                    for b in report[name].get("batches", [])
                    if b.get("comparison_mode") == "business_service_pages"
                ]
            if name == "research":
                compact[name]["batches"] = report[name].get("batches", [])
                foundation = report[name].get("foundation")
                if foundation:
                    source = foundation["source_response"]
                    candidates = source.get("keyword_topic_candidates", [])
                    mappings = foundation.get("page_mappings", [])
                    compact[name]["foundation"] = {
                        "source_response": {
                            "keyword_topic_candidates": [
                                {
                                    key: item[key]
                                    for key in (
                                        "term",
                                        "source_intent",
                                        "associated_page_urls",
                                    )
                                    if key in item
                                }
                                for item in candidates[:100]
                            ],
                            "candidate_count": len(candidates),
                            "warnings": source.get("warnings", [])[:100],
                            "abstentions": source.get("abstentions", [])[:100],
                        },
                        "keyword_clusters": foundation.get("keyword_clusters", [])[
                            :100
                        ],
                        "keyword_cluster_count": len(
                            foundation.get("keyword_clusters", [])
                        ),
                        "page_mappings": [
                            {
                                key: item[key]
                                for key in (
                                    "term",
                                    "canonical_target_page",
                                    "role",
                                    "recommendation",
                                )
                                if key in item
                            }
                            for item in mappings[:100]
                        ],
                        "page_mapping_count": len(mappings),
                    }
                    compact[name]["limitations"] = report[name].get("limitations", [])
                    compact[name]["resource_assessment"] = report[name].get(
                        "resource_assessment"
                    )
    decisions = (report.get("keyword_strategy") or {}).get("decision_review")
    if decisions:
        compact["keyword_strategy"] = {
            "decision_review": {
                "actions": [
                    {
                        k: a.get(k)
                        for k in (
                            "priority",
                            "category",
                            "issue",
                            "url",
                            "ref",
                            "observed",
                            "instructions",
                            "verification",
                        )
                    }
                    for a in decisions["actions"]
                ],
                "alignment": [
                    {
                        **{
                            k: m.get(k)
                            for k in ("id", "query", "url", "classification")
                        },
                        "reason": (m.get("diagnostic") or {}).get("first_gate")
                        or m.get("reason"),
                    }
                    for m in decisions["alignment"]
                ],
            }
        }
    return {**run, "report": compact}


@router.get("/audit-runs/{run_id}/actions.csv")
async def action_csv(run_id: UUID, request: Request, response: Response):
    from sga.report_summary import csv_actions, summarize

    run = await get_run(run_id, request, response)
    if not run["report"]:
        raise HTTPException(409, "This audit has no report yet")
    content = await run_in_threadpool(lambda: csv_actions(summarize(run["report"])))
    return Response(
        content,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="sga-actions-{run_id}.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


async def execute_run(run_id, payload, request):
    database = request.app.state.database
    status, report, error = "failed", None, None
    try:
        request.state.audit_run_id = run_id
        if isinstance(payload, HandoffRecheck):
            from sga.api import crawl_website, performance_evidence_audit
            from sga.local_performance import lighthouse_input

            async def measure(url, request):
                await require_property_assignment(request, [url])
                evidence = await lighthouse_input(url, request.app.state.settings)
                return await performance_evidence_audit(evidence, request)

            result = await verify_handoff(payload, request, crawl_website, measure)
        elif isinstance(payload, SavedChecksRetry):
            result = await retry_saved_checks(payload, request)
        else:
            result = await request.app.state.run_workflow(payload, request)
        report = result.model_dump(mode="json")
        try:
            report = await run_in_threadpool(pack_report, report)
            status = result.status
        except ValueError:
            report = None
            error = "Report exceeds storage capacity; reduce the crawl size."
    except asyncio.CancelledError:
        status, error = "interrupted", "Service stopped before this audit finished."
    except HTTPException as exc:
        if isinstance(payload, SpecialistRunRequest):
            error = (
                "Advanced keyword research worker is unavailable. Start the configured local Linux VM and retry."
                if payload.module == "research" and exc.status_code == 503
                else f"Specialist audit stopped (HTTP {exc.status_code}). Check property access and supplied evidence."
            )
        else:
            error = f"Audit stopped (HTTP {exc.status_code}). Check access and crawler settings."
    except Exception:  # noqa: BLE001 -- task boundary must persist failure without leaking evidence
        # Do not log exception text, which may include supplied page evidence.
        logger.error("audit_run_failed", extra={"event": "audit_run_failed"})
        error = "The audit failed. Start a new audit or check service configuration."
    finally:
        try:
            async with database.transaction() as session:
                await session.execute(
                    update(AuditRun)
                    .where(AuditRun.run_id == run_id)
                    .values(
                        status=status,
                        finished_at=datetime.now(UTC),
                        report_json=report,
                        error=error,
                    )
                )
        except (DatabaseOperationError, DatabaseConfigurationError):
            logger.error(
                "audit_result_persistence_failed",
                extra={"event": "audit_result_persistence_failed"},
            )
        finally:
            request.app.state.durable_run_slot.release()


@router.post("/audit-runs", status_code=202)
async def create_run(
    payload: AuditWorkflowRequest | SpecialistRunRequest,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    urls = submission_urls(payload)
    await require_property_assignment(request, urls)
    if not request.app.state.history_ready:
        raise HTTPException(
            503, "Audit history is unavailable; apply migrations and restart"
        )
    slot = request.app.state.durable_run_slot
    if not slot.acquire(blocking=False):
        raise HTTPException(
            409, "An audit is already running. View its progress in history."
        )
    try:
        from urllib.parse import urlsplit

        async with request.app.state.database.transaction() as session:
            property_id = await session.scalar(
                select(PropertyHost.property_id).where(
                    PropertyHost.hostname == urlsplit(urls[0]).hostname,
                    PropertyHost.property_id.in_(assigned_properties(request)),
                )
            )
            if property_id is None:
                raise HTTPException(403, "An active property assignment is required")
            run = AuditRun(
                run_kind="website"
                if isinstance(payload, AuditWorkflowRequest)
                and payload.crawl_request
                and payload.crawl_request.full_site
                else "research_batch"
                if isinstance(payload, SpecialistRunRequest)
                and payload.module == "research"
                and payload._source_run_id
                else "audit",
                parent_run_id=payload._source_run_id
                if isinstance(payload, SpecialistRunRequest)
                and payload.module == "research"
                else None,
                property_id=property_id,
                account_id=request.state.authenticated_account.account.account_id,
                requested_url=urls[0],
                status="running",
            )
            session.add(run)
            await session.flush()
            item = summary(run)
        task = asyncio.create_task(execute_run(run.run_id, payload, request))
        request.app.state.audit_tasks.add(task)
        task.add_done_callback(request.app.state.audit_tasks.discard)
        return item
    except BaseException:
        slot.release()
        raise


@router.post("/audit-runs/{run_id}/retry-checks", status_code=202)
async def retry_checks(
    run_id: UUID,
    request: Request,
    response: Response,
    providers: bool = False,
    failed_only: bool = False,
    business: bool = False,
    expand_market: int | None = None,
):
    saved = await get_run(run_id, request, response)
    if (
        saved["status"] not in {"completed", "partial"}
        or not saved["report"]
        or not saved["report"].get("keywords")
    ):
        raise HTTPException(
            422, "Select a finished website audit with saved keyword evidence"
        )
    await require_property_assignment(
        request,
        [
            saved["requested_url"],
            *saved["report"].get("coverage", {}).get("audited_urls", []),
        ],
    )
    if not request.app.state.history_ready:
        raise HTTPException(503, "Audit history is unavailable")
    if (
        expand_market is not None
        and expand_market
        not in request.app.state.settings.dataforseo_markets_for_url(
            saved["requested_url"]
        )
    ):
        raise HTTPException(422, "Choose a configured competitor search market")
    slot = request.app.state.durable_run_slot
    if not slot.acquire(blocking=False):
        raise HTTPException(409, "An audit is already running")
    try:
        async with request.app.state.database.transaction() as session:
            run = AuditRun(
                run_kind="website" if saved["report"].get("full_site") else "audit",
                property_id=UUID(saved["property_id"]),
                account_id=request.state.authenticated_account.account.account_id,
                requested_url=saved["requested_url"],
                status="running",
            )
            session.add(run)
            await session.flush()
            item = summary(run)
        task = asyncio.create_task(
            execute_run(
                run.run_id,
                SavedChecksRetry(
                    saved,
                    providers=providers or business,
                    failed_only=failed_only,
                    business_competitors=business,
                    expand_market=expand_market,
                ),
                request,
            )
        )
        request.app.state.audit_tasks.add(task)
        task.add_done_callback(request.app.state.audit_tasks.discard)
        return item
    except BaseException:
        slot.release()
        raise


@router.post("/audit-runs/{run_id}/verify-handoff", status_code=202)
async def start_handoff_verification(
    run_id: UUID, request: Request, response: Response
):
    saved = await get_run(run_id, request, response)
    changes, baselines, pairs = await run_in_threadpool(
        verification_plan, saved["report"] or {}
    )
    if saved["status"] not in {"completed", "partial"} or not (
        changes or baselines or pairs
    ):
        raise HTTPException(
            422, "Choose a finished audit with verifiable handoff evidence"
        )
    urls = verification_urls(changes, pairs)
    if len(urls) > 50:
        raise HTTPException(
            422, "This recheck supports up to 50 distinct URLs per handoff"
        )
    await require_property_assignment(request, [saved["requested_url"], *urls])
    if not request.app.state.history_ready:
        raise HTTPException(503, "Audit history is unavailable")
    slot = request.app.state.durable_run_slot
    if not slot.acquire(blocking=False):
        raise HTTPException(409, "An audit is already running")
    try:
        async with request.app.state.database.transaction() as session:
            run = AuditRun(
                property_id=UUID(saved["property_id"]),
                account_id=request.state.authenticated_account.account.account_id,
                requested_url=saved["requested_url"],
                status="running",
            )
            session.add(run)
            await session.flush()
            item = summary(run)
        task = asyncio.create_task(
            execute_run(
                run.run_id, HandoffRecheck(saved, urls, baselines, pairs), request
            )
        )
        request.app.state.audit_tasks.add(task)
        task.add_done_callback(request.app.state.audit_tasks.discard)
        return item
    except BaseException:
        slot.release()
        raise


@router.get("/modules")
async def specialist_catalog(request: Request):
    supervisor = request.app.state.keyword_research_v23_supervisor
    try:
        await run_in_threadpool(supervisor._manager.probe)
        available = True
    except KeywordResearchWorkerError:
        available = False
    items = catalog(research_available=available)
    research = next(item for item in items if item["id"] == "research")
    research["requirement"] = (
        "Protected worker ready. Use Research this report on a saved keyword audit, or upload evidence. No live keyword metrics or paid AI calls."
        if available
        else "Protected worker unavailable. Start the configured Linux VM, then refresh the dashboard."
    )
    return items


@router.get("/modules/{module}/schema")
async def specialist_schema(module: str):
    if module not in CONTRACTS:
        raise HTTPException(404, "No supplied-evidence schema for this module")
    return CONTRACTS[module].model_json_schema()


@router.post("/audit-runs/{run_id}/research", status_code=202)
async def research_saved_run(run_id: UUID, request: Request, response: Response):
    from sga.keyword_research_v2.adapter import (
        validate_keyword_research_v2_source_references,
    )
    from sga.keyword_research_v2.saved_report import research_from_report

    saved = await get_run(run_id, request, response)
    if saved["status"] not in {"completed", "partial"} or not saved["report"]:
        raise HTTPException(
            422, "Select a completed report containing keyword evidence"
        )
    try:
        payload = research_from_report(run_id, saved["report"])
        envelope = payload.contract()
        validate_keyword_research_v2_source_references(
            envelope.request, m5=envelope.m5, m6=envelope.m6
        )
    except ValueError as exc:
        raise HTTPException(
            422,
            "Saved evidence cannot be used for research; run a fresh shared audit first",
        ) from exc
    return await create_run(payload, request, response)


@router.get("/data-sources")
async def data_sources(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    settings = request.app.state.settings
    configured = bool(settings.dataforseo_login and settings.dataforseo_password)
    local_performance = all(
        path and path.is_file()
        for path in (
            settings.lighthouse_node,
            settings.lighthouse_cli,
            settings.lighthouse_chrome,
        )
    )
    return {
        "research": {
            "source": "SGA crawl and protected Linux worker",
            "status": "automatic",
            "requirement": "Uses the keyword/content reports collected during this audit; worker availability is checked at execution.",
        },
        "performance": {
            "source": "Local Lighthouse"
            if local_performance
            else "Google PageSpeed Insights",
            "status": "configured"
            if local_performance or settings.pagespeed_api_key
            else "needs_connection",
            "requirement": "One mobile homepage lab measurement per automatic run. Real-user field metrics require a separate source.",
        },
        "competitors": {
            "source": "DataForSEO discovery and public homepage crawl",
            "status": "configured"
            if configured
            and settings.dataforseo_paid_requests_enabled
            and (
                settings.dataforseo_markets_by_host
                or settings.dataforseo_location_codes
                or settings.dataforseo_location_code
            )
            else "needs_connection",
            "requirement": "API credentials, explicit paid-request opt-in and search location codes are required. Up to three collected competitor homepages per market. English-language domain discovery can use one additional billable service-search fallback per market when no usable homepage is found.",
        },
        "backlinks": {
            "source": "DataForSEO backlinks index",
            "status": "configured"
            if configured and settings.dataforseo_paid_requests_enabled
            else "needs_connection",
            "requirement": "API credentials and explicit paid-request opt-in are required. Up to 100 referring-domain observations.",
        },
    }
