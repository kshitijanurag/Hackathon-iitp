"""Unified OS event models for background autonomous reasoning."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

OSEventType = Literal[
    "notification",
    "calendar_event",
    "calendar_sync",
    "call_state",
    "sms",
    "battery",
    "network",
    "location",
    "foreground_app",
    "alarm",
    "device_state",
]

UrgencyLevel = Literal["critical", "actionable", "digest", "silent"]
AutonomyLevel = Literal["L0_silent", "L1_auto", "L2_suggest", "L3_gate"]


class OSEvent(BaseModel):
    """Normalized signal streamed from Android OS hooks (or Mobilerun Portal)."""

    event_type: OSEventType
    source: str = Field(default="android_os", description="Package name or OS service name.")
    title: str = ""
    body: str = ""
    timestamp: float = Field(default_factory=time.time)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SuggestedAction(BaseModel):
    """Optional executable action synthesized by InsightEngine."""

    action_type: Literal[
        "reply_notification",
        "run_command",
        "open_app",
        "enable_power_saver",
        "snooze_reminder",
        "none",
    ] = "none"
    target: str = Field(default="", description="Notification key, package name, or command target.")
    payload: str = Field(default="", description="Draft reply text or compiled voice command.")
    risk_level: Literal["low", "medium", "high"] = "medium"


class ProactiveInsight(BaseModel):
    """Correlated, human-friendly insight produced by InsightEngine."""

    insight_id: str
    event_type: OSEventType
    urgency: UrgencyLevel
    autonomy_level: AutonomyLevel
    spoken_brief: str
    reason: str = ""
    is_scam_warning: bool = False
    is_payment: bool = False
    suppressed: bool = False
    suppression_reason: str = ""
    suggested_action: SuggestedAction = Field(default_factory=SuggestedAction)
    created_at: float = Field(default_factory=time.time)
