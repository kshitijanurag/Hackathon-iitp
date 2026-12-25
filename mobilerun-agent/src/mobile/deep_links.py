"""Fast Android Intent / deep-link launchers and ADB helpers."""

import asyncio
import logging
import os
import shlex
import shutil

logger = logging.getLogger(__name__)


def _adb_bin() -> str:
    return shutil.which("adb") or "adb"


async def run_adb(args: list[str], serial: str | None = None, timeout: float = 10.0) -> tuple[int, str]:
    """Execute an adb command safely without shell-quoting issues."""
    cmd = [_adb_bin()]
    target = serial or os.getenv("ADB_DEVICE", "").strip()
    if target:
        cmd.extend(["-s", target])
    cmd.extend(args)

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        return 124, "ADB command timed out"
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace").strip()


async def launch_deep_link(uri: str, package: str | None = None, serial: str | None = None) -> bool:
    """Open an Android deep link directly to skip home-screen navigation."""
    args = ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", shlex.quote(uri)]
    if package:
        args.extend(["-p", package])
    code, out = await run_adb(args, serial=serial)
    if code != 0:
        logger.warning("Deep link failed (%s): %s", uri, out)
        return False
    logger.info("Launched deep link %s", uri)
    return True


async def launch_app(package: str, serial: str | None = None) -> bool:
    """Launch an installed Android app directly by package name."""
    code, out = await run_adb(
        ["shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
        serial=serial,
    )
    if code != 0:
        logger.warning("App launch failed (%s): %s", package, out)
        return False
    return True


async def list_installed_packages(serial: str | None = None, third_party_only: bool = True) -> list[str]:
    """Return installed Android package names on the connected device."""
    args = ["shell", "pm", "list", "packages"]
    if third_party_only:
        args.append("-3")
    code, out = await run_adb(args, serial=serial)
    if code != 0:
        return []
    return [line.removeprefix("package:").strip() for line in out.splitlines() if line.startswith("package:")]
