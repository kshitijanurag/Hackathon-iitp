"""FastAPI + WebSocket server with Zero-ADB /ws/device, OS EventBus, and Proactive Insights."""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from src.brain.autonomy_policy import AutonomyPolicy
from src.brain.context_store import ContextStore
from src.brain.event_bus import EventBus
from src.brain.events import OSEvent
from src.brain.insight_engine import InsightEngine
from src.brain.orchestrator import VoiceOSOrchestrator
from src.brain.pii_guard import PIIGuard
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


class PreferencesRequest(BaseModel):
    preferences: dict[str, str]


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
    """Broadcasts live notifications, insights, confirmation prompts, and status to frontend clients."""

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


context_store = ContextStore()
autonomy_policy = AutonomyPolicy()
insight_engine = InsightEngine(store=context_store, policy=autonomy_policy)
event_bus = EventBus()
orchestrator = VoiceOSOrchestrator(context_store=context_store)
broadcaster = EventBroadcaster()


async def _handle_os_event(event: OSEvent) -> None:
    """Core background autonomy pipeline: correlate OS signal, apply L0-L3 policy, emit/act."""
    insight = await insight_engine.process_event(event)
    if insight is None:
        return

    payload = insight.model_dump()
    if insight.suppressed:
        logger.info("Insight %s suppressed (%s)", insight.insight_id, insight.suppression_reason)
        return

    await broadcaster.emit("proactive_insight", payload)

    # Also emit legacy notification event for simpler clients
    if event.event_type in ("notification", "sms"):
        await broadcaster.emit(
            "notification",
            {"brief": insight.spoken_brief, "app": event.source, "insight_id": insight.insight_id},
        )

    # Execute safe L1_auto rules automatically (never payment/scam/high-risk)
    action = insight.suggested_action
    if (
        insight.autonomy_level == "L1_auto"
        and action.risk_level == "low"
        and not insight.is_payment
        and not insight.is_scam_warning
        and action.action_type == "enable_power_saver"
        and orchestrator.remote_operator.is_connected
    ):
        context_store.update_insight_status(insight.insight_id, "auto_executing")
        result = await orchestrator.remote_operator.execute_goal(
            action.payload or "Turn on Power saving mode.",
            app_package=action.target or "com.android.settings",
            max_steps=10,
        )
        status_label = "executed" if result.success else "failed"
        context_store.update_insight_status(insight.insight_id, status_label)
        context_store.record_audit("L1_auto", insight.spoken_brief, "low", result.summary)
        await broadcaster.emit(
            "auto_action_executed",
            {"insight_id": insight.insight_id, "ok": result.success, "summary": result.summary},
        )


event_bus.subscribe(_handle_os_event)


async def _on_portal_event(event: PortalEvent) -> None:
    os_evt = OSEvent(
        event_type="sms" if event.event_type == "sms" else "notification",
        source=event.app_package or "mobilerun_portal",
        title=event.title,
        body=event.body,
        metadata=event.raw,
    )
    event_bus.enqueue(os_evt)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await orchestrator.initialize()
    event_bus.start()
    portal = PortalStreamClient(on_event=_on_portal_event)
    portal_task = asyncio.create_task(portal.run())
    try:
        yield
    finally:
        portal.stop()
        portal_task.cancel()
        await event_bus.stop()


app = FastAPI(title="Mobilerun Voice OS API", version="0.3.0", lifespan=lifespan)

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
        "version": "0.3.0",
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
        "pending_insights": len(context_store.get_insights(status="pending", limit=50)),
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
    context_store.record_audit("confirmation", "user_confirmed", "high", reply.spoken_text)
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
    context_store.record_audit("confirmation", "user_cancelled", "high", reply.spoken_text)
    await broadcaster.emit("reply", {"spoken_text": reply.spoken_text, "awaiting_confirmation": False})
    return CommandResponse(spoken_text=reply.spoken_text, awaiting_confirmation=False)


@app.post("/events", dependencies=[Depends(_verify_token)])
async def ingest_event(event: OSEvent) -> dict[str, Any]:
    """Ingest a background OS event over HTTP and return any generated ProactiveInsight."""
    insight = await insight_engine.process_event(event)
    if insight is not None and not insight.suppressed:
        await broadcaster.emit("proactive_insight", insight.model_dump())
    return {
        "accepted": True,
        "insight": insight.model_dump() if insight is not None else None,
    }


