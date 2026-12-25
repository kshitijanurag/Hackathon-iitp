"""Central brain orchestrating dialect compilation, PII guardrails, and serialized execution."""

import asyncio
import logging
from dataclasses import dataclass

from src.brain.app_registry import AppRegistry
from src.brain.guardrails import GuardrailManager
from src.brain.intent_compiler import IntentCompiler, SubTaskPlan
from src.brain.pii_guard import PIIGuard
from src.mobile.agent_runner import MobileAgentRunner

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class OrchestratorReply:
    """Voice-ready response and status returned to the voice/API layer."""

    spoken_text: str
    awaiting_confirmation: bool = False
    is_payment: bool = False
    outcomes: list[str] | None = None


class VoiceOSOrchestrator:
    """Coordinates AppRegistry, IntentCompiler, GuardrailManager, PIIGuard, and MobileAgentRunner."""

    def __init__(
        self,
        runner: MobileAgentRunner | None = None,
        compiler: IntentCompiler | None = None,
        registry: AppRegistry | None = None,
    ) -> None:
        self.runner = runner or MobileAgentRunner()
        self.compiler = compiler or IntentCompiler()
        self.registry = registry or AppRegistry(device_serial=self.runner.device_serial)
        self.guardrails = GuardrailManager()
        self._device_lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Cache installed apps on the connected Android device."""
        await self.registry.refresh()
        logger.info("Cached %d app category defaults", len(self.registry.category_defaults))

    async def handle_utterance(self, utterance: str) -> OrchestratorReply:
        """Process a user voice command, compile it, and run safe subtasks."""
        if not self.registry.category_defaults:
            await self.registry.refresh()

        safe_utterance = PIIGuard.redact(utterance)
        plan = await self.compiler.compile_command(safe_utterance, self.registry.summary_for_prompt())
        return await self._execute_subtasks(
            plan.subtasks,
            utterance=safe_utterance,
            user_language=plan.user_language,
        )

    async def confirm_pending(self) -> OrchestratorReply:
        """Execute a staged high-risk or payment action after explicit user confirmation."""
        pending = self.guardrails.pop_pending()
        if pending is None:
            return OrchestratorReply(
                spoken_text="Nothing is waiting for confirmation, or the request expired."
            )

        async with self._device_lock:
            result = await self.runner.execute_goal(
                pending.subtask.goal,
                max_steps=pending.subtask.max_steps,
                deep_link=pending.subtask.deep_link,
                app_package=pending.subtask.app_package,
            )

        outcomes = [PIIGuard.redact(result.summary)]
        if pending.remaining_subtasks:
            return await self._execute_subtasks(
                pending.remaining_subtasks,
                utterance=pending.original_utterance,
                user_language=pending.user_language,
                prior_outcomes=outcomes,
            )

        spoken = await self.compiler.summarize_for_voice(
            pending.original_utterance, pending.user_language, outcomes
        )
        return OrchestratorReply(
            spoken_text=PIIGuard.redact(spoken),
            awaiting_confirmation=False,
            is_payment=pending.is_payment,
            outcomes=outcomes,
        )

    def cancel_pending(self) -> OrchestratorReply:
        """Abort the staged high-risk action."""
        self.guardrails.clear()
        return OrchestratorReply(spoken_text="Okay, cancelled.", awaiting_confirmation=False)

    async def _execute_subtasks(
        self,
        subtasks: list[SubTaskPlan],
        *,
        utterance: str,
        user_language: str,
        prior_outcomes: list[str] | None = None,
    ) -> OrchestratorReply:
        outcomes = list(prior_outcomes or [])

        for idx, task in enumerate(subtasks):
            if self.guardrails.effective_risk(task) == "high":
                prompt, is_payment = self.guardrails.stage(
                    subtask=task,
                    user_language=user_language,
                    original_utterance=utterance,
                    remaining=subtasks[idx + 1 :],
                )
                return OrchestratorReply(
                    spoken_text=PIIGuard.redact(prompt),
                    awaiting_confirmation=True,
                    is_payment=is_payment,
                    outcomes=outcomes,
                )

            async with self._device_lock:
                result = await self.runner.execute_goal(
                    task.goal,
                    max_steps=task.max_steps,
                    deep_link=task.deep_link,
                    app_package=task.app_package,
                )
            outcomes.append(PIIGuard.redact(result.summary))

        spoken = await self.compiler.summarize_for_voice(utterance, user_language, outcomes)
        return OrchestratorReply(
            spoken_text=PIIGuard.redact(spoken),
            awaiting_confirmation=False,
            outcomes=outcomes,
        )
