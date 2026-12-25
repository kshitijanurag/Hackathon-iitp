"""Deterministic + LLM risk-gated confirmation state machine with TTL."""

import re
import time
from dataclasses import dataclass, field

from src.brain.intent_compiler import SubTaskPlan

CONFIRMATION_TTL_S = 60.0

PAYMENT_PACKAGES = {
    "com.google.android.apps.nbu.paisa.user",  # Google Pay
    "com.phonepe.app",
    "net.one97.paytm",
}

_PAYMENT_RE = re.compile(
    r"\b(pay|payment|checkout|upi|transfer|razorpay|stripe|billing|bank|card|wallet|cvv)\b|upi://",
    re.IGNORECASE,
)
_HIGH_RISK_RE = re.compile(
    r"\b(send|reply|message|post|tweet|delete|remove|uninstall|book|order|confirm|purchase|buy|reset)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PendingAction:
    """A high-risk or payment subtask waiting for explicit user confirmation."""

    subtask: SubTaskPlan
    user_language: str
    original_utterance: str
    is_payment: bool = False
    created_at: float = field(default_factory=time.monotonic)
    remaining_subtasks: list[SubTaskPlan] = field(default_factory=list)

    @property
    def is_expired(self) -> bool:
        return (time.monotonic() - self.created_at) > CONFIRMATION_TTL_S


class GuardrailManager:
    """Enforces deterministic risk policies and holds high-risk actions until confirmed."""

    def __init__(self) -> None:
        self.pending: PendingAction | None = None

    @property
    def has_pending(self) -> bool:
        if self.pending is not None and self.pending.is_expired:
            self.pending = None
        return self.pending is not None

    @staticmethod
    def is_payment_action(subtask: SubTaskPlan) -> bool:
        if subtask.app_package in PAYMENT_PACKAGES:
            return True
        text = f"{subtask.goal} {subtask.deep_link or ''}"
        return bool(_PAYMENT_RE.search(text))

    @classmethod
    def effective_risk(cls, subtask: SubTaskPlan) -> str:
        """Override LLM risk_level deterministically for payment & high-impact actions."""
        if cls.is_payment_action(subtask):
            return "high"
        text = f"{subtask.goal} {subtask.deep_link or ''}"
        if _HIGH_RISK_RE.search(text):
            return "high"
        return subtask.risk_level

    def stage(
        self,
        subtask: SubTaskPlan,
        user_language: str,
        original_utterance: str,
        remaining: list[SubTaskPlan],
    ) -> tuple[str, bool]:
        """Hold a high-risk action and return (confirmation_prompt, is_payment)."""
        is_payment = self.is_payment_action(subtask)
        self.pending = PendingAction(
            subtask=subtask,
            user_language=user_language,
            original_utterance=original_utterance,
            is_payment=is_payment,
            remaining_subtasks=remaining,
        )
        if is_payment:
            prompt = (
                subtask.confirmation_prompt
                or f"Payment gateway detected for: {subtask.goal}. Say confirm to proceed or cancel."
            )
        else:
            prompt = (
                subtask.confirmation_prompt
                or f"Should I proceed with: {subtask.goal}? Say confirm or cancel."
            )
        return prompt, is_payment

    def pop_pending(self) -> PendingAction | None:
        if self.pending is not None and self.pending.is_expired:
            self.pending = None
            return None
        action = self.pending
        self.pending = None
        return action

    def clear(self) -> None:
        self.pending = None
