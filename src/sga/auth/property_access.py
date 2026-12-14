from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from sqlalchemy import select

from sga.auth.service import AuthenticatedAccount
from sga.crawler.schemas import CrawlResponse
from sga.crawler.urls import set_property_hosts
from sga.database import DatabaseConfigurationError, DatabaseOperationError
from sga.database.models import AccountPropertyAssignment, Property, PropertyHost

_ALLOWED_PORTS = {
    "http": (None, 80),
    "https": (None, 443),
}


def crawl_property_urls(crawl: CrawlResponse) -> list[str]:
    requested_url = crawl.requested_url
    urls = [
        requested_url,
        *(str(item) for item in crawl.sitemap_urls),
        *(str(item) for item in crawl.site_discovery_urls),
    ]
    for policy in crawl.robots_evidence:
        urls.extend([policy.url, policy.final_url])
    urls.extend(str(attempt.url) for attempt in crawl.robots_attempts)
    for attempt in crawl.page_attempts:
        urls.append(str(attempt.url))
        if attempt.final_url is not None:
            urls.append(str(attempt.final_url))
    for document in crawl.sitemap_documents:
        urls.extend([document.url, *document.page_urls, *document.child_sitemaps])
    for page in crawl.pages:
        final_url = str(page.final_url)
        # Canonical declarations are observed text and may name another site.
        # Actual fetched pages, redirects, and discovery URLs remain in scope.
        urls.extend(
            [
                final_url,
                str(page.requested_url) if page.requested_url else "",
            ]
        )
        for redirect in page.redirects:
            urls.extend([str(redirect.source_url), str(redirect.destination_url)])
        urls.extend(str(link.url) for link in page.internal_links)
    urls.extend(failure.url for failure in crawl.failures)
    urls.extend(
        str(failure.final_url) for failure in crawl.failures if failure.final_url
    )
    return [url for url in urls if url]


async def require_property_assignment(
    request: Request,
    urls: list[str],
) -> None:
    principal: AuthenticatedAccount | None = getattr(
        request.state, "authenticated_account", None
    )
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    hosts: set[str] = set()
    for value in urls:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            await _deny_property_access(request)
            return
        host = parsed.hostname
        if (
            parsed.scheme not in _ALLOWED_PORTS
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or port not in _ALLOWED_PORTS.get(parsed.scheme, ())
            or host.endswith(".")
        ):
            await _deny_property_access(request)
            return
        hosts.add(host.casefold())

    if not hosts:
        await _deny_property_access(request)
        return

    statement = (
        select(PropertyHost.hostname, Property.property_id, Property.display_name)
        .join(Property, Property.property_id == PropertyHost.property_id)
        .join(
            AccountPropertyAssignment,
            AccountPropertyAssignment.property_id == Property.property_id,
        )
        .where(
            Property.state == "active",
            PropertyHost.hostname.in_(hosts),
            AccountPropertyAssignment.account_id == principal.account.account_id,
            AccountPropertyAssignment.state == "active",
        )
    )
    try:
        async with request.app.state.database.transaction() as session:
            rows = (await session.execute(statement)).all()
            ids = {row[1] for row in rows}
            scope_hosts = set()
            if len(ids) == 1:
                scope_hosts = {
                    row[0]
                    for row in (
                        await session.execute(
                            select(PropertyHost.hostname).where(
                                PropertyHost.property_id.in_(ids)
                            )
                        )
                    ).all()
                }

    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Property authorization is temporarily unavailable",
        ) from exc

    authorized_hosts = {row[0] for row in rows}
    property_ids = {row[1] for row in rows}
    if authorized_hosts != hosts or len(property_ids) != 1:
        await _deny_property_access(request)
    set_property_hosts(frozenset(scope_hosts))
    request.state.audit_property_name = rows[0][2]


async def _deny_property_access(request: Request) -> None:
    try:
        await request.app.state.auth_service.record_authorization_denial(
            request.url.path
        )
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Property authorization is temporarily unavailable",
        ) from exc
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="An active assignment to the requested property is required",
    )
