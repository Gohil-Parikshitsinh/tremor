from __future__ import annotations

from httpx import AsyncClient


async def test_overview_shape_on_seeded_data(client: AsyncClient) -> None:
    response = await client.get("/v1/overview")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "alerts_by_status",
        "alerts_by_severity",
        "stories_active_24h",
        "items_collected_24h",
        "top_districts",
    }
    assert isinstance(body["alerts_by_status"], dict)
    assert isinstance(body["alerts_by_severity"], dict)
    assert isinstance(body["stories_active_24h"], int)
    assert isinstance(body["items_collected_24h"], int)
    assert isinstance(body["top_districts"], list)
    assert len(body["top_districts"]) <= 5
    for entry in body["top_districts"]:
        assert set(entry) == {"district", "pending_count"}
