import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws/stream/{camera_id}")
async def stream(websocket: WebSocket, camera_id: str) -> None:
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({"camera_id": camera_id, "type": "frame", "mode": "mock"})
            await asyncio.sleep(0.1)
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/ws/live-attendance")
async def live_attendance(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({"type": "attendance", "status": "connected"})
            await asyncio.sleep(5)
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/ws/live-feed")
async def live_feed(websocket: WebSocket) -> None:
    """Streams real-time detection boxes, recognized students, and harvested asset telemetry."""
    await websocket.accept()
    try:
        # Send initial connection handshake
        await websocket.send_json({
            "type": "telemetry_connected",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "ready",
            "fps": 30.0,
        })
        while True:
            # Receive client ping or filter parameters if sent
            try:
                msg = await asyncio.wait_for(websocket.receive_json(), timeout=1.0)
            except asyncio.TimeoutError:
                msg = None

            heartbeat = {
                "type": "stream_heartbeat",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "fps": 28.5,
                "active_tracks": 0,
                "verified_students": [],
                "echo": msg,
            }
            await websocket.send_json(heartbeat)
    except (WebSocketDisconnect, RuntimeError):
        return