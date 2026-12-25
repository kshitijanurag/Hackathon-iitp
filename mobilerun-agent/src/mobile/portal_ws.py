"""WebSocket and HTTP client for Mobilerun Portal notification & SMS events."""

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import websockets

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PortalEvent:
    """Normalized event received from Mobilerun Portal."""

    event_type: str
    app_package: str
    title: str
    body: str
    raw: dict[str, Any]


class PortalStreamClient:
    """Maintains a resilient WebSocket connection to Mobilerun Portal (:8081)."""

    def __init__(
        self,
        ws_url: str | None = None,
        auth_token: str | None = None,
        on_event: Callable[[PortalEvent], Awaitable[None]] | None = None,
    ) -> None:
        self.ws_url = ws_url or os.getenv("PORTAL_WS_URL", "ws://127.0.0.1:8081")
        self.auth_token = auth_token or os.getenv("PORTAL_AUTH_TOKEN", "")
        self.on_event = on_event
        self.queue: asyncio.Queue[PortalEvent] = asyncio.Queue()
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        """Connect and stream events with automatic exponential backoff."""
        backoff = 5.0
        logged_once = False
        headers = {"Authorization": f"Bearer {self.auth_token}"} if self.auth_token else {}

        while not self._stop.is_set():
            try:
                async with websockets.connect(self.ws_url, additional_headers=headers) as ws:
                    logger.info("Connected to Mobilerun Portal WS at %s", self.ws_url)
                    backoff = 5.0
                    logged_once = False
                    async for raw_msg in ws:
                        if self._stop.is_set():
                            break
                        event = self._parse_event(raw_msg)
                        if event is None:
                            continue
                        await self.queue.put(event)
                        if self.on_event is not None:
                            await self.on_event(event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if not logged_once:
                    logger.info("Portal WS (%s) unavailable (%s); continuing without background notifications.", self.ws_url, exc)
                    logged_once = True
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)

    @staticmethod
    def _parse_event(raw_msg: str | bytes) -> PortalEvent | None:
        try:
            data = json.loads(raw_msg)
        except json.JSONDecodeError:
            return None

        event_type = str(data.get("type") or data.get("event") or "notification")
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        title = str(payload.get("title") or payload.get("sender") or "")
        body = str(payload.get("text") or payload.get("body") or payload.get("message") or "")
        app_package = str(payload.get("packageName") or payload.get("package") or "")

        if not (title or body):
            return None

        return PortalEvent(
            event_type=event_type,
            app_package=app_package,
            title=title,
            body=body,
            raw=data,
        )
