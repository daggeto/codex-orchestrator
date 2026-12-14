"""Checks that must pass before the backend starts or restarts.

Runs the Python lint (scripts/lint_python.py) and the workflow smoke run
(tests/test_graph_smoke.py) with this checkout's .venv interpreter. A failure
raises with the failing output, so callers leave the running backend alone.
ORCH_SKIP_CHECKS=1 skips the gate for an emergency start.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CHECKS = (
    ("Python lint", ["scripts/lint_python.py"]),
    ("Workflow smoke run", ["-m", "unittest", "discover", "-s", "tests", "-p", "test_graph_smoke.py"]),
)
TIMEOUT_SECONDS = 180
OUTPUT_LINES = 40


def skipped() -> bool:
    return os.environ.get("ORCH_SKIP_CHECKS", "").lower() in {"1", "true", "yes"}


def run_checks(python: str, env: dict[str, str] | None = None, echo: bool = False) -> None:
    """Run every check; raise RuntimeError naming the first failure and its output tail."""
    if skipped():
        if echo:
            print("Skipping startup checks (ORCH_SKIP_CHECKS is set).", flush=True)
        return
    for label, args in CHECKS:
        if echo:
            print(f"Startup check: {label}…", flush=True)
        try:
            result = subprocess.run([python, *args], cwd=ROOT, env=env, capture_output=True,
                                    text=True, timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{label} did not finish within {TIMEOUT_SECONDS} seconds.") from None
        if result.returncode:
            lines = (result.stdout + result.stderr).strip().splitlines()
            tail = "\n".join(lines[-OUTPUT_LINES:])
            raise RuntimeError(f"{label} failed. Fix it, or set ORCH_SKIP_CHECKS=1 to start anyway.\n{tail}")
