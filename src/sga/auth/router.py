from __future__ import annotations

import hmac
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from sga.auth.schemas import (
    AccountCreateRequest,
    AccountPage,
    AccountResponse,
    AccountRoleRequest,
    AccountUpdateRequest,
    LoginRequest,
    SessionResponse,
)
from sga.auth.security import verify_digest
from sga.auth.service import (
    AccountNotFound,
    AuthConflict,
    AuthenticatedAccount,
    AuthenticationRateLimited,
    AuthenticationRejected,
    AuthServiceUnavailable,
)
from sga.database import DatabaseConfigurationError, DatabaseOperationError
from sga.database.models import Account


def _cookie_names(request: Request) -> tuple[str, str]:
    settings = request.app.state.settings
    if settings.auth_cookie_secure:
        return "__Host-sga_session", "__Host-sga_csrf"
    return "sga_session_dev", "sga_csrf_dev"


def validate_browser_request(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    response.headers["Cache-Control"] = "no-store"
    host = request.headers.get("host", "").strip().casefold()
    expected_scheme = "https" if settings.auth_cookie_secure else "http"
    if request.url.scheme != expected_scheme:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request transport does not match the configured auth mode",
        )
    if host not in settings.auth_allowed_hosts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unrecognized request host",
        )
    request_headers = set(request.headers.keys())
    forbidden_forwarding_headers = {"forwarded", "x-real-ip", "x-operator"}
    if forbidden_forwarding_headers.intersection(request_headers) or any(
        name.startswith(("x-forwarded-", "x-authenticated-"))
        for name in request_headers
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Forwarded identity and origin headers are not accepted",
        )

    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A configured browser Origin is required",
        )
    if origin is not None:
        normalized_origin = origin.rstrip("/")
        if normalized_origin not in settings.auth_allowed_origins:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Browser origin is not authorized",
            )
        origin_host = normalized_origin.split("://", 1)[1].casefold()
        if origin_host != host:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Browser origin and request host do not match",
            )
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site.casefold() not in {"same-origin", "none"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin browser requests are not authorized",
        )


router = APIRouter(dependencies=[Depends(validate_browser_request)])


async def _raise_admin_revalidation_failure(
    request: Request, exc: AuthenticationRejected
) -> None:
    try:
        await request.app.state.auth_service.record_authorization_denial(
            request.url.path
        )
    except (DatabaseConfigurationError, DatabaseOperationError) as audit_exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
        ) from audit_exc
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
    ) from exc


async def get_authenticated_account(request: Request) -> AuthenticatedAccount:
    session_cookie, _ = _cookie_names(request)
    token = request.cookies.get(session_cookie)
    try:
        principal = await request.app.state.auth_service.authenticate(token)
    except AuthenticationRejected as exc:
        try:
            await request.app.state.auth_service.record_authorization_denial(
                request.url.path
            )
        except (DatabaseConfigurationError, DatabaseOperationError) as audit_exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service is temporarily unavailable",
            ) from audit_exc
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        ) from exc
    except (
        AuthServiceUnavailable,
        DatabaseConfigurationError,
        DatabaseOperationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
        ) from exc
    request.state.authenticated_account = principal
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        await _require_valid_csrf(request, principal)
    return principal


async def get_authenticated_admin(
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_account)],
) -> AuthenticatedAccount:
    if "administrator" not in principal.roles:
        try:
            await request.app.state.auth_service.record_authorization_denial(
                request.url.path
            )
        except (DatabaseConfigurationError, DatabaseOperationError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service is temporarily unavailable",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required",
        )
    return principal


async def _require_valid_csrf(
    request: Request,
    principal: AuthenticatedAccount,
) -> None:
    _, csrf_cookie = _cookie_names(request)
    cookie_token = request.cookies.get(csrf_cookie, "")
    header_token = request.headers.get("x-csrf-token", "")
    if (
        not cookie_token
        or not header_token
        or not hmac.compare_digest(cookie_token, header_token)
        or not verify_digest(cookie_token, principal.csrf_digest)
    ):
        await _record_csrf_denial(request)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed",
        )


async def _record_csrf_denial(request: Request) -> None:
    try:
        await request.app.state.auth_service.record_authorization_denial(
            request.url.path
        )
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
        ) from exc


def _account_response(
    account: Account, roles: tuple[str, ...] | list[str]
) -> dict[str, object]:
    return {
        "account_id": account.account_id,
        "login_name": account.login_name,
        "display_name": account.display_name,
        "roles": list(roles),
        "is_enabled": account.is_enabled,
        "password_reset_required": account.password_reset_required,
        "created_at": account.created_at,
    }


