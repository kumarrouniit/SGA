"""Import and read daily Search Console web-search rows for assigned properties."""

import hashlib
import json
from datetime import date, timedelta
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from sga.auth.property_access import require_property_assignment
from sga.auth.router import get_authenticated_account, validate_browser_request
from sga.database.models import (
    Property,
    PropertyHost,
    SearchConsoleDaily,
    SearchConsoleSync,
)
from sga.history import assigned_properties
from sga.schemas import StrictModel
from sga.search_console_auth import Connection, SearchConsoleAuthError, connection_for

router = APIRouter(
    prefix="/api/v1/properties",
    tags=["Search Console history"],
    dependencies=[
        Depends(validate_browser_request),
        Depends(get_authenticated_account),
    ],
)


class DailySearchRow(StrictModel):
    day: date
    page_url: AnyHttpUrl = Field(max_length=2048)
    query: str = Field(min_length=1, max_length=500)
    country: str | None = Field(None, min_length=1, max_length=32)
    device: str | None = Field(None, min_length=1, max_length=32)
    ctr: float | None = Field(None, ge=0, le=1)
    clicks: int = Field(ge=0, le=2_147_483_647)
    impressions: int = Field(ge=1, le=2_147_483_647)
    average_position: float = Field(ge=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_observation(self):
        if (self.country is None) != (self.device is None):
            raise ValueError("Country and device must be supplied together")
        if self.clicks > self.impressions or self.page_url.fragment is not None:
            raise ValueError(
                "clicks cannot exceed impressions and page URLs cannot contain fragments"
            )
        return self


class DailySearchImport(StrictModel):
    rows: list[DailySearchRow] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def unique_rows(self):
        keys = {
            (row.day, str(row.page_url), row.query, row.country, row.device)
            for row in self.rows
        }
        if len(keys) != len(self.rows):
            raise ValueError("duplicate day, page and query in import")
        return self


async def _require_access(session, request, property_id):
    allowed = assigned_properties(request).where(Property.property_id == property_id)
    if await session.scalar(allowed) is None:
        raise HTTPException(404, "Property unavailable")


@router.post("/{property_id}/search-console/import")
async def import_history(
    property_id: UUID, payload: DailySearchImport, request: Request, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    urls = [str(row.page_url) for row in payload.rows]
    await require_property_assignment(request, urls)
    async with request.app.state.database.transaction() as session:
        await _require_access(session, request, property_id)
        hosts = set(
            (
                await session.scalars(
                    select(PropertyHost.hostname).where(
                        PropertyHost.property_id == property_id
                    )
                )
            ).all()
        )
        if any(urlsplit(url).hostname not in hosts for url in urls):
            raise HTTPException(
                403, "Imported pages must belong to the selected property"
            )
        await _save(session, property_id, payload.rows)
    return {"rows_processed": len(payload.rows)}


async def _save(session, property_id, observations):
    rows = [
        row.model_dump() | {"property_id": property_id, "page_url": str(row.page_url)}
        for row in observations
    ]
    # Consistent key order prevents overlapping imports from locking rows
    # in opposite orders.
    rows.sort(key=lambda row: (row["day"], row["page_url"], row["query"]))
    for row in rows:
        pair = json.dumps(
            [row["page_url"], row["query"]]
            + ([row["country"], row["device"]] if row["country"] else [])
        )
        row["row_key"] = hashlib.sha256(pair.encode()).hexdigest()
    statement = insert(SearchConsoleDaily).values(rows)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["property_id", "day", "row_key"],
            set_={
                name: getattr(statement.excluded, name)
                for name in ("clicks", "impressions", "average_position", "ctr")
            },
        )
    )


def effective(daily, property_id):
    # Never total an old aggregate together with its segmented replacement.
    segmented = (
        select(SearchConsoleDaily.day)
        .where(
            SearchConsoleDaily.property_id == property_id,
            SearchConsoleDaily.country.is_not(None),
        )
        .correlate(None)
    )
    return or_(daily.country.is_not(None), ~daily.day.in_(segmented))


