"""Correlates OS events with calendar, device state, and preferences to generate proactive insights."""

from __future__ import annotations

import datetime
import json
import logging
import os
import time
import uuid
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from src.brain.autonomy_policy import AutonomyPolicy
from src.brain.context_store import ContextStore
from src.brain.events import AutonomyLevel, OSEvent, ProactiveInsight, SuggestedAction, UrgencyLevel
from src.brain.pii_guard import PIIGuard

logger = logging.getLogger(__name__)

IGNORED_SOURCES = {
    "android",
    "com.android.systemui",
    "com.mobilerun.portal",
    "com.samsung.android.app.routines",
}


class _LLMInsightDraft(BaseModel):
    urgency: UrgencyLevel
    autonomy_level: AutonomyLevel
    spoken_brief: str = Field(
        description="1 calm, natural spoken sentence in the user's preferred language summarizing insight & correlation."
    )
    reason: str = Field(default="", description="Short internal rationale.")
    suggested_action: SuggestedAction = Field(default_factory=SuggestedAction)


class InsightEngine:
    """Transforms raw OS signals into correlated, policy-checked ProactiveInsights."""

    FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview")

    def __init__(
        self,
        store: ContextStore,
        policy: AutonomyPolicy | None = None,
        *,
        model: str = "gemini-2.5-flash",
        dedupe_window_s: float = 15.0,
        use_llm: bool = True,
    ) -> None:
        self.store = store
        self.policy = policy or AutonomyPolicy()
        self.model = model
        self.dedupe_window_s = dedupe_window_s
        self.use_llm = use_llm
        self._recent_keys: dict[str, float] = {}
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            self._client = genai.Client(api_key=api_key)
        return self._client

    async def process_event(
        self,
        raw_event: OSEvent,
        *,
        now_ts: float | None = None,
    ) -> ProactiveInsight | None:
        """Persist event, correlate with world state, apply policy, and return insight (if noteworthy)."""
        if raw_event.source in IGNORED_SOURCES:
            return None

        event = self.store.record_event(raw_event)
        ts = now_ts if now_ts is not None else time.time()

        # Pure state sync events update WorldState silently without bothering the user
        if event.event_type in ("calendar_sync", "foreground_app", "location", "network", "device_state"):
            return None

        # Deduplicate noisy identical notifications/SMS within window
        dedupe_key = f"{event.event_type}:{event.source}:{event.title}:{event.body}"
        last_seen = self._recent_keys.get(dedupe_key)
        if last_seen is not None and (ts - last_seen) < self.dedupe_window_s:
            return None
        self._recent_keys[dedupe_key] = ts

        context = self.store.build_context_snapshot(now=ts)
        prefs = context.get("user_preferences") or {}
        preferred_lang = prefs.get("language", "Hinglish")

        insight = self._deterministic_insight(event, context, preferred_lang)
        if insight is None and self.use_llm and event.event_type in ("notification", "sms", "call_state", "alarm"):
            insight = await self._llm_insight(event, context, preferred_lang)

        if insight is None:
            insight = self._fallback_insight(event, context, preferred_lang)

        insight = self.policy.apply(insight, event, context, now_ts=ts)
        insight.spoken_brief = PIIGuard.redact(insight.spoken_brief)
        self.store.save_insight(insight, status="suppressed" if insight.suppressed else "pending")
        return insight

    def _deterministic_insight(
        self,
        event: OSEvent,
        context: dict[str, Any],
        preferred_lang: str,
    ) -> ProactiveInsight | None:
        combined = f"{event.title} {event.body}"
        prefs = context.get("user_preferences") or {}

        # 1. Scam / phishing alert (highest safety priority)
        if self.policy.is_scam_text(combined):
            return ProactiveInsight(
                insight_id=uuid.uuid4().hex[:12],
                event_type=event.event_type,
                urgency="critical",
                autonomy_level="L3_gate",
                spoken_brief=(
                    f"Warning: {event.title or 'This message'} looks suspicious — "
                    "do not share OTP, PIN, or click any link."
                    if preferred_lang.lower() == "english"
                    else f"Savdhan: {event.title or 'yeh message'} suspicious lag raha hai — "
                    "OTP, PIN ya kisi link pe click mat karna."
                ),
                reason="Matched phishing/scam heuristic.",
                is_scam_warning=True,
                suggested_action=SuggestedAction(action_type="none", risk_level="high"),
            )

        # 2. Low battery proactive rule
        if event.event_type == "battery":
            level = int(event.metadata.get("level", 100))
            charging = bool(event.metadata.get("charging", False))
            if charging or level > 15:
                return None
            auto_saver = str(prefs.get("auto_power_saver", "on")).lower() == "on"
            return ProactiveInsight(
                insight_id=uuid.uuid4().hex[:12],
                event_type="battery",
                urgency="actionable",
                autonomy_level="L1_auto" if auto_saver else "L2_suggest",
                spoken_brief=(
                    f"Battery is at {level}%. Turning on power saving mode."
                    if auto_saver and preferred_lang.lower() == "english"
                    else (
                        f"Bhai, battery sirf {level}% bachi hai — power saving mode on kar raha hoon."
                        if auto_saver
                        else f"Battery sirf {level}% bachi hai — power saving on kar du?"
                    )
                ),
                reason=f"Battery dropped to {level}% while unplugged.",
                suggested_action=SuggestedAction(
                    action_type="enable_power_saver",
                    target="com.android.settings",
                    payload="Open Settings, navigate to Battery or Device care, and turn on Power saving mode.",
                    risk_level="low",
                ),
            )

        return None

    async def _llm_insight(
        self,
        event: OSEvent,
        context: dict[str, Any],
        preferred_lang: str,
    ) -> ProactiveInsight | None:
        upcoming = context.get("upcoming_calendar") or []
        calendar_text = [
            {
                "title": e["title"],
                "start": datetime.datetime.fromtimestamp(e["start_ts"]).strftime("%H:%M"),
                "end": datetime.datetime.fromtimestamp(e["end_ts"]).strftime("%H:%M"),
                "location": e.get("location", ""),
            }
            for e in upcoming[:5]
        ]

        has_inline_reply = bool(event.metadata.get("has_inline_reply"))
        notif_key = str(event.metadata.get("notification_key") or "")

        system_instruction = (
            "You are the Proactive Insight Engine of Phone OS for Voice, an AI accessibility layer "
            "for elderly, less tech-savvy, and specially-abled Android users.\n"
            f"Reply strictly in {preferred_lang}.\n"
            "Your job:\n"
            "1. Correlate the incoming OS event with upcoming_calendar, device_state, and user_preferences.\n"
            "2. Assign urgency: 'critical' (urgent call/safety), 'actionable' (worth asking now), "
            "'digest' (low priority/promo), or 'silent'.\n"
            "3. Assign autonomy_level: 'L0_silent', 'L1_auto' (safe non-financial), 'L2_suggest' (ask user), "
            "or 'L3_gate' (payments/money/sensitive).\n"
            "4. Produce ONE calm, clear spoken sentence mentioning any calendar conflict or context.\n"
            "5. Never read raw package names, timestamps, or JSON logs.\n"
            f"6. Inline reply available: {has_inline_reply} (notification_key='{notif_key}'). "
            "If replying to a notification makes sense and inline reply is available, use action_type='reply_notification' "
            "with target=notification_key and payload=<short draft reply>."
        )

        payload = {
            "event": event.model_dump(),
            "upcoming_calendar": calendar_text,
            "device_state": context.get("device_state") or {},
            "user_preferences": context.get("user_preferences") or {},
        }

        client = self._get_client()
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=_LLMInsightDraft,
            temperature=0.2,
        )
        candidates = [self.model, *(m for m in self.FALLBACK_MODELS if m != self.model)]
        for model_name in candidates:
            try:
                resp = await client.aio.models.generate_content(
                    model=model_name,
                    contents=json.dumps(payload),
                    config=config,
                )
                draft = _LLMInsightDraft.model_validate_json(resp.text)
                return ProactiveInsight(
                    insight_id=uuid.uuid4().hex[:12],
                    event_type=event.event_type,
                    urgency=draft.urgency,
                    autonomy_level=draft.autonomy_level,
                    spoken_brief=draft.spoken_brief,
                    reason=draft.reason,
                    is_payment=self.policy.is_payment_text(f"{event.title} {event.body}"),
                    suggested_action=draft.suggested_action,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("InsightEngine model %s failed (%s); trying fallback...", model_name, exc)
        return None

    def _fallback_insight(
        self,
        event: OSEvent,
        context: dict[str, Any],
        preferred_lang: str,
    ) -> ProactiveInsight:
        upcoming = context.get("upcoming_calendar") or []
        conflict_note = ""
        if upcoming and event.event_type in ("notification", "sms"):
            evt = upcoming[0]
            end_str = datetime.datetime.fromtimestamp(evt["end_ts"]).strftime("%H:%M")
            conflict_note = f" (Calendar note: '{evt['title']}' until {end_str})"

        is_pay = self.policy.is_payment_text(f"{event.title} {event.body}")
        has_inline_reply = bool(event.metadata.get("has_inline_reply"))
        notif_key = str(event.metadata.get("notification_key") or "")

        action = SuggestedAction(action_type="none", risk_level="low")
        if has_inline_reply and notif_key and not is_pay:
            action = SuggestedAction(
                action_type="reply_notification",
                target=notif_key,
                payload="Okay, I will check and get back to you soon.",
                risk_level="medium",
            )

        sender = event.title or event.source
        brief = f"{sender}: {event.body}{conflict_note}" if event.body else f"Update from {sender}{conflict_note}"
        if preferred_lang.lower() != "english" and conflict_note:
            evt = upcoming[0]
            end_str = datetime.datetime.fromtimestamp(evt["end_ts"]).strftime("%H:%M")
            brief = f"{sender} ka message hai: {event.body} — dhyan rahe, '{evt['title']}' {end_str} baje tak hai."

        return ProactiveInsight(
            insight_id=uuid.uuid4().hex[:12],
            event_type=event.event_type,
            urgency="actionable" if (event.event_type in ("notification", "sms", "call_state", "alarm")) else "digest",
            autonomy_level="L3_gate" if is_pay else "L2_suggest",
            spoken_brief=brief,
            reason="Rule-based fallback insight.",
            is_payment=is_pay,
            suggested_action=action,
        )
