"""Risk-gated confirmation state machine for hands-free safety."""

from dataclasses import dataclass, field

from src.brain.intent_compiler import SubTaskPlan


@dataclass(slots=True)
class PendingAction:
    """A high-risk subtask waiting for user voice confirmation."""

    subtask: SubTaskPlan
    user_language: str
    original_utterance: str
    remaining_subtasks: list[SubTaskPlan] = field(default_factory=list)


class GuardrailManager:
    """Tracks pending high-risk confirmations and supports confirm/cancel/modify."""

    def __init__(self) -> None:
        self.pending: PendingAction | None = None

    @property
    def has_pending(self) -> bool:
        return self.pending is not None

    def stage(
        self,
        subtask: SubTaskPlan,
        user_language: str,
        original_utterance: str,
        remaining: list[SubTaskPlan],
    ) -> str:
        """Hold a high-risk action and return the spoken confirmation prompt."""
        self.pending = PendingAction(
            subtask=subtask,
            user_language=user_language,
            original_utterance=original_utterance,
            remaining_subtasks=remaining,
        )
        return subtask.confirmation_prompt or f"Should I proceed with: {subtask.goal}? Say confirm or cancel."

    def pop_pending(self) -> PendingAction | None:
        action = self.pending
        self.pending = None
        return action

    def clear(self) -> None:
        self.pending = None
