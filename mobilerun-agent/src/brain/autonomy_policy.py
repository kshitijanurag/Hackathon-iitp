"""Tiered L0-L3 autonomy rules, quiet hours, in-call suppression, and scam detection."""

from __future__ import annotations

import datetime
import re
import time
from typing import Any

from src.brain.events import OSEvent, ProactiveInsight

_SCAM_RE = re.compile(
    r"(?i)\b("
    r"kyc\s*(expired|update|suspended|blocked)|"
    r"account\s*(will\s*be\s*)?(blocked|suspended|frozen)|"
    r"share\s*(your\s*)?(otp|pin|cvv)|"
    r"lottery|prize\s*won|claim\s*reward|click\s*immediately|urgent\s*verification"
    r")\b"
)

_PAYMENT_RE = re.compile(
    r"(?i)\b(pay|payment|upi|auto[- ]?debit|renewal|transfer|transaction|mandate|debit|credit\s*card|bill\s*due)\b"
)


class AutonomyPolicy:
    """Decides whether an insight runs automatically, whispers, gates, or stays silent."""

    def __init__(
        self,
        *,
        quiet_start_hour: int = 23,
        quiet_end_hour: int = 7,
        cooldown_s: float = 20.0,
    ) -> None:
        self.quiet_start_hour = quiet_start_hour
        self.quiet_end_hour = quiet_end_hour
        self.cooldown_s = cooldown_s
        self._last_emitted_by_source: dict[str, float] = {}

    @staticmethod
    def is_scam_text(text: str) -> bool:
        return bool(_SCAM_RE.search(text or ""))

    @staticmethod
    def is_payment_text(text: str) -> bool:
        return bool(_PAYMENT_RE.search(text or ""))

    def in_quiet_hours(self, *, now_ts: float | None = None) -> bool:
        dt = datetime.datetime.fromtimestamp(now_ts if now_ts is not None else time.time())
        hour = dt.hour
        if self.quiet_start_hour > self.quiet_end_hour:
            return hour >= self.quiet_start_hour or hour < self.quiet_end_hour
        return self.quiet_start_hour <= hour < self.quiet_end_hour

    def apply(
        self,
        insight: ProactiveInsight,
        event: OSEvent,
        context_snapshot: dict[str, Any],
        *,
        now_ts: float | None = None,
    ) -> ProactiveInsight:
        """Apply safety, anti-spam, quiet-hours, and in-call suppression rules."""
        ts = now_ts if now_ts is not None else time.time()
        combined = f"{event.title} {event.body} {insight.spoken_brief}"
        prefs = context_snapshot.get("user_preferences") or {}
        device_state = context_snapshot.get("device_state") or {}

        # 1. Hard scam & payment safety gates (never suppressed, never auto-executed)
        if insight.is_scam_warning or self.is_scam_text(combined):
            insight.is_scam_warning = True
            insight.urgency = "critical"
            insight.autonomy_level = "L3_gate"
            insight.suppressed = False
            insight.suppression_reason = ""
            insight.suggested_action.risk_level = "high"
            return insight

        if insight.is_payment or self.is_payment_text(combined):
            insight.is_payment = True
            if insight.autonomy_level in ("L0_silent", "L1_auto"):
                insight.autonomy_level = "L3_gate"
            insight.suggested_action.risk_level = "high"

        # 2. Check quiet hours (allow only critical insights)
        quiet_enabled = str(prefs.get("quiet_hours", "on")).lower() != "off"
        if quiet_enabled and self.in_quiet_hours(now_ts=ts) and insight.urgency != "critical":
            insight.suppressed = True
            insight.suppression_reason = "quiet_hours"
            insight.urgency = "digest"
            insight.autonomy_level = "L0_silent"
            return insight

        # 3. Check active call suppression (allow only critical insights)
        call_state = str((device_state.get("call_state") or {}).get("state") or "").lower()
        if call_state in ("ringing", "offhook") and insight.urgency != "critical":
            insight.suppressed = True
            insight.suppression_reason = "active_call"
            insight.urgency = "digest"
            insight.autonomy_level = "L0_silent"
            return insight

        # 4. Per-source anti-spam cooldown (non-critical only)
        if insight.urgency != "critical" and event.source:
            last_ts = self._last_emitted_by_source.get(event.source)
            if last_ts is not None and (ts - last_ts) < self.cooldown_s:
                insight.suppressed = True
                insight.suppression_reason = "cooldown"
                insight.urgency = "digest"
                insight.autonomy_level = "L0_silent"
                return insight
            self._last_emitted_by_source[event.source] = ts

        return insight