@router.get("/{property_id}/search-console/history")
async def read_history(
    property_id: UUID,
    start_date: date,
    end_date: date,
    request: Request,
    response: Response,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    if not 0 <= (end_date - start_date).days <= 365:
        raise HTTPException(422, "Choose an ordered date range of at most 366 days")
    daily = SearchConsoleDaily
    async with request.app.state.database.transaction() as session:
        await _require_access(session, request, property_id)
        rows = (
            (
                await session.execute(
                    select(
                        daily.day,
                        daily.page_url,
                        daily.query,
                        daily.clicks,
                        daily.impressions,
                        daily.average_position,
                        daily.country,
                        daily.device,
                        daily.ctr,
                    )
                    .where(
                        daily.property_id == property_id,
                        daily.day.between(start_date, end_date),
                        effective(daily, property_id),
                    )
                    .order_by(daily.day, daily.page_url, daily.query, daily.row_key)
                    .limit(limit + 1)
                    .offset(offset)
                )
            )
            .mappings()
            .all()
        )
    return {
        "rows": [dict(row) for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


class SearchConsoleRefresh(StrictModel):
    site_url: str = Field(min_length=1, max_length=2048)
    start_date: date | None = None
    end_date: date
    days: int | None = None
    force: bool = False

    @model_validator(mode="after")
    def validate_period(self):
        if self.days is not None:
            if self.days not in (28, 90, 180):
                raise ValueError("Choose 28, 90 or 180 days")
            start = self.end_date - timedelta(days=self.days - 1)
            if self.start_date and self.start_date != start:
                raise ValueError("Date range conflicts with days")
            self.start_date = start
        if (
            self.start_date is None
            or not 0 <= (self.end_date - self.start_date).days <= 179
        ):
            raise ValueError("Choose an ordered period of up to 180 days")
        return self


async def fetch_daily_rows(
    payload, token, transport=None, *, segmented=False, offset=0, limit=25000
):
    endpoint = (
        "https://www.googleapis.com/webmasters/v3/sites/"
        + quote(payload.site_url, safe="")
        + "/searchAnalytics/query"
    )
    try:
        async with httpx.AsyncClient(
            timeout=25, trust_env=False, transport=transport
        ) as client:
            connection = (
                Connection(payload.site_url, {}, SecretStr(token))
                if isinstance(token, str)
                else token
            )
            result = await connection.request(
                client,
                "POST",
                endpoint,
                json={
                    "startDate": payload.start_date.isoformat(),
                    "endDate": payload.end_date.isoformat(),
                    "dimensions": ["date", "page", "query"]
                    + (["country", "device"] if segmented else []),
                    "startRow": offset,
                    "type": "web",
                    "dataState": "final",
                    "rowLimit": limit,
                },
            )
            result.raise_for_status()
        records = result.json().get("rows", [])
        if len(records) > limit:
            raise ValueError("Provider exceeded row limit")
        rows = [
            DailySearchRow(
                day=row["keys"][0],
                page_url=row["keys"][1],
                query=row["keys"][2],
                country=row["keys"][3] if segmented else None,
                device=row["keys"][4] if segmented else None,
                ctr=row.get("ctr", row["clicks"] / max(row["impressions"], 1)),
                clicks=row["clicks"],
                impressions=row["impressions"],
                average_position=row["position"],
            )
            for row in records
        ]
        if any(not payload.start_date <= row.day <= payload.end_date for row in rows):
            raise ValueError("Provider returned dates outside the requested period")
        return rows
    except SearchConsoleAuthError as exc:
        raise HTTPException(502, str(exc)) from None
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
    ):
        raise HTTPException(
            502,
            "Search Console data could not be collected. Check the token and property access.",
        ) from None


@router.post("/{property_id}/search-console/refresh")
async def refresh_history(
    property_id: UUID,
    payload: SearchConsoleRefresh,
    request: Request,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    site_url = (
        "https://" + payload.site_url.removeprefix("sc-domain:") + "/"
        if payload.site_url.startswith("sc-domain:")
        else payload.site_url
    )
    await require_property_assignment(request, [site_url])
    async with request.app.state.database.transaction() as session:
        await _require_access(session, request, property_id)
        host = await session.scalar(
            select(PropertyHost.hostname).where(
                PropertyHost.property_id == property_id,
                PropertyHost.hostname == urlsplit(site_url).hostname,
            )
        )
    if host is None:
        raise HTTPException(
            403, "Search Console site must belong to the selected property"
        )
    try:
        connection = connection_for(request.app.state.settings, host, payload.site_url)
    except SearchConsoleAuthError as exc:
        raise HTTPException(503, str(exc)) from None
    from sga.crawler.urls import active_hosts

    async with request.app.state.database.transaction() as session:
        allowed = set(
            await session.scalars(
                select(PropertyHost.hostname).where(
                    PropertyHost.property_id == property_id
                )
            )
        ) & set(active_hosts())
        done = set(
            await session.scalars(
                select(SearchConsoleSync.day).where(
                    SearchConsoleSync.property_id == property_id,
                    SearchConsoleSync.site == payload.site_url,
                    SearchConsoleSync.count > 0,
                )
            )
        )
    if host not in allowed:
        raise HTTPException(403, "Property host is outside active scope")
    totals = {
        "rows_processed": 0,
        "rows_outside_scope": 0,
        "sample_limit_reached": False,
        "days_reused": 0,
        "empty_dates": [],
    }
    for n in range((payload.end_date - payload.start_date).days + 1):
        day = payload.end_date - timedelta(days=n)
        if day in done and not payload.force:
            totals["days_reused"] += 1
            continue
        one = payload.model_copy(
            update={"start_date": day, "end_date": day, "days": None}
        )
        try:
            rows, limited = await fetch_segmented(one, connection)
        except HTTPException as exc:
            raise HTTPException(
                exc.status_code, f"{day}: {exc.detail} Retry the same range to resume."
            ) from None
        eligible = [
            r
            for r in rows
            if r.page_url.host in allowed
            and r.page_url.port in (None, 443 if r.page_url.scheme == "https" else 80)
            and r.page_url.username is None
            and r.page_url.password is None
        ]
        if eligible:
            await require_property_assignment(
                request, list({str(r.page_url) for r in eligible})
            )
        async with request.app.state.database.transaction() as session:
            await _require_access(session, request, property_id)
            await session.scalar(
                select(Property.property_id)
                .where(Property.property_id == property_id)
                .with_for_update()
            )
            if eligible:
                await session.execute(
                    delete(SearchConsoleDaily).where(
                        SearchConsoleDaily.property_id == property_id,
                        SearchConsoleDaily.day == day,
                        SearchConsoleDaily.country.is_not(None),
                    )
                )
                for start in range(0, len(eligible), 500):
                    await _save(session, property_id, eligible[start : start + 500])
            else:
                totals["empty_dates"].append(str(day))
            await session.merge(
                SearchConsoleSync(
                    property_id=property_id,
                    day=day,
                    site=payload.site_url,
                    count=len(eligible),
                    excluded=len(rows) - len(eligible),
                    limited=limited,
                )
            )
        totals["rows_processed"] += len(eligible)
        totals["rows_outside_scope"] += len(rows) - len(eligible)
        totals["sample_limit_reached"] |= limited
    return totals


async def fetch_segmented(payload, connection, transport=None, limit=25000):
    unique = {}
    offset = 0
    while offset < 50000:
        page = await fetch_daily_rows(
            payload, connection, transport, segmented=True, offset=offset, limit=limit
        )
        for r in page:
            unique[r.day, str(r.page_url), r.query, r.country, r.device] = r
        offset += len(page)
        if len(page) < limit:
            break
    return list(unique.values()), offset >= 50000


def coverage(rows, start, end):
    days = {str(r["day"]) for r in rows}
    missing = [
        str(start + timedelta(days=i))
        for i in range((end - start).days + 1)
        if str(start + timedelta(days=i)) not in days
    ]
    impressions = sum(r["impressions"] for r in rows)
    clicks = sum(r["clicks"] for r in rows)
    return {
        "start_date": str(start),
        "end_date": str(end),
        "days": len(days),
        "missing": missing,
        "rows": len(rows),
        "clicks": clicks,
        "impressions": impressions,
        "ctr_percent": round(100 * clicks / impressions, 2) if impressions else None,
        "average_position": round(
            sum(r["average_position"] * r["impressions"] for r in rows) / impressions, 2
        )
        if impressions
        else None,
    }


async def audit_search_history(request, url, days=28, end=None):
    if days not in (28, 90, 180):
        raise ValueError("Unsupported history period")
    daily = SearchConsoleDaily
    async with request.app.state.database.transaction() as session:
        pid = await session.scalar(
            assigned_properties(request)
            .join(PropertyHost, PropertyHost.property_id == Property.property_id)
            .where(PropertyHost.hostname == urlsplit(url).hostname)
        )
        if pid is None:
            return None
        end = end or await session.scalar(
            select(func.max(daily.day)).where(daily.property_id == pid)
        )
        if not end:
            return None
        start = end - timedelta(days=days - 1)
        previous = start - timedelta(days=days)
        stmt = (
            select(
                daily.day,
                daily.page_url,
                daily.query,
                daily.clicks,
                daily.impressions,
                daily.average_position,
                daily.country,
                daily.device,
                daily.ctr,
            )
            .where(
                daily.property_id == pid,
                daily.day.between(previous, end),
                effective(daily, pid),
            )
            .order_by(daily.day.desc(), daily.row_key)
        )
        current, older = [], []
        stream = await session.stream(stmt.execution_options(yield_per=2000))
        async for r in stream.mappings():
            (current if r["day"] >= start else older).append(
                dict(r)
                | {
                    "day": str(r["day"]),
                    "ctr": r["ctr"]
                    if r["ctr"] is not None
                    else r["clicks"] / r["impressions"],
                }
            )
        limits = list(
            await session.scalars(
                select(SearchConsoleSync.day).where(
                    SearchConsoleSync.property_id == pid,
                    SearchConsoleSync.day.between(previous, end),
                    SearchConsoleSync.limited,
                )
            )
        )
    return {
        "start_date": str(start),
        "end_date": str(end),
        "sample_limited": False,
        "rows": current,
        "recent": coverage(
            [r for r in current if r["day"] >= str(end - timedelta(days=13))],
            end - timedelta(days=13),
            end,
        ),
        "prior": coverage(
            [
                r
                for r in current
                if str(end - timedelta(days=27))
                <= r["day"]
                < str(end - timedelta(days=13))
            ],
            end - timedelta(days=27),
            end - timedelta(days=14),
        ),
        "current": coverage(current, start, end),
        "previous": coverage(older, previous, start - timedelta(days=1)),
        "limited_dates": [str(d) for d in limits],
    }
