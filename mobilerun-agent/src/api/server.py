"""FastAPI + WebSocket server so the frontend / Android app can drive the Voice OS backend."""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.brain.orchestrator import VoiceOSOrchestrator
from src.brain.triage import NotificationTriage
from src.mobile.portal_ws import PortalEvent, PortalStreamClient

logger = logging.getLogger(__name__)


class CommandRequest(BaseModel):
    utterance: str


class CommandResponse(BaseModel):
    spoken_text: str
    awaiting_confirmation: bool
    outcomes: list[str] | None = None


class EventBroadcaster:
    """Broadcasts live notifications and agent state to connected frontend clients."""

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


app = FastAPI(title="Mobilerun Voice OS API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "device": orchestrator.runner.device_serial or "default",
        "apps_cached": len(orchestrator.registry.category_defaults),
        "awaiting_confirmation": orchestrator.guardrails.has_pending,
    }


@app.post("/command", response_model=CommandResponse)
async def run_command(req: CommandRequest) -> CommandResponse:
    await broadcaster.emit("utterance", {"text": req.utterance})
    reply = await orchestrator.handle_utterance(req.utterance)
    await broadcaster.emit(
        "reply",
        {"spoken_text": reply.spoken_text, "awaiting_confirmation": reply.awaiting_confirmation},
    )
    return CommandResponse(
        spoken_text=reply.spoken_text,
        awaiting_confirmation=reply.awaiting_confirmation,
        outcomes=reply.outcomes,
    )


@app.post("/confirm", response_model=CommandResponse)
async def confirm_action() -> CommandResponse:
    reply = await orchestrator.confirm_pending()
    await broadcaster.emit("reply", {"spoken_text": reply.spoken_text, "awaiting_confirmation": False})
    return CommandResponse(
        spoken_text=reply.spoken_text,
        awaiting_confirmation=reply.awaiting_confirmation,
        outcomes=reply.outcomes,
    )


@app.post("/cancel", response_model=CommandResponse)
async def cancel_action() -> CommandResponse:
    reply = orchestrator.cancel_pending()
    await broadcaster.emit("reply", {"spoken_text": reply.spoken_text, "awaiting_confirmation": False})
    return CommandResponse(spoken_text=reply.spoken_text, awaiting_confirmation=False)


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket) -> None:
    await broadcaster.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        broadcaster.disconnect(ws)
