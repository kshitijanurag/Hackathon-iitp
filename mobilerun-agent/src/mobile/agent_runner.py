"""Wrapper around mobilerun-agents execution with deep-link acceleration & step continuation."""

import asyncio
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from src.mobile.deep_links import launch_app, launch_deep_link
from src.mobile.task_cache import TaskCheckpointCache

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.yaml"

_STEP_LINE_RE = re.compile(r"^\d+\s+·\s+(.+?)\s+[✓✗]$")


@dataclass(slots=True)
class TaskExecutionResult:
    """Structured outcome from a single mobile sub-task."""

    success: bool
    summary: str
    raw_output: str


class MobileAgentRunner:
    """Executes compiled UI goals with dynamic step continuation via TaskCheckpointCache."""

    def __init__(
        self,
        device_serial: str | None = None,
        config_path: Path = DEFAULT_CONFIG,
        cache: TaskCheckpointCache | None = None,
    ) -> None:
        self.device_serial = device_serial or os.getenv("ADB_DEVICE", "").strip()
        self.config_path = config_path
        self.cache = cache or TaskCheckpointCache()

    async def execute_goal(
        self,
        goal: str,
        *,
        max_steps: int = 12,
        max_continuations: int = 2,
        deep_link: str | None = None,
        app_package: str | None = None,
        vision: str = "on",
        mask: bool = True,
        no_record: bool = True,
        timeout: float = 180.0,
    ) -> TaskExecutionResult:
        """Run fast UI-tree first; auto-escalate to vision=on + cache continuation if needed."""
        checkpoint = self.cache.get(goal)
        completed_steps = list(checkpoint.completed_steps) if checkpoint else []
        attempts = checkpoint.attempts if checkpoint else 0

        # Only launch app/deep link on a fresh start (not when resuming mid-screen)
        if checkpoint is None:
            if deep_link:
                await launch_deep_link(deep_link, package=app_package, serial=self.device_serial)
                await asyncio.sleep(0.8)
            elif app_package:
                await launch_app(app_package, serial=self.device_serial)
                await asyncio.sleep(0.8)

        all_raw: list[str] = []
        for run_idx in range(max_continuations + 1):
            effective_goal = (
                self._build_continuation_goal(goal, completed_steps)
                if completed_steps
                else goal
            )
            # Hybrid Vision: start fast (vision=off), escalate to vision=on on retry/continuation
            effective_vision = vision if run_idx == 0 else "on"
            raw, zero_exit = await self._run_once(
                effective_goal,
                max_steps=max_steps,
                vision=effective_vision,
                mask=mask,
                no_record=no_record,
                timeout=timeout,
            )
            all_raw.append(raw)
            completed_steps.extend(self._extract_completed_steps(raw))
            attempts += 1

            summary, ok = self._extract_clean_outcome(raw, zero_exit)
            if ok:
                self.cache.clear(goal)
                return TaskExecutionResult(success=True, summary=summary, raw_output="\n".join(all_raw))

            self.cache.save(goal, completed_steps=completed_steps, attempts=attempts)
            if run_idx < max_continuations and self._should_continue(raw, summary):
                logger.info(
                    "Task incomplete after %d steps (%d cached steps); continuing on current screen...",
                    max_steps,
                    len(completed_steps),
                )
                continue

            return TaskExecutionResult(success=False, summary=summary, raw_output="\n".join(all_raw))

        return TaskExecutionResult(
            success=False,
            summary="Task paused with progress cached.",
            raw_output="\n".join(all_raw),
        )

    async def _run_once(
        self,
        goal: str,
        *,
        max_steps: int,
        vision: str,
        mask: bool,
        no_record: bool,
        timeout: float,
    ) -> tuple[str, bool]:
        mobilerun_exe = Path(sys.executable).with_name("mobilerun.exe")
        if not mobilerun_exe.exists():
            mobilerun_exe = Path(sys.executable).with_name("mobilerun")

        cmd = [
            str(mobilerun_exe),
            "agent",
            "run",
            goal,
            "--agent-config",
            str(self.config_path),
            "-y",
            "--steps",
            str(max_steps),
            "--vision",
            vision,
        ]
        if mask:
            cmd.append("--mask")
        if no_record:
            cmd.append("--no-record")
        if self.device_serial:
            cmd.extend(["-d", self.device_serial])

        env = os.environ.copy()
        if env.get("GEMINI_API_KEY"):
            env["GOOGLE_API_KEY"] = env["GEMINI_API_KEY"]

        logger.info("Executing mobile goal (%d max steps): %s", max_steps, goal)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            return "✗ Task timed out.", False

        return stdout.decode("utf-8", errors="replace").strip(), (proc.returncode == 0)

    @staticmethod
    def _build_continuation_goal(goal: str, completed_steps: list[str]) -> str:
        recent = ", ".join(completed_steps[-8:])
        return (
            f"Continue this task from the current screen (do NOT restart from home): {goal}. "
            f"Steps already done: [{recent}]. Finish only the remaining steps."
        )

    @staticmethod
    def _extract_completed_steps(raw: str) -> list[str]:
        steps: list[str] = []
        for line in raw.splitlines():
            match = _STEP_LINE_RE.match(line.strip())
            if match:
                steps.append(match.group(1).strip())
        return steps

    @staticmethod
    def _should_continue(raw: str, summary: str) -> bool:
        combined = f"{raw}\n{summary}".lower()
        if "(0 steps)" in combined or "valueerror" in combined or "blocked:" in combined:
            return False
        return any(token in combined for token in ("max steps", "maximum steps", "step limit", "limit reached", "incomplete"))

    @staticmethod
    def _extract_clean_outcome(raw: str, zero_exit: bool) -> tuple[str, bool]:
        """Strip step logs and return only the human-readable outcome line."""
        for line in reversed(raw.splitlines()):
            clean = line.strip()
            if clean.startswith("✓"):
                text = clean.lstrip("✓").strip()
                text = re.sub(r"\(\d+\s+steps?\)$", "", text).strip()
                return text or "Done.", True
            if clean.startswith("✗"):
                text = clean.lstrip("✗").strip()
                return text or "Could not complete the task.", False
        return ("Completed." if zero_exit else "Task failed."), zero_exit
