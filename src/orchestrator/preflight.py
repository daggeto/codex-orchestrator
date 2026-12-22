"""Checks that stop work before agents run when the environment cannot support it.

A task once ran for 17 hours, mostly on problems a minute of checking would have shown:
the backend still ran code from before a fix it needed, the Claude login had expired, and
screenshot capture had never worked in the agent sandbox. These checks run when a mission
step starts (code version and logins) and as the first step of a graph with a capture node
(capture_check in workflows/capture.py).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

# The repository this backend was started from: src/orchestrator/preflight.py -> repo root.
SOURCE_ROOT = Path(__file__).resolve().parents[2]
RESTART_HINT = 'Restart it from the dashboard toolbar (or run make start)'
_started: dict[str, str] | None = None
_status_cache: tuple[float, dict[str, Any]] | None = None
_login_cache: dict[str, tuple[float, str]] = {}
LOGIN_CACHE_SECONDS = 300


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(['git', '-C', str(SOURCE_ROOT), *args], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode(errors='replace') if done.returncode == 0 else None


def code_fingerprint() -> dict[str, str] | None:
    """The backend source as it is on disk: HEAD plus a hash of uncommitted edits under src/.

    None when the backend does not run from a git checkout (an installed package)."""
    head = _git('rev-parse', 'HEAD')
    if head is None:
        return None
    edits = (_git('diff', 'HEAD', '--', 'src') or '') + (_git('ls-files', '--others', '--exclude-standard', '--', 'src') or '')
    return {'head': head.strip(), 'edits': hashlib.sha256(edits.encode()).hexdigest()[:16] if edits.strip() else ''}


def record_start() -> None:
    """Remember the code this process loaded. Called once when the service starts."""
    global _started, _status_cache
    _started, _status_cache = code_fingerprint(), None


def code_status() -> dict[str, Any]:
    """Whether the running backend still matches its source. Cached for 10 seconds."""
    global _status_cache
    if _status_cache and time.monotonic() - _status_cache[0] < 10:
        return _status_cache[1]
    current = code_fingerprint() if _started else None
    stale = bool(_started and current and current != _started)
    status: dict[str, Any] = {'stale': stale, 'running': (_started or {}).get('head', '')[:12],
                              'current': (current or {}).get('head', '')[:12]}
    if stale:
        status['message'] = ('The backend is running older code than its repository ('
                             + ('new commits' if current['head'] != _started['head'] else 'uncommitted edits')
                             + f'). {RESTART_HINT} so new tasks use the current code.')
    _status_cache = (time.monotonic(), status)
    return status


def require_current_code() -> None:
    status = code_status()
    if status['stale']:
        raise RuntimeError(status['message'])


async def _login_problem(backend: str) -> str:
    """'' when the backend's CLI reports a login, otherwise what is wrong. Unknown backends pass."""
    if backend == 'claude':
        command, label = ['claude', 'auth', 'status'], 'Claude'
    elif backend == 'codex':
        command, label = ['codex', 'login', 'status'], 'Codex'
    else:
        return ''
    if not shutil.which(command[0]):
        return f'The {command[0]} CLI is not on the orchestrator\'s PATH, so {label} agents cannot start.'
    try:
        proc = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), 20)
    except (OSError, TimeoutError):
        return ''  # A slow or odd CLI is not evidence of a missing login; the agent turn will tell.
    text = out.decode(errors='replace')
    logged_in = proc.returncode == 0
    if backend == 'claude':
        try:
            logged_in = logged_in and bool(json.loads(text).get('loggedIn'))
        except ValueError:
            pass
    else:
        logged_in = logged_in and 'not logged in' not in text.lower()
    if logged_in:
        return ''
    fix = 'claude auth login' if backend == 'claude' else 'codex login'
    return f'{label} is not logged in. Run `{fix}` in a terminal, then start this step again.'


async def login_problems(backends: set[str]) -> list[str]:
    """Login problems for the given agent backends. A good answer is reused for 5 minutes."""
    found = []
    for backend in sorted(backends):
        cached = _login_cache.get(backend)
        if cached and time.monotonic() - cached[0] < LOGIN_CACHE_SECONDS and not cached[1]:
            continue
        problem = await _login_problem(backend)
        _login_cache[backend] = (time.monotonic(), problem)
        if problem:
            found.append(problem)
    return found


def workflow_backends(orch, workflow, settings: dict[str, Any]) -> set[str]:
    """Agent backends a workflow's steps will use, with the task's role overrides applied."""
    overrides = settings.get('roles') or {}
    names: set[str] = set()
    for step in getattr(workflow, 'steps', []) or []:
        for item in [step, *(getattr(step, 'sub_steps', None) or [])]:
            if getattr(item, 'role', None):
                names.add(item.role)
    backends = set()
    for name in names:
        override = overrides.get(name) if isinstance(overrides.get(name), dict) else {}
        role = orch.roles.get(name)
        backend = override.get('backend') or getattr(role, 'backend', None)
        if backend:
            backends.add(backend)
    return backends


async def before_start(orch, workflow, settings: dict[str, Any]) -> None:
    """Raise with every reason a workflow should not start now."""
    problems = []
    status = code_status()
    if status['stale']:
        problems.append(status['message'])
    if workflow is not None:
        problems += await login_problems(workflow_backends(orch, workflow, settings))
    if problems:
        raise RuntimeError(' '.join(problems))
