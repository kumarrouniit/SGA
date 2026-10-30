from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException, Request, status
from sqlalchemy import select

from sga.auth.service import AuthenticatedAccount
from sga.crawler.schemas import CrawlResponse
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
    for page in crawl.pages:
        final_url = str(page.final_url)
        urls.extend(
            [
                final_url,
                str(page.requested_url) if page.requested_url else "",
                str(page.canonical_url) if page.canonical_url else "",
                *(urljoin(final_url, item) for item in page.canonical_declarations),
            ]
        )
        for redirect in page.redirects:
            urls.extend([str(redirect.source_url), str(redirect.destination_url)])
        urls.extend(str(link.url) for link in page.internal_links)
    urls.extend(failure.url for failure in crawl.failures)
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
        select(PropertyHost.hostname, Property.property_id)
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
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Property authorization is temporarily unavailable",
        ) from exc

    authorized_hosts = {row[0] for row in rows}
    property_ids = {row[1] for row in rows}
    if authorized_hosts != hosts or len(property_ids) != 1:
        await _deny_property_access(request)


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