@router.post(
    "/api/v1/auth/login",
    response_model=SessionResponse,
    tags=["authentication"],
)
async def login(
    payload: LoginRequest, request: Request, response: Response
) -> dict[str, object]:
    try:
        result = await request.app.state.auth_service.login(
            payload.login_name,
            payload.password.get_secret_value(),
        )
    except AuthenticationRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid login name or password",
        ) from exc
    except AuthenticationRateLimited as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Login is temporarily unavailable; retry later",
            headers={"Retry-After": "60"},
        ) from exc
    except (
        AuthServiceUnavailable,
        DatabaseConfigurationError,
        DatabaseOperationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid login request",
        ) from exc

    session_cookie, csrf_cookie = _cookie_names(request)
    secure = request.app.state.settings.auth_cookie_secure
    response.set_cookie(
        session_cookie,
        result.session_token,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
        max_age=request.app.state.settings.auth_session_lifetime_minutes * 60,
    )
    response.set_cookie(
        csrf_cookie,
        result.csrf_token,
        httponly=False,
        secure=secure,
        samesite="strict",
        path="/",
        max_age=request.app.state.settings.auth_session_lifetime_minutes * 60,
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "authenticated": True,
        "account": _account_response(result.principal.account, result.principal.roles),
        "expires_at": result.principal.expires_at,
    }


@router.get(
    "/api/v1/auth/session",
    response_model=SessionResponse,
    tags=["authentication"],
)
async def current_session(
    response: Response,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_account)],
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return {
        "authenticated": True,
        "account": _account_response(principal.account, principal.roles),
        "expires_at": principal.expires_at,
    }


@router.post(
    "/api/v1/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["authentication"],
)
async def logout(
    request: Request,
    response: Response,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_account)],
) -> Response:
    _, csrf_cookie = _cookie_names(request)
    cookie_token = request.cookies.get(csrf_cookie, "")
    header_token = request.headers.get("x-csrf-token", "")
    if (
        not cookie_token
        or not header_token
        or not hmac.compare_digest(cookie_token, header_token)
        or not verify_digest(cookie_token, principal.csrf_digest)
    ):
        await _record_csrf_denial(request)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed",
        )
    try:
        await request.app.state.auth_service.logout(principal)
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable",
        ) from exc
    session_cookie, csrf_cookie = _cookie_names(request)
    secure = request.app.state.settings.auth_cookie_secure
    response.delete_cookie(
        session_cookie, path="/", secure=secure, httponly=True, samesite="strict"
    )
    response.delete_cookie(
        csrf_cookie, path="/", secure=secure, httponly=False, samesite="strict"
    )
    response.headers["Cache-Control"] = "no-store"
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get(
    "/api/v1/admin/accounts",
    response_model=AccountPage,
    tags=["account administration"],
)
async def list_accounts(
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_admin)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, object]:
    try:
        items = await request.app.state.auth_service.list_accounts(
            principal, limit, offset
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is temporarily unavailable",
        ) from exc
    return {"items": items, "limit": limit, "offset": offset}


@router.post(
    "/api/v1/admin/accounts",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["account administration"],
)
async def create_account(
    payload: AccountCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_admin)],
) -> dict[str, object]:
    try:
        return await request.app.state.auth_service.create_account(
            principal,
            payload.login_name,
            payload.display_name,
            payload.role,
            payload.initial_password.get_secret_value(),
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except AuthConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid account request",
        ) from exc
    except (
        AuthServiceUnavailable,
        DatabaseConfigurationError,
        DatabaseOperationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is temporarily unavailable",
        ) from exc


@router.patch(
    "/api/v1/admin/accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["account administration"],
)
async def update_account(
    account_id: UUID,
    payload: AccountUpdateRequest,
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_admin)],
) -> Response:
    if payload.display_name is None and payload.is_enabled is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one account field must be supplied",
        )
    try:
        await request.app.state.auth_service.update_account(
            principal, account_id, payload.display_name, payload.is_enabled
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except AccountNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        ) from exc
    except AuthConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is temporarily unavailable",
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/api/v1/admin/accounts/{account_id}/role",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["account administration"],
)
async def change_account_role(
    account_id: UUID,
    payload: AccountRoleRequest,
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_admin)],
) -> Response:
    try:
        await request.app.state.auth_service.change_role(
            principal, account_id, payload.role
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except AccountNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        ) from exc
    except AuthConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is temporarily unavailable",
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/api/v1/admin/accounts/{account_id}/password-reset",
    status_code=status.HTTP_202_ACCEPTED,
    tags=["account administration"],
)
async def initiate_password_reset(
    account_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedAccount, Depends(get_authenticated_admin)],
) -> Response:
    try:
        await request.app.state.auth_service.initiate_password_reset(
            principal, account_id
        )
    except AuthenticationRejected as exc:
        await _raise_admin_revalidation_failure(request, exc)
    except AccountNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Account not found"
        ) from exc
    except (DatabaseConfigurationError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account service is temporarily unavailable",
        ) from exc
    return Response(
        status_code=status.HTTP_202_ACCEPTED,
        content='{"status":"password_reset_required"}',
        media_type="application/json",
    )
