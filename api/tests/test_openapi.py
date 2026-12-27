from __future__ import annotations

from api.main import app

EXPECTED_PATHS = {
    "/health",
    "/ready",
    "/v1/alerts",
    "/v1/alerts/{alert_id}",
    "/v1/alerts/{alert_id}/review",
    "/v1/stories",
    "/v1/stories/{story_id}",
    "/v1/map/hotspots",
    "/v1/items",
    "/v1/labels",
    "/v1/labels/next",
    "/v1/labels/progress",
    "/v1/labels/{label_id}",
    "/v1/labels/export",
    # Phase C additions
    "/v1/alerts/queue",
    "/v1/stories/{story_id}/items",
    "/v1/stories/{story_id}/signals",
    "/v1/overview",
}


def test_openapi_exposes_every_contract_endpoint() -> None:
    schema = app.openapi()
    assert set(schema["paths"]) >= EXPECTED_PATHS
