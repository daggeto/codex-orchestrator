"""Disposable Compose projects with reserved loopback ports."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import copy
import json
import os
from pathlib import Path
import re
import signal
import socket
import tempfile
import time

from aiohttp import ClientError, ClientSession, ClientTimeout

from orchestrator.dev_setup import COMPOSE, DEV_DIR, InstanceError, compose_config, docker_binary, resolve_in, services_from_config


def log_tail(item, limit=4000):
    try:
        with (item['directory'] / 'instance.log').open('rb') as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - limit))
            return stream.read().decode(errors='replace')
    except OSError:
        return ''


def timeout(name, default):
    try:
        return max(1, float(os.environ.get(name, default)))
    except ValueError:
        return default


def compose_snapshot(value):
    """Quote resolved values for the second Compose interpolation pass.

    JSON config output contains resolved strings, including literal dollars in
    commands and environment values. They must survive loading the snapshot.
    Compose interpolates values, not mapping keys.
    """
    if isinstance(value, str):
        return value.replace('$', '$$')
    if isinstance(value, list):
        return [compose_snapshot(entry) for entry in value]
    if isinstance(value, dict):
        return {key: compose_snapshot(entry) for key, entry in value.items()}
    return value


def failed_container(rows, published):
    """Completed jobs are valid; published services must stay alive."""
    for row in rows:
        state = str(row.get('State', '')).lower()
        if state in ('exited', 'dead') and (
            state == 'dead' or row.get('Service') in published or str(row.get('ExitCode')) != '0'
        ):
            return row
    return None


class DockerRunner:
    def __init__(self, instances, binary=docker_binary, probe=None):
        self.instances, self.binary = instances, binary
        self.probe = probe or instances.probe

    async def start(self, wid, root):
        if not resolve_in(root, COMPOSE).is_file():
            raise InstanceError('setup_missing', 'No Docker setup. Add .orch/dev/compose.yaml or ask the setup agent.')
        availability = await self.probe.check()
        if availability['state'] != 'available':
            raise InstanceError('docker_unavailable', "Docker isn't running or isn't installed. Start Docker Desktop, OrbStack or Colima, then check again.", 503, availability['reason'])
        project = 'orch-' + re.sub('[^a-z0-9]', '', wid.lower())[:12]
        result = await compose_config(root, project=project, binary=self.binary())
        if not result['ok']:
            raise InstanceError('setup_invalid', result['errors'])
        try:
            services = services_from_config(result['config'])
        except ValueError as exc:
            raise InstanceError('setup_invalid', str(exc)) from exc
        if not services:
            raise InstanceError('setup_invalid', 'No service publishes a TCP port. Add ports to compose.yaml.')
        config = copy.deepcopy(result['config'])
        # Explicit resource names and external resources defeat project isolation
        # and fresh-data semantics. Never remove another project's resources.
        for kind in ('volumes', 'networks'):
            for resource in config.get(kind, {}).values():
                if resource.get('external'):
                    raise InstanceError('setup_invalid', 'External volumes and networks cannot be used by a disposable test instance.')
                resource.pop('name', None)
        for service in config['services'].values():
            if service.get('network_mode') == 'host':
                raise InstanceError('setup_invalid', 'Host networking bypasses reserved ports. Use Compose ports instead.')
            service.pop('container_name', None)
            service['ports'] = []
        directory = Path(tempfile.mkdtemp(prefix='orch-test-'))
        (directory / 'instance.log').touch()
        item = {'runner': 'docker', 'directory': directory, 'root': root, 'project': project,
                'services': [], 'reserved': [], 'phase': 'building', 'failure': None,
                'processes': [], 'cleaned': False, 'leftovers': False}
        try:
            for service in services:
                for index, port in enumerate(service['ports']):
                    for _ in range(50):
                        with socket.socket() as sock:
                            sock.bind(('127.0.0.1', 0))
                            host = sock.getsockname()[1]
                        if self.instances.reservations.reserve(host):
                            break
                    else:
                        raise InstanceError('ports', 'Could not reserve an unused host port.')
                    item['reserved'].append(host)
                    config['services'][service['name']]['ports'].append({
                        'target': port['target'], 'published': str(host), 'host_ip': '127.0.0.1', 'protocol': 'tcp'})
                    item['services'].append({'name': service['name'], 'port': host, 'container_port': port['target'],
                        'url': f'http://127.0.0.1:{host}', 'primary': service['primary'] and index == 0})
            primary = next(row for row in item['services'] if row['primary'])
            health = next(row['health'] for row in services if row['primary'])
            item['health'] = {'service': primary['name'], 'path': health,
                             'timeout_seconds': timeout('ORCH_INSTANCE_READY_TIMEOUT', 300)}
            generated = directory / 'compose.generated.json'
            # Resolved env_file values can contain secrets. Keep the snapshot
            # private as well as its parent directory (mkdtemp creates 0700).
            with open(generated, 'x', opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
                json.dump(compose_snapshot(config), stream)
            item['command'] = [self.binary(), 'compose', '-p', project, '--project-directory', str(root / DEV_DIR), '-f', str(generated)]
            self.instances.items[wid] = item
            item['task'] = asyncio.create_task(self.run(wid, item))
        except BaseException:
            self.release(item)
            raise
        return self.status(item)

    def status(self, item):
        primary = next(row for row in item['services'] if row['primary'])
        failure = item['failure']
        return {'runner': 'docker', 'state': item['phase'],
                'url': primary['url'] if item['phase'] == 'running' else None,
                'services': item['services'], 'failure': {**failure, 'log_tail': log_tail(item)} if failure else None,
                'health': item['health'], 'project': item['project'], 'data_dir': None,
                'log_path': str(item['directory'] / 'instance.log')}

    def release(self, item):
        for port in item['reserved']:
            self.instances.reservations.release(port)
        item['reserved'].clear()

    async def command(self, item, args, seconds=120, follow=False):
        with (item['directory'] / 'instance.log').open('ab') as output:
            process = await asyncio.create_subprocess_exec(*item['command'], *args, cwd=item['root'],
                env={**os.environ, 'NO_COLOR': '1'}, stdin=asyncio.subprocess.DEVNULL,
                stdout=output, stderr=output, start_new_session=True)
        item['processes'].append(process)
        if follow:
            return process
        try:
            return await asyncio.wait_for(process.wait(), seconds)
        finally:
            if process.returncode is None:
                await self.kill(process)

    async def kill(self, process):
        if process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()

    async def cleanup(self, item):
        for process in item['processes']:
            await self.kill(process)
        try:
            code = await self.command(item, ['down', '-v', '--remove-orphans', '--timeout', '10'])
            if code:
                raise RuntimeError('docker compose down failed')
        except (OSError, RuntimeError, asyncio.TimeoutError) as exc:
            item.update(phase='failed', leftovers=True,
                        failure={'kind': 'cleanup', 'message': f"Couldn't remove the containers. {exc}. See {item['directory'] / 'instance.log'}"})
            raise InstanceError('cleanup', item['failure']['message']) from exc
        item.update(cleaned=True, leftovers=False)
        self.release(item)

    async def fail(self, wid, item, kind, message):
        with suppress(OSError, asyncio.TimeoutError):
            await self.command(item, ['logs', '--no-color', '--tail', '200'], 20)
        try:
            await self.cleanup(item)
        except InstanceError:
            return
        if self.instances.items.get(wid) is item:
            item.update(phase='failed', failure={'kind': kind, 'message': message})

    async def run(self, wid, item):
        kind = 'build'
        try:
            # A failed preflight down must abort, otherwise the start may reuse data.
            if await self.command(item, ['down', '-v', '--remove-orphans']):
                await self.fail(wid, item, 'cleanup', 'Could not remove the previous instance before starting.')
                return
            if await self.command(item, ['build'], timeout('ORCH_INSTANCE_BUILD_TIMEOUT', 1200)):
                await self.fail(wid, item, 'build', 'Image build failed. Check the log or ask the agent to fix the setup.')
                return
            kind = 'start'
            item['phase'] = 'starting'
            if await self.command(item, ['up', '--build', '-d', '--force-recreate', '--renew-anon-volumes', '--remove-orphans'], timeout('ORCH_INSTANCE_START_TIMEOUT', 300)):
                await self.fail(wid, item, 'start', 'Containers failed to start. Check the log.')
                return
            await self.command(item, ['logs', '-f', '--no-color'], follow=True)
            primary = next(row for row in item['services'] if row['primary'])
            published = {row['name'] for row in item['services']}
            deadline = time.monotonic() + item['health']['timeout_seconds']
            next_ps = 0
            async with ClientSession(timeout=ClientTimeout(total=2)) as session:
                while time.monotonic() < deadline:
                    if time.monotonic() >= next_ps:
                        from orchestrator.dev_setup import capture
                        code, out, _ = await capture(item['command'] + ['ps', '--all', '--format', 'json'], cwd=item['root'], timeout=10)
                        if code == 0 and out.strip():
                            try:
                                rows = json.loads(out)
                                rows = rows if isinstance(rows, list) else [rows]
                            except ValueError:
                                rows = [json.loads(line) for line in out.splitlines() if line.strip()]
                            exited = failed_container(rows, published)
                            if exited:
                                await self.fail(wid, item, 'start', f"The {exited.get('Service', 'app')} container exited during start.")
                                return
                        next_ps = time.monotonic() + 5
                    try:
                        async with session.get(primary['url'] + item['health']['path']) as response:
                            if response.status < 500:
                                item['phase'] = 'running'
                                return
                    except (ClientError, OSError, asyncio.TimeoutError):
                        pass
                    await asyncio.sleep(1)
            await self.fail(wid, item, 'readiness', f"{primary['name']} didn't respond on {item['health']['path']} within {item['health']['timeout_seconds'] / 60:g} minutes.")
        except asyncio.CancelledError:
            raise
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            await self.fail(wid, item, kind, str(exc) or f'{kind.capitalize()} timed out.')

    async def stop(self, item):
        task = item.get('task')
        if task and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if not item['cleaned']:
            await self.cleanup(item)
