"""Subscription usage windows for Claude and Codex, read from local credentials and logs."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import aiohttp
from aiohttp import web

CACHE_SECONDS = 60
CLAUDE_USAGE_URL = 'https://api.anthropic.com/api/oauth/usage'
_cache: dict[str, tuple[float, dict]] = {}
_lock = asyncio.Lock()


def _iso(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat() if epoch else None


def _window(used: float | None, resets_at: str | None, minutes: int) -> dict | None:
    if used is None:
        return None
    if resets_at:
        try:
            if datetime.fromisoformat(resets_at.replace('Z', '+00:00')) <= datetime.now(timezone.utc):
                used, resets_at = 0.0, None
        except ValueError:
            pass
    return {'used_percent': round(float(used), 1), 'resets_at': resets_at, 'window_minutes': minutes}


async def _claude_token() -> str | None:
    if sys.platform == 'darwin':
        try:
            proc = await asyncio.create_subprocess_exec(
                'security', 'find-generic-password', '-s', 'Claude Code-credentials', '-w',
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(proc.communicate(), 5)
            if proc.returncode == 0 and out.strip():
                return json.loads(out)['claudeAiOauth']['accessToken']
        except (OSError, asyncio.TimeoutError, ValueError, KeyError):
            pass
    path = Path(os.environ.get('CLAUDE_CONFIG_DIR', Path.home() / '.claude')) / '.credentials.json'
    try:
        return json.loads(path.read_text())['claudeAiOauth']['accessToken']
    except (OSError, ValueError, KeyError):
        return None


async def claude_usage() -> dict:
    token = await _claude_token()
    if not token:
        return {'available': False, 'error': 'Claude Code is not signed in with a subscription'}
    headers = {'Authorization': f'Bearer {token}', 'anthropic-beta': 'oauth-2025-04-20'}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as session:
            async with session.get(CLAUDE_USAGE_URL, headers=headers) as response:
                if response.status != 200:
                    return {'available': False, 'error': f'Claude usage request failed ({response.status})'}
                data = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
        return {'available': False, 'error': f'Claude usage unavailable: {error.__class__.__name__}'}

    def pick(key, minutes):
        item = data.get(key) or {}
        return _window(item.get('utilization'), item.get('resets_at'), minutes)

    return {'available': True, 'five_hour': pick('five_hour', 300), 'weekly': pick('seven_day', 10080),
            'updated_at': _iso(time.time())}


def _codex_rate_limits() -> tuple[dict, float] | None:
    root = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'sessions'
    if not root.is_dir():
        return None
    files = sorted(root.glob('*/*/*/rollout-*.jsonl'), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in files[:20]:
        try:
            with path.open('rb') as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - 2_000_000))
                lines = handle.read().decode('utf-8', 'replace').splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if '"rate_limits"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            limits = (record.get('payload') or {}).get('rate_limits')
            if isinstance(limits, dict) and limits.get('primary'):
                return limits, path.stat().st_mtime
    return None


def _codex_window(item: dict | None, observed: float) -> dict | None:
    if not item:
        return None
    resets = item.get('resets_at')
    if resets is None and item.get('resets_in_seconds') is not None:
        resets = observed + item['resets_in_seconds']
    return _window(item.get('used_percent'), _iso(resets), item.get('window_minutes') or 0)


async def codex_usage() -> dict:
    found = await asyncio.to_thread(_codex_rate_limits)
    if not found:
        return {'available': False, 'error': 'No recent Codex session reported rate limits'}
    limits, observed = found
    windows = [limits.get('primary'), limits.get('secondary')]
    five = next((w for w in windows if w and w.get('window_minutes') == 300), limits.get('primary'))
    weekly = next((w for w in windows if w and w.get('window_minutes') == 10080), None)
    return {'available': True, 'five_hour': _codex_window(five, observed),
            'weekly': _codex_window(weekly, observed), 'updated_at': _iso(observed)}


async def _cached(name, loader):
    hit = _cache.get(name)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = await loader()
    _cache[name] = (time.monotonic(), value)
    return value


async def usage(request: web.Request) -> web.Response:
    async with _lock:
        claude, codex = await asyncio.gather(_cached('claude', claude_usage), _cached('codex', codex_usage))
    return web.json_response({'claude': claude, 'codex': codex})


def register(app: web.Application) -> None:
    app.router.add_get('/api/usage', usage)
