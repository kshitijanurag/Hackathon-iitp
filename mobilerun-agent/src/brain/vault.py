"""Local credential vault bridge using Mobilerun's encrypted credential store."""

import asyncio
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


class CredentialVault:
    """Interfaces with `mobilerun credentials` without exposing raw secrets to the LLM."""

    @staticmethod
    def _mobilerun_exe() -> str:
        exe = Path(sys.executable).with_name("mobilerun.exe")
        if not exe.exists():
            exe = Path(sys.executable).with_name("mobilerun")
        return str(exe)

    async def list_saved_keys(self) -> list[str]:
        """Return only the names/keys of saved credentials (never the secret values)."""
        proc = await asyncio.create_subprocess_exec(
            self._mobilerun_exe(),
            "credentials",
            "list",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode != 0:
            return []
        keys: list[str] = []
        for line in stdout.decode("utf-8", errors="replace").splitlines():
            clean = line.strip()
            if clean and not clean.startswith(("Name", "---", "No ")):
                keys.append(clean.split()[0])
        return keys
