from fastapi.testclient import TestClient

from sga.api import create_app
from sga.config import Settings


def test_dashboard_static_assets_and_content_security_policy():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert 'id="login-form"' in response.text
        assert 'id="audit-form"' in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store"
        script = client.get("/dashboard.js")
        assert script.status_code == 200
        assert "innerHTML" not in script.text
        assert "localStorage" not in script.text
        assert client.get("/dashboard.css").status_code == 200
        assert client.get("/../.env").status_code == 404