@app.get("/insights", dependencies=[Depends(_verify_token)])
async def list_insights(
    limit: int = 30,
    urgency: str | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    items = context_store.get_insights(limit=limit, urgency=urgency, status=status_filter)
    return {"insights": items}


@app.post("/insights/{insight_id}/approve", dependencies=[Depends(_verify_token)])
async def approve_insight(insight_id: str) -> dict[str, Any]:
    """Execute the suggested action attached to a proactive insight."""
    item = context_store.get_insight(insight_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Insight not found.")

    action = item.get("suggested_action") or {}
    action_type = action.get("action_type", "none")

    if action_type == "reply_notification" and orchestrator.remote_operator.is_connected:
        res = await orchestrator.remote_operator.reply_notification(
            str(action.get("target") or ""),
            str(action.get("payload") or ""),
        )
        ok = bool(res.get("ok", False))
        context_store.update_insight_status(insight_id, "executed" if ok else "failed")
        spoken = "Reply sent." if ok else "Could not send quick reply."
        context_store.record_audit("insight_approve", item["spoken_brief"], "medium", spoken)
        await broadcaster.emit("reply", {"spoken_text": spoken, "awaiting_confirmation": False})
        return {"ok": ok, "spoken_text": spoken, "method": "remote_input"}

    if action_type in ("run_command", "enable_power_saver") and action.get("payload"):
        reply = await orchestrator.handle_utterance(str(action["payload"]))
        context_store.update_insight_status(insight_id, "executed")
        return {
            "ok": True,
            "spoken_text": reply.spoken_text,
            "awaiting_confirmation": reply.awaiting_confirmation,
            "is_payment": reply.is_payment,
        }

    context_store.update_insight_status(insight_id, "acknowledged")
    return {"ok": True, "spoken_text": "Okay, noted."}


@app.post("/insights/{insight_id}/dismiss", dependencies=[Depends(_verify_token)])
async def dismiss_insight(insight_id: str) -> dict[str, Any]:
    updated = context_store.update_insight_status(insight_id, "dismissed")
    if not updated:
        raise HTTPException(status_code=404, detail="Insight not found.")
    return {"ok": True, "insight_id": insight_id, "status": "dismissed"}


@app.get("/context", dependencies=[Depends(_verify_token)])
async def get_context() -> dict[str, Any]:
    return context_store.build_context_snapshot()


@app.put("/preferences", dependencies=[Depends(_verify_token)])
async def update_preferences(req: PreferencesRequest) -> dict[str, Any]:
    for key, value in req.preferences.items():
        context_store.set_preference(key, value)
    return {"ok": True, "preferences": context_store.get_preferences()}


@app.websocket("/ws/device")
async def ws_device(ws: WebSocket, token: str | None = None) -> None:
    """Zero-ADB outbound WebSocket endpoint for the Android OS hooks & AccessibilityService."""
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
                context_store.set_device_state(
                    "device_info",
                    {"name": conn.info.device_name, "android_sdk": conn.info.android_sdk},
                )
                logger.info(
                    "Remote device hello: %s (SDK %d, %d packages)",
                    conn.info.device_name,
                    conn.info.android_sdk,
                    len(conn.info.installed_packages),
                )
                continue

            if msg_type == "os_event":
                try:
                    os_evt = OSEvent.model_validate(
                        {
                            "event_type": msg.get("event_type", "notification"),
                            "source": msg.get("source") or msg.get("package") or "android_os",
                            "title": msg.get("title", ""),
                            "body": msg.get("body", ""),
                            "timestamp": float(msg.get("timestamp") or time.time()),
                            "metadata": msg.get("metadata") or {},
                        }
                    )
                    event_bus.enqueue(os_evt)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Invalid os_event dropped: %s", exc)
                continue

            if msg_type == "notification":
                os_evt = OSEvent(
                    event_type="notification",
                    source=str(msg.get("package") or "android_os"),
                    title=str(msg.get("title") or ""),
                    body=str(msg.get("body") or ""),
                    metadata={
                        "notification_key": msg.get("notification_key", ""),
                        "has_inline_reply": bool(msg.get("has_inline_reply", False)),
                    },
                )
                event_bus.enqueue(os_evt)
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
