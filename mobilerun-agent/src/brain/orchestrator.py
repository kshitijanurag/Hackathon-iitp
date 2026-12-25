"""Central brain orchestrating skill routing, context chaining, PII guardrails, and execution."""

import asyncio
import logging
from dataclasses import dataclass

from src.brain.app_registry import AppRegistry
from src.brain.context_store import ContextStore
from src.brain.guardrails import GuardrailManager
from src.brain.intent_compiler import IntentCompiler, SubTaskPlan
from src.brain.pii_guard import PIIGuard
from src.mobile.agent_runner import MobileAgentRunner, TaskExecutionResult
from src.mobile.remote_operator import RemoteDeviceOperator

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class OrchestratorReply:
    """Voice-ready response and status returned to the voice/API layer."""

    spoken_text: str
    awaiting_confirmation: bool = False
    is_payment: bool = False
    skill_used: str = ""
    outcomes: list[str] | None = None


class VoiceOSOrchestrator:
    """Coordinates AppRegistry, IntentCompiler, GuardrailManager, PIIGuard, and MobileAgentRunner."""

    def __init__(
        self,
        runner: MobileAgentRunner | None = None,
        compiler: IntentCompiler | None = None,
        registry: AppRegistry | None = None,
        remote_operator: RemoteDeviceOperator | None = None,
        context_store: ContextStore | None = None,
    ) -> None:
        self.runner = runner or MobileAgentRunner()
        self.compiler = compiler or IntentCompiler()
        self.registry = registry or AppRegistry(device_serial=self.runner.device_serial)
        self.remote_operator = remote_operator or RemoteDeviceOperator(cache=self.runner.cache)
        self.context_store = context_store
        self.guardrails = GuardrailManager()
        self._device_lock = asyncio.Lock()

    @property
    def execution_mode(self) -> str:
        return "remote_ws" if self.remote_operator.is_connected else "adb_fallback"

    async def _run_goal(
        self,
        goal: str,
        *,
        max_steps: int,
        deep_link: str | None = None,
        app_package: str | None = None,
    ) -> TaskExecutionResult:
        """Prefer Zero-ADB /ws/device operator when connected; else fall back to ADB runner."""
        async with self._device_lock:
            if self.remote_operator.is_connected:
                return await self.remote_operator.execute_goal(
                    goal,
                    max_steps=max_steps,
                    deep_link=deep_link,
                    app_package=app_package,
                )
            return await self.runner.execute_goal(
                goal,
                max_steps=max_steps,
                deep_link=deep_link,
                app_package=app_package,
            )

    async def initialize(self) -> None:
        """Cache installed apps on the connected Android device."""
        await self.registry.refresh()
        logger.info("Cached %d app category defaults", len(self.registry.category_defaults))

    async def handle_utterance(self, utterance: str) -> OrchestratorReply:
        """Process a user voice command, route to the right skill, and run safe subtasks."""
        if not self.registry.category_apps:
            await self.registry.refresh()

        safe_utterance = PIIGuard.redact(utterance)
        apps_context = self.registry.summary_for_prompt()
        if self.context_store is not None:
            prefs = self.context_store.get_preferences()
            if prefs:
                pref_lines = "\n".join(f"- {k}: {v}" for k, v in prefs.items())
                apps_context = f"{apps_context}\n\nUser preferences / aliases:\n{pref_lines}"
        plan = await self.compiler.compile_command(safe_utterance, apps_context)
        logger.info("Compiled skill=%s lang=%s subtasks=%d", plan.skill_used, plan.user_language, len(plan.subtasks))
        reply = await self._execute_subtasks(
            plan.subtasks,
            utterance=safe_utterance,
            user_language=plan.user_language,
            skill_used=plan.skill_used,
        )
        if self.context_store is not None:
            self.context_store.record_audit(
                category="command",
                summary=safe_utterance,
                risk_level="high" if reply.awaiting_confirmation else "low",
                outcome=reply.spoken_text,
            )
        return reply

    async def confirm_pending(self) -> OrchestratorReply:
        """Execute a staged high-risk or payment action after explicit user confirmation."""
        pending = self.guardrails.pop_pending()
        if pending is None:
            return OrchestratorReply(
                spoken_text="Nothing is waiting for confirmation, or the request expired."
            )

        result = await self._run_goal(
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
        skill_used: str = "",
        prior_outcomes: list[str] | None = None,
    ) -> OrchestratorReply:
        outcomes = list(prior_outcomes or [])

        for idx, task in enumerate(subtasks):
            goal = task.goal
            if "{PREVIOUS_RESULT}" in goal and outcomes:
                goal = goal.replace("{PREVIOUS_RESULT}", outcomes[-1])

            if self.guardrails.effective_risk(task) == "high":
                prompt, is_payment = self.guardrails.stage(
                    subtask=task.model_copy(update={"goal": goal}),
                    user_language=user_language,
                    original_utterance=utterance,
                    remaining=subtasks[idx + 1 :],
                )
                return OrchestratorReply(
                    spoken_text=PIIGuard.redact(prompt),
                    awaiting_confirmation=True,
                    is_payment=is_payment,
                    skill_used=skill_used,
                    outcomes=outcomes,
                )

            result = await self._run_goal(
                goal,
                max_steps=task.max_steps,
                deep_link=task.deep_link,
                app_package=task.app_package,
            )
            outcomes.append(PIIGuard.redact(result.summary))

        spoken = await self.compiler.summarize_for_voice(
            utterance, user_language, outcomes, skill_used=skill_used
        )
        return OrchestratorReply(
            spoken_text=PIIGuard.redact(spoken),
            awaiting_confirmation=False,
            skill_used=skill_used,
            outcomes=outcomes,
        )
