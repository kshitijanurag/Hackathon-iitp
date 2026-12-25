"""Proactive notification triage: filters noise and summarizes into 1-sentence voice briefs."""

import time
from collections import deque

from src.brain.pii_guard import PIIGuard
from src.mobile.portal_ws import PortalEvent

IGNORED_PACKAGES = {
    "android",
    "com.android.systemui",
    "com.mobilerun.portal",
    "com.samsung.android.app.routines",
}


class NotificationTriage:
    """Deduplicates incoming Portal events and formats concise triage prompts."""

    def __init__(self, max_history: int = 20, dedupe_window_s: float = 15.0) -> None:
        self.history: deque[PortalEvent] = deque(maxlen=max_history)
        self._recent_keys: dict[str, float] = {}
        self.dedupe_window_s = dedupe_window_s

    def ingest(self, event: PortalEvent) -> str | None:
        """Return a short context brief if the event is worth surfacing by voice, else None."""
        if event.app_package in IGNORED_PACKAGES:
            return None

        key = f"{event.app_package}:{event.title}:{event.body}"
        now = time.monotonic()
        last_seen = self._recent_keys.get(key)
        if last_seen is not None and (now - last_seen) < self.dedupe_window_s:
            return None

        self._recent_keys[key] = now
        self.history.append(event)
        safe_title = PIIGuard.redact(event.title)
        safe_body = PIIGuard.redact(event.body)
        return f"New notification from {event.app_package or 'phone'} — {safe_title}: {safe_body}"
