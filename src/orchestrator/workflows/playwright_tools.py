"""A shared Playwright install that capture nodes use when a repository has none.

Capture used to stop with setup instructions when the target repository did not
declare Playwright. Now the orchestrator prepares the test browser itself, once
per data folder, in ``<data_dir>/tools/playwright``: it installs the npm package
there and downloads Chromium into Playwright's default browser cache. Nothing is
added to the target repository. QA then loads Playwright from that folder by its
absolute path.

Preparation is deterministic code, not an agent turn. It runs at most once at a
time, and a ready install is reused without touching the network.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

from orchestrator.processes import stop_process_group

TOOLS_DIR = Path("tools") / "playwright"
READY_MARKER = ".chromium-ready"
INSTALL_SECONDS = 900
_lock = asyncio.Lock()


def tool_dir(data_dir: Path) -> Path:
    return Path(data_dir) / TOOLS_DIR


def module_path(data_dir: Path) -> Path:
    """Absolute path QA passes to require() to load the shared Playwright."""
    return tool_dir(data_dir) / "node_modules" / "playwright"


def ready(data_dir: Path) -> bool:
    folder = tool_dir(data_dir)
    return (folder / READY_MARKER).is_file() and (module_path(data_dir) / "package.json").is_file()


async def _command(cwd: Path, *args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env={**os.environ, "npm_config_fund": "false", "npm_config_audit": "false"},
        start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=INSTALL_SECONDS)
    except TimeoutError as exc:
        await stop_process_group(proc)
        raise RuntimeError(f"{Path(args[0]).name} timed out after {INSTALL_SECONDS} seconds") from exc
    except asyncio.CancelledError:
        await stop_process_group(proc)
        raise
    if proc.returncode:
        tail = out.decode(errors="replace").strip()[-600:]
        raise RuntimeError(f"{Path(args[0]).name} {' '.join(args[1:3])} failed: {tail or 'no output'}")


async def prepare(data_dir: Path) -> tuple[Path | None, str]:
    """Make sure the shared Playwright and its Chromium are installed.

    Returns (module path, "") when ready, or (None, reason) when it cannot be prepared."""
    if ready(data_dir):
        return module_path(data_dir), ""
    npm = shutil.which("npm")
    if not npm:
        return None, "npm is not on the orchestrator's PATH, so it cannot install Playwright for screenshots."
    async with _lock:
        if ready(data_dir):
            return module_path(data_dir), ""
        folder = tool_dir(data_dir)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            manifest = folder / "package.json"
            if not manifest.is_file():
                manifest.write_text(json.dumps({"name": "orch-playwright-tools", "private": True}) + "\n")
            await _command(folder, npm, "install", "playwright")
            await _command(folder, str(folder / "node_modules" / ".bin" / "playwright"), "install", "chromium")
            (folder / READY_MARKER).write_text("ok\n")
        except (OSError, RuntimeError) as exc:
            return None, f"The orchestrator could not install Playwright in {folder}: {exc}"
    return module_path(data_dir), ""
