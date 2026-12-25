"""Async publish/subscribe EventBus for background OS events and proactive insights."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from src.brain.events import OSEvent

logger = logging.getLogger(__name__)

EventHandler = Callable[[OSEvent], Awaitable[None]]


class EventBus:
    """Decouples OS event ingestion from reasoning, triage, and UI broadcasting."""

    def __init__(self) -> None:
        self._subscribers: list[EventHandler] = []
        self._queue: asyncio.Queue[OSEvent] = asyncio.Queue(maxsize=500)
        self._worker_task: asyncio.Task[None] | None = None

    def subscribe(self, handler: EventHandler) -> None:
        self._subscribers.append(handler)

    async def publish(self, event: OSEvent) -> None:
        """Process event through all subscribers immediately (for deterministic pipelines)."""
        for handler in list(self._subscribers):
            try:
                await handler(event)
            except Exception:  # noqa: BLE001
                logger.exception("EventBus subscriber failed for event_type=%s", event.event_type)

    def enqueue(self, event: OSEvent) -> bool:
        """Non-blocking enqueue for high-frequency background event streams."""
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._queue.put_nowait(event)
            return True
        except asyncio.QueueFull:
            return False

    def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None

    async def _worker(self) -> None:
        while True:
            event = await self._queue.get()
            await self.publish(event)
            self._queue.task_done()
