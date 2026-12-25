"""FastAPI + WebSocket server with optional bearer auth, PII redaction, and payment prompts."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.brain.orchestrator import VoiceOSOrchestrator
from src.brain.pii_guard import PIIGuard
from src.brain.triage import NotificationTriage
from src.mobile.deep_links import run_adb
from src.mobile.portal_ws import PortalEvent, PortalStreamClient

logger = logging.getLogger(__name__)


class CommandRequest(BaseModel):
    utterance: str


class CommandResponse(BaseModel):
    spoken_text: str
    awaiting_confirmation: bool
    is_payment: bool = False
    outcomes: list[str] | None = None


def _verify_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("API_AUTH_TOKEN", "").strip()
    if not expected:
        return
    if authorization != f"Bearer {expected}":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API bearer token.",
        )


class EventBroadcaster:
    """Broadcasts live notifications, confirmation prompts, and status to frontend clients."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in self.clients:
            try:
                await ws.send_json({"type": event_type, "data": payload})
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


orchestrator = VoiceOSOrchestrator()
triage = NotificationTriage()
broadcaster = EventBroadcaster()


async def _on_portal_event(event: PortalEvent) -> None:
    brief = triage.ingest(event)
    if brief:
        await broadcaster.emit("notification", {"brief": brief, "app": event.app_package})


@asynccontextmanager
async def lifespan(_: FastAPI):
    await orchestrator.initialize()
    portal = PortalStreamClient(on_event=_on_portal_event)
    portal_task = asyncio.create_task(portal.run())
    try:
        yield
    finally:
        portal.stop()
        portal_task.cancel()


app = FastAPI(title="Mobilerun Voice OS API", version="0.2.0", lifespan=lifespan)

_cors_raw = os.getenv("CORS_ORIGINS", "*").strip()
_cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, Any]:
    remote_connected = orchestrator.remote_operator.is_connected
    adb_connected = False
    if not remote_connected:
        code, adb_state = await run_adb(["get-state"], serial=orchestrator.runner.device_serial)
        adb_connected = code == 0 and adb_state == "device"
    return {
        "status": "ok",
        "execution_mode": orchestrator.execution_mode,
        "remote_connected": remote_connected,
        "adb_connected": adb_connected,
        "device": (
            orchestrator.remote_operator.connection.info.device_name
            if orchestrator.remote_operator.connection
            else (orchestrator.runner.device_serial or "default")
        ),
        "apps_cached": len(orchestrator.registry.category_defaults),
        "awaiting_confirmation": orchestrator.guardrails.has_pending,
    }


@app.post("/command", response_model=CommandResponse, dependencies=[Depends(_verify_token)])
async def run_command(req: CommandRequest) -> CommandResponse:
    safe_utterance = PIIGuard.redact(req.utterance)
    await broadcaster.emit("utterance", {"text": safe_utterance})
    reply = await orchestrator.handle_utterance(req.utterance)
    event_name = "confirmation_required" if reply.awaiting_confirmation else "reply"
    await broadcaster.emit(
        event_name,
        {
            "spoken_text": reply.spoken_text,
            "awaiting_confirmation": reply.awaiting_confirmation,
            "is_payment": reply.is_payment,
        },
    )
    return CommandResponse(
        spoken_text=reply.spoken_text,
        awaiting_confirmation=reply.awaiting_confirmation,
        is_payment=reply.is_payment,
        outcomes=reply.outcomes,
    )


@app.post("/confirm", response_model=CommandResponse, dependencies=[Depends(_verify_token)])
async def confirm_action() -> CommandResponse:
    reply = await orchestrator.confirm_pending()
    await broadcaster.emit(
        "reply",
        {
            "spoken_text": reply.spoken_text,
            "awaiting_confirmation": reply.awaiting_confirmation,
            "is_payment": reply.is_payment,
        },
    )
    return CommandResponse(
        spoken_text=reply.spoken_text,
        awaiting_confirmation=reply.awaiting_confirmation,
        is_payment=reply.is_payment,
        outcomes=reply.outcomes,
    )


@app.post("/cancel", response_model=CommandResponse, dependencies=[Depends(_verify_token)])
async def cancel_action() -> CommandResponse:
    reply = orchestrator.cancel_pending()
    await broadcaster.emit("reply", {"spoken_text": reply.spoken_text, "awaiting_confirmation": False})
    return CommandResponse(spoken_text=reply.spoken_text, awaiting_confirmation=False)


@app.websocket("/ws/device")
async def ws_device(ws: WebSocket, token: str | None = None) -> None:
    """Zero-ADB outbound WebSocket endpoint for the Android AccessibilityService app."""
    expected = os.getenv("API_AUTH_TOKEN", "").strip()
    if expected and token != expected:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await ws.accept()
    conn = orchestrator.remote_operator.attach(ws)
    await broadcaster.emit("device_status", {"connected": True, "mode": "remote_ws"})

    try:
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                continue

            msg_type = msg.get("type")
            if msg_type == "ping":
                await ws.send_json({"type": "pong"})
                continue

            if msg_type == "device_hello":
                conn.handle_incoming(msg)
                if conn.info.installed_packages:
                    orchestrator.registry.update_from_packages(conn.info.installed_packages)
                logger.info(
                    "Remote device hello: %s (SDK %d, %d packages)",
                    conn.info.device_name,
                    conn.info.android_sdk,
                    len(conn.info.installed_packages),
                )
                continue

            if msg_type == "notification":
                event = PortalEvent(
                    event_type="notification",
                    app_package=str(msg.get("package") or ""),
                    title=str(msg.get("title") or ""),
                    body=str(msg.get("body") or ""),
                    raw=msg,
                )
                await _on_portal_event(event)
                continue

            conn.handle_incoming(msg)
    except WebSocketDisconnect:
        pass
    finally:
        orchestrator.remote_operator.detach(conn)
        await broadcaster.emit("device_status", {"connected": False, "mode": orchestrator.execution_mode})


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket, token: str | None = None) -> None:
    expected = os.getenv("API_AUTH_TOKEN", "").strip()
    if expected and token != expected:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await broadcaster.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        broadcaster.disconnect(ws)
