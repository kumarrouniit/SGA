"""Save full automatic research outputs as authorized child audit reports."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from sga.database.models import AuditRun
from sga.report_storage import pack_report


async def save_research_batch(request, result, url):
    from sga.history import assigned_properties

    parent_id = getattr(request.state, "audit_run_id", None)
    if parent_id is None:
        raise HTTPException(422, "Automatic research requires a durable audit run")
    child_report = {
        "status": "completed",
        "source_run_id": str(parent_id),
        "pages_collected": len(
            {
                str(item.canonical_target_page)
                for item in result.foundation.page_mappings
            }
        ),
        "crawl_failures": 0,
        "research": result.model_dump(mode="json"),
        "failures": [],
        "limitations": [
            "Automatic research batch. Open the source audit for full crawl scope and data-source coverage."
        ],
    }
    packed = await run_in_threadpool(
        lambda: pack_report(child_report, allow_compression=True)
    )
    async with request.app.state.database.transaction() as session:
        parent = await session.scalar(
            select(AuditRun).where(
                AuditRun.run_id == parent_id,
                AuditRun.property_id.in_(assigned_properties(request)),
            )
        )
        if parent is None:
            raise HTTPException(403, "An active property assignment is required")
        child = AuditRun(
            run_kind="research_batch",
            parent_run_id=parent_id,
            property_id=parent.property_id,
            account_id=request.state.authenticated_account.account.account_id,
            requested_url=url,
            status="completed",
            finished_at=datetime.now(UTC),
            report_json=packed,
        )
        session.add(child)
        await session.flush()
        return str(child.run_id)
