"""Wrapper around mobilerun-agents execution with optional deep-link acceleration."""

import asyncio
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from src.mobile.deep_links import launch_app, launch_deep_link

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.yaml"


@dataclass(slots=True)
class TaskExecutionResult:
    """Structured outcome from a single mobile sub-task."""

    success: bool
    summary: str
    raw_output: str


class MobileAgentRunner:
    """Executes compiled UI goals on the Android device via Mobilerun."""

    def __init__(
        self,
        device_serial: str | None = None,
        config_path: Path = DEFAULT_CONFIG,
    ) -> None:
        self.device_serial = device_serial or os.getenv("ADB_DEVICE", "").strip()
        self.config_path = config_path

    async def execute_goal(
        self,
        goal: str,
        *,
        max_steps: int = 12,
        deep_link: str | None = None,
        app_package: str | None = None,
        vision: str = "on",
        mask: bool = True,
        no_record: bool = True,
        timeout: float = 120.0,
    ) -> TaskExecutionResult:
        """Optionally jump via deep link/app launch, then run mobilerun-agents."""
        if deep_link:
            await launch_deep_link(deep_link, package=app_package, serial=self.device_serial)
            await asyncio.sleep(1.2)
        elif app_package:
            await launch_app(app_package, serial=self.device_serial)
            await asyncio.sleep(1.2)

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
            return TaskExecutionResult(
                success=False,
                summary="Task timed out before finishing on the phone.",
                raw_output="TimeoutError",
            )

        raw = stdout.decode("utf-8", errors="replace").strip()
        summary, ok = self._extract_clean_outcome(raw, proc.returncode == 0)
        return TaskExecutionResult(success=ok, summary=summary, raw_output=raw)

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
