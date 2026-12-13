"""Checkout-local Docker setup files and non-blocking Docker discovery."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time

DEV_DIR = '.orch/dev'
COMPOSE = 'compose.yaml'
MAX_FILE_BYTES = 256_000
MAX_FILES = 40
MAX_TOTAL_BYTES = 1_000_000


class InstanceError(ValueError):
    def __init__(self, kind, message, status=400, details=None):
        super().__init__(message)
        self.kind, self.status, self.details = kind, status, details


def safe_relpath(raw):
    if not isinstance(raw, str) or not raw or '\x00' in raw or '\\' in raw:
        raise ValueError('Invalid setup file path.')
    parts = raw.split('/')
    if len(parts) > 3 or any(p in ('', '.', '..') or not re.fullmatch(r'[A-Za-z0-9_.-]+', p) for p in parts):
        raise ValueError('Use a relative file path inside .orch/dev, at most three levels deep.')
    return raw


def resolve_in(checkout, raw):
    folder = Path(checkout) / DEV_DIR
    # The folder itself must not redirect writes to another checkout.
    if not folder.resolve().is_relative_to(Path(checkout).resolve()):
        raise ValueError('The setup folder points outside this checkout.')
    target = folder / safe_relpath(raw)
    if not target.resolve().is_relative_to(folder.resolve()):
        raise ValueError('The file points outside .orch/dev.')
    return target


async def active_worktree(orch, wid):
    workspace = await orch.store.workspace_record(wid)
    if not workspace:
        raise LookupError('Workspace not found')
    if workspace['kind'] != 'worktree' or workspace['status'] != 'active':
        raise ValueError('Choose an active worktree to start a test instance.')
    return Path(workspace['path']).resolve()


def list_files(checkout):
    folder = Path(checkout) / DEV_DIR
    resolve_in(checkout, COMPOSE)
    rows = []
    if folder.exists():
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                rel = path.relative_to(folder).as_posix()
                resolve_in(checkout, rel)
                rows.append({'path': rel, 'size': path.stat().st_size})
                if len(rows) > MAX_FILES:
                    raise ValueError('Too many setup files (maximum 40).')
    if sum(row['size'] for row in rows) > MAX_TOTAL_BYTES:
        raise ValueError('Setup files exceed the total size limit.')
    return rows


def read_file(checkout, raw):
    path = resolve_in(checkout, raw)
    with path.open('rb') as stream:
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError('File exceeds 256000 bytes.')
    return content.decode('utf-8')


def validate_files(checkout, files):
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        raise ValueError('Provide between 1 and 40 files.')
    seen, total = set(), 0
    existing = {row['path']: row['size'] for row in list_files(checkout)}
    for row in files:
        if not isinstance(row, dict):
            raise ValueError('Expected a file object.')
        path = safe_relpath(row.get('path'))
        resolve_in(checkout, path)
        if path in seen:
            raise ValueError(f'Duplicate file: {path}')
        seen.add(path)
        content = row.get('content')
        if not isinstance(content, str):
            raise ValueError('File content must be a string.')
        size = len(content.encode())
        if size > MAX_FILE_BYTES:
            raise ValueError('File exceeds 256000 bytes.')
        total += size
        existing[path] = size
    if total > MAX_TOTAL_BYTES or sum(existing.values()) > MAX_TOTAL_BYTES or len(existing) > MAX_FILES:
        raise ValueError('Setup exceeds the file count or total size limit.')
    return files


def write_file(checkout, raw, content):
    if not isinstance(content, str) or len(content.encode()) > MAX_FILE_BYTES:
        raise ValueError('File content must be a string of at most 256000 bytes.')
    path = resolve_in(checkout, raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = 0o644
    fd, temporary = tempfile.mkstemp(prefix='.save-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def files_fingerprint(checkout):
    return tuple((row['path'], row['size'], resolve_in(checkout, row['path']).stat().st_mtime_ns)
                 for row in list_files(checkout))


def docker_binary():
    candidates = [os.environ.get('ORCH_DOCKER_BINARY'), shutil.which('docker'), '/usr/local/bin/docker',
                  '/opt/homebrew/bin/docker', str(Path.home() / '.orbstack/bin/docker'),
                  '/Applications/Docker.app/Contents/Resources/bin/docker']
    return next((p for p in candidates if p and os.path.isfile(p) and os.access(p, os.X_OK)), None)


async def capture(command, *, cwd=None, text=None, timeout=20):
    process = await asyncio.create_subprocess_exec(*command, cwd=cwd, env={**os.environ, 'NO_COLOR': '1'},
        stdin=asyncio.subprocess.PIPE if text is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)
    try:
        out, err = await asyncio.wait_for(process.communicate(text.encode() if text is not None else None), timeout)
        return process.returncode, out.decode(errors='replace'), err.decode(errors='replace')
    finally:
        if process.returncode is None:
            import signal
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()


class DockerProbe:
    def __init__(self, binary=docker_binary):
        self.binary, self.task, self.updated = binary, None, 0
        self.value = {'state': 'checking', 'reason': None}

    def refresh(self, force=False):
        if (not self.task or self.task.done()) and (force or time.monotonic() - self.updated > 15):
            if force:
                self.value = {'state': 'checking', 'reason': None}
            self.task = asyncio.create_task(self.check())
        return dict(self.value)

    async def check(self):
        binary = self.binary()
        reason = None
        try:
            if not binary:
                reason = 'Docker CLI is not installed.'
            else:
                code, _, error = await capture([binary, 'compose', 'version'], timeout=4)
                if code:
                    reason = 'Docker Compose plugin is missing. ' + error[-1000:]
                else:
                    code, _, error = await capture([binary, 'info', '--format', '{{.ServerVersion}}'], timeout=4)
                    if code:
                        reason = 'Docker daemon is not running. ' + error[-1000:]
        except (OSError, asyncio.TimeoutError) as exc:
            reason = 'Docker did not respond. ' + str(exc)
        self.value = {'state': 'unavailable' if reason else 'available', 'reason': reason}
        self.updated = time.monotonic()
        return dict(self.value)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


async def compose_config(checkout, text=None, project=None, binary=None):
    binary = binary or docker_binary()
    if not binary:
        return {'ok': False, 'errors': 'Docker CLI is not installed.', 'unavailable': True, 'config': None}
    command = [binary, 'compose'] + (['-p', project] if project else [])
    command += ['--project-directory', str(Path(checkout) / DEV_DIR), '-f',
                '-' if text is not None else str(resolve_in(checkout, COMPOSE)), 'config', '--format', 'json']
    try:
        code, out, err = await capture(command, cwd=checkout, text=text)
        return {'ok': code == 0, 'errors': err[-4000:] if code else '', 'unavailable': False,
                'config': json.loads(out) if code == 0 else None}
    except (OSError, asyncio.TimeoutError, ValueError) as exc:
        return {'ok': False, 'errors': str(exc) or 'Docker Compose validation timed out.',
                'unavailable': isinstance(exc, (OSError, asyncio.TimeoutError)), 'config': None}


def services_from_config(config):
    for kind in ('volumes', 'networks'):
        if any((resource or {}).get('external') for resource in config.get(kind, {}).values()):
            raise ValueError('External volumes and networks cannot be used by a disposable test instance.')
    services = []
    for name, service in config.get('services', {}).items():
        if service.get('network_mode') == 'host':
            raise ValueError('Host networking bypasses reserved ports. Use Compose ports instead.')
        ports = []
        for port in service.get('ports', []):
            if port.get('protocol', 'tcp') != 'tcp':
                logging.getLogger(__name__).warning('Ignoring UDP port on %s', name)
                continue
            if port.get('target') is not None:
                target = str(port['target'])
                if not target.isdigit() or not 1 <= int(target) <= 65535:
                    raise ValueError('Publish individual container ports, not port ranges.')
                ports.append({'target': int(target), 'protocol': 'tcp'})
        if ports:
            labels = service.get('labels', {})
            health = str(labels.get('orch.health', '/'))
            if not health.startswith('/') or health.startswith('//'):
                raise ValueError('orch.health must be a local path starting with /.')
            services.append({'name': name, 'ports': ports, 'primary': str(labels.get('orch.open')).lower() == 'true', 'health': health})
    primary = next((s for s in services if s['primary']), services[0] if services else None)
    for service in services:
        service['primary'] = service is primary
    return services


class SetupStatus:
    def __init__(self, probe, *, retry_after=15, clock=time.monotonic):
        self.probe, self.cache, self.tasks = probe, {}, {}
        self.retry_after, self.clock = retry_after, clock

    def get(self, checkout, refresh=False):
        key = str(checkout)
        path = str(Path(checkout) / DEV_DIR / COMPOSE)
        try:
            fingerprint = files_fingerprint(checkout)
            if not resolve_in(checkout, COMPOSE).is_file():
                return {'state': 'missing', 'path': path, 'reason': None}
        except (ValueError, OSError) as exc:
            return {'state': 'invalid', 'path': path, 'reason': str(exc)}
        previous = self.cache.get(key)
        unchanged = previous is not None and previous[0] == fingerprint
        retry = unchanged and previous[1]['state'] == 'unchecked' and self.clock() - previous[2] >= self.retry_after
        if refresh or not unchanged or retry:
            if key not in self.tasks or self.tasks[key].done():
                self.tasks[key] = asyncio.create_task(self.validate(checkout, fingerprint))
            # An unavailable validator is a stable outcome, not endless loading.
            # Keep it visible during timed retries; explicit refresh shows checking.
            if unchanged and previous[1]['state'] == 'unchecked' and not refresh:
                return previous[1]
            return {'state': 'checking', 'path': path, 'reason': None}
        return previous[1]

    async def validate(self, checkout, fingerprint):
        result = await compose_config(checkout)
        try:
            if result['ok'] and not services_from_config(result['config']):
                result.update(ok=False, errors='No service publishes a TCP port.')
        except ValueError as exc:
            result.update(ok=False, errors=str(exc))
        value = {'state': 'unchecked' if result['unavailable'] else 'ready' if result['ok'] else 'invalid',
                 'reason': result['errors'], 'path': str(Path(checkout) / DEV_DIR / COMPOSE)}
        self.cache[str(checkout)] = (fingerprint, value, self.clock())

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
