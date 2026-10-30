from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient

from sga.auth.cache_middleware import AuthNoStoreMiddleware


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(AuthNoStoreMiddleware)

    @app.get("/api/v1/auth/session")
    def session(response: Response) -> dict[str, bool]:
        response.headers["Cache-Control"] = "private"
        return {"authenticated": True}

    @app.get("/api/v1/auth/rejected")
    def rejected() -> None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    @app.get("/api/v1/admin/accounts")
    def accounts() -> dict[str, list[str]]:
        return {"accounts": []}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def test_auth_success_response_uses_no_store() -> None:
    response = TestClient(_app()).get("/api/v1/auth/session")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_auth_error_response_uses_no_store() -> None:
    response = TestClient(_app()).get("/api/v1/auth/rejected")

    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"


def test_admin_response_uses_no_store() -> None:
    response = TestClient(_app()).get("/api/v1/admin/accounts")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_unrelated_health_response_is_unchanged() -> None:
    response = TestClient(_app()).get("/health")

    assert response.status_code == 200
    assert "cache-control" not in response.headers
