"""WS /v1/alerts/ws: sends one snapshot of pending alerts on connect.

Phase 0 ships only the contract (connect, receive a snapshot, stay open); pushing
live updates as alerts change is for whichever later phase owns alert generation.
"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.db.session import get_sessionmaker
from api.services import alerts as alerts_service

router = APIRouter(tags=["alerts-ws"])


@router.websocket("/v1/alerts/ws")
async def alerts_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        async with get_sessionmaker()() as session:
            pending, total = await alerts_service.list_alerts(
                session, status="pending", limit=50, offset=0
            )
        await websocket.send_json(
            {
                "type": "snapshot",
                "pending_count": total,
                "alerts": [alert.model_dump(mode="json") for alert in pending],
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        return
