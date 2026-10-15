import os

import pytest
from fastapi.testclient import TestClient

from sga.api import create_app
from sga.config import Settings

pytestmark = pytest.mark.integration


@pytest.mark.skipif(
    os.getenv("SGA_RUN_CLAUDE_INTEGRATION") != "1"
    or not os.getenv("ANTHROPIC_API_KEY"),
    reason=(
        "set SGA_RUN_CLAUDE_INTEGRATION=1 and ANTHROPIC_API_KEY to run the "
        "potentially billable live Claude API smoke test"
    ),
)
def test_live_claude_seo_analysis() -> None:
    settings = Settings()
    response = TestClient(create_app(settings)).post(
        "/api/v1/seo/analyze",
        json={
            "url": "https://example.com/services",
            "http_status": 200,
            "page_title": "Local arborist services",
            "body_text": "Information about tree pruning services.",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["evidence"]["http_status"] == 200
    assert result["findings"]
    assert result["limitations"]
