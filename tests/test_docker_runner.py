"""Compose lifecycle contracts with a fake CLI and no Docker daemon."""
import asyncio
import json
import stat
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web

from orchestrator.api.instances import Instances, register
from orchestrator.dev_setup import InstanceError
from orchestrator.docker_runner import DockerRunner, failed_container
from orchestrator.ports import PortReservations


class AvailableProbe:
    async def check(self):
        return {'state': 'available', 'reason': None}


class ReadyResponse:
    status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class ReadySession(ReadyResponse):
    urls = []

    def __init__(self, **kwargs):
        pass

    def get(self, url):
        self.urls.append(url)
        return ReadyResponse()


class DockerRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.calls = self.root / 'calls.jsonl'
        self.scenario = self.root / 'scenario'
        self.containers = self.root / 'containers.json'
        ReadySession.urls.clear()
        self.config = {'services': {
            'api': {'image': 'api', 'container_name': 'fixed-api', 'ports': [{'target': 8000, 'published': '8000'}]},
            'web': {'image': 'web', 'ports': [{'target': 3000}], 'labels': {'orch.open': 'true', 'orch.health': '/health'}}},
            'volumes': {'data': {'name': 'fixed-volume'}}}
        self.config['services']['migrate'] = {'image': 'api', 'command': ['migrate']}
        self.config['services']['web']['depends_on'] = {'migrate': {'condition': 'service_completed_successfully'}}
        self.config['services']['web']['command'] = ['sh', '-c', 'echo "$HOME"']
        # Mimic resolved env_file values, including literal dollars.
        self.config['services']['web']['environment'] = {'TOKEN': 'prefix$HOME$$suffix'}
        self.binary = self.root / 'docker'
        self.binary.write_text(f'''#!{sys.executable}
import json, sys, time
from pathlib import Path
args = sys.argv[1:]
with open({str(self.calls)!r}, 'a') as stream:
    stream.write(json.dumps(args) + '\\n')
scenario = Path({str(self.scenario)!r}).read_text() if Path({str(self.scenario)!r}).exists() else ''
if 'config' in args:
    print({json.dumps(self.config)!r})
elif 'build' in args and scenario == 'build-fail':
    print('unique build failure', flush=True)
    sys.exit(1)
elif 'down' in args and scenario == 'cleanup-fail':
    sys.exit(1)
elif 'up' in args and scenario == 'start-fail':
    sys.exit(1)
elif 'ps' in args:
    containers = Path({str(self.containers)!r})
    print(containers.read_text() if containers.exists() else ('[{{"Service": "web", "State": "exited"}}]' if scenario == 'exited' else '[]'))
elif 'logs' in args:
    print('container log tail', flush=True)
    # Compose's earlier -f selects the config file, not log-follow mode.
    if '-f' in args[args.index('logs') + 1:]:
        time.sleep(60)
''')
        self.binary.chmod(0o700)
        self.workspaces = {}
        for wid in ('abcdef1234561111', 'fedcba6543212222'):
            checkout = self.root / wid
            folder = checkout / '.orch/dev'
            folder.mkdir(parents=True)
            (folder / 'compose.yaml').write_text('services: {}')
            self.workspaces[wid] = {'kind': 'worktree', 'status': 'active', 'path': str(checkout)}
        self.orch = SimpleNamespace(store=SimpleNamespace(workspace_record=AsyncMock(side_effect=lambda wid: self.workspaces.get(wid))))
        self.service = Instances(self.orch, reservations=PortReservations(self.root / 'ports'))
        self.service.docker = DockerRunner(self.service, binary=lambda: str(self.binary), probe=AvailableProbe())
        self.ready = patch('orchestrator.docker_runner.ClientSession', ReadySession)
        self.ready.start()
        self.addCleanup(self.ready.stop)
        self.addAsyncCleanup(self.cleanup)
        self.wid = next(iter(self.workspaces))

    async def cleanup(self):
        self.scenario.unlink(missing_ok=True)
        for wid in list(self.service.items):
            await self.service.stop(wid)
        await self.service.setup.close()
        await self.service.probe.close()

    def commands(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    async def start_ready(self, wid):
        result = await self.service.start(wid)
        self.assertEqual('building', result['state'])
        await asyncio.wait_for(self.service.items[wid]['task'], 10)
        self.assertEqual('running', self.service.status(wid)['state'])

    async def test_reserved_ports_primary_generated_config_and_fresh_lifecycle(self):
        await self.start_ready(self.wid)
        item = self.service.items[self.wid]
        status = self.service.status(self.wid)
        self.assertEqual(2, len({row['port'] for row in status['services']}))
        primary = next(row for row in status['services'] if row['primary'])
        self.assertEqual(f"http://127.0.0.1:{primary['port']}", status['url'])
        self.assertEqual(status['url'], primary['url'])
        self.assertEqual([status['url'] + '/health'], ReadySession.urls)
        self.assertEqual('web', next(row['name'] for row in status['services'] if row['primary']))
        config = json.loads((item['directory'] / 'compose.generated.json').read_text())
        self.assertNotIn('container_name', config['services']['api'])
        self.assertNotIn('name', config['volumes']['data'])
        for service in config['services'].values():
            for port in service['ports']:
                self.assertEqual('127.0.0.1', port['host_ip'])
        self.assertEqual(['sh', '-c', 'echo "$$HOME"'], config['services']['web']['command'])
        self.assertEqual('prefix$$HOME$$$$suffix', config['services']['web']['environment']['TOKEN'])
        self.assertEqual(0o600, stat.S_IMODE((item['directory'] / 'compose.generated.json').stat().st_mode))
        self.assertTrue(self.service.reservations._handles)
        await self.service.stop(self.wid)
        self.assertFalse(self.service.reservations._handles)
        calls = self.commands()
        self.assertTrue(all(call[call.index('-p') + 1] == 'orch-' + self.wid[:12] for call in calls))
        down = [call for call in calls if 'down' in call]
        self.assertGreaterEqual(len(down), 2)
        self.assertTrue(all('-v' in call and '--remove-orphans' in call for call in down))
        up = next(call for call in calls if 'up' in call)
        self.assertIn('--force-recreate', up)
        self.assertIn('--renew-anon-volumes', up)

    async def test_two_worktrees_do_not_share_ports_and_stop_is_project_local(self):
        for wid in self.workspaces:
            await self.start_ready(wid)
        ports = [row['port'] for item in self.service.items.values() for row in item['services']]
        self.assertEqual(4, len(set(ports)))
        await self.service.stop(self.wid)
        remaining = next(iter(self.service.items))
        self.assertEqual('running', self.service.status(remaining)['state'])
        self.assertEqual(2, len(self.service.reservations._handles))

    async def test_build_failure_logs_cleanup_and_removal_hold(self):
        self.scenario.write_text('build-fail')
        await self.service.start(self.wid)
        await asyncio.wait_for(self.service.items[self.wid]['task'], 10)
        status = self.service.status(self.wid)
        self.assertEqual('failed', status['state'])
        self.assertEqual('build', status['failure']['kind'])
        self.assertIn('unique build failure', status['failure']['log_tail'])
        self.assertIn('container log tail', status['failure']['log_tail'])
        self.assertFalse(self.service.reservations._handles)
        self.assertFalse(self.service.holds(self.wid))
        self.assertTrue(any('down' in call and '-v' in call for call in self.commands()))

    async def test_cleanup_failure_retains_reservations_until_retry(self):
        await self.start_ready(self.wid)
        self.scenario.write_text('cleanup-fail')
        with self.assertRaises(InstanceError):
            await self.service.stop(self.wid)
        self.assertTrue(self.service.reservations._handles)
        self.assertTrue(self.service.holds(self.wid))
        self.assertEqual('cleanup', self.service.status(self.wid)['failure']['kind'])
        self.scenario.unlink()
        await self.service.stop(self.wid)
        self.assertFalse(self.service.reservations._handles)

    async def test_unavailable_is_distinct(self):
        self.service.docker.probe = SimpleNamespace(check=AsyncMock(return_value={'state': 'unavailable', 'reason': 'daemon stopped'}))
        with self.assertRaises(InstanceError) as caught:
            await self.service.start(self.wid)
        self.assertEqual(503, caught.exception.status)
        self.assertEqual('docker_unavailable', caught.exception.kind)
        self.assertFalse(self.service.reservations._handles)

    async def test_shutdown_hook_cleans_all_projects(self):
        app = web.Application()
        app['orch'] = self.orch
        register(app)
        service = app['test_instances']
        service.reservations = PortReservations(self.root / 'shutdown-ports')
        service.docker = DockerRunner(service, binary=lambda: str(self.binary), probe=AvailableProbe())
        for wid in self.workspaces:
            await service.start(wid)
            await asyncio.wait_for(service.items[wid]['task'], 10)
        for hook in app.on_shutdown:
            await hook(app)
        self.assertFalse(service.items)
        self.assertFalse(service.reservations._handles)

    async def test_orchestrator_checkout_uses_docker(self):
        path = Path(self.workspaces[self.wid]['path']) / 'src/orchestrator/cli.py'
        path.parent.mkdir(parents=True)
        path.touch()
        status = await self.service.start(self.wid)
        self.assertEqual('docker', status['runner'])
        await asyncio.wait_for(self.service.items[self.wid]['task'], 10)
        await self.service.stop(self.wid)

    async def test_start_failures_release_ports_and_append_logs(self):
        for scenario in ('start-fail', 'exited'):
            self.scenario.write_text(scenario)
            await self.service.start(self.wid)
            await asyncio.wait_for(self.service.items[self.wid]['task'], 10)
            status = self.service.status(self.wid)
            self.assertEqual('start', status['failure']['kind'])
            self.assertIn('container log tail', status['failure']['log_tail'])
            self.assertFalse(self.service.reservations._handles)
            await self.service.stop(self.wid)

    async def test_readiness_timeout_releases_ports(self):
        class UnreadySession(ReadySession):
            def get(self, url):
                raise OSError('not listening')
        with patch('orchestrator.docker_runner.ClientSession', UnreadySession), patch.dict('os.environ', {'ORCH_INSTANCE_READY_TIMEOUT': '1'}):
            await self.service.start(self.wid)
            await asyncio.wait_for(self.service.items[self.wid]['task'], 10)
        status = self.service.status(self.wid)
        self.assertEqual('readiness', status['failure']['kind'])
        self.assertIn('/health', status['failure']['message'])
        self.assertFalse(self.service.reservations._handles)

    async def test_successful_migration_job_allows_readiness(self):
        rows = [{'Service': 'migrate', 'State': 'exited', 'ExitCode': 0},
                {'Service': 'web', 'State': 'running', 'ExitCode': 0}]
        # Exercise Compose's NDJSON output as well as a delayed HTTP response.
        self.containers.write_text('\n'.join(json.dumps(row) for row in rows))
        class DelayedSession(ReadySession):
            attempts = 0
            def get(self, url):
                response = super().get(url)
                self.attempts += 1
                response.status = 503 if self.attempts == 1 else 200
                return response
        with patch('orchestrator.docker_runner.ClientSession', DelayedSession):
            await self.start_ready(self.wid)
        self.assertEqual(2, len(ReadySession.urls))
        self.assertTrue(self.service.reservations._handles)

    async def test_failed_job_and_stopped_published_service_are_cleaned(self):
        for row in ({'Service': 'migrate', 'State': 'exited', 'ExitCode': 1},
                    {'Service': 'web', 'State': 'exited', 'ExitCode': 0}):
            with self.subTest(row=row):
                self.containers.write_text(json.dumps([row]))
                await self.service.start(self.wid)
                await asyncio.wait_for(self.service.items[self.wid]['task'], 10)
                status = self.service.status(self.wid)
                self.assertEqual('failed', status['state'])
                self.assertEqual('start', status['failure']['kind'])
                self.assertIn(row['Service'], status['failure']['message'])
                self.assertFalse(self.service.reservations._handles)
                await self.service.stop(self.wid)

    def test_exit_classification_handles_missing_codes_and_multiple_services(self):
        cases = [
            ({'Service': 'migrate', 'State': 'exited', 'ExitCode': '0'}, False),
            ({'Service': 'migrate', 'State': 'exited', 'ExitCode': 2}, True),
            ({'Service': 'api', 'State': 'exited', 'ExitCode': 0}, True),
            ({'Service': 'web', 'State': 'running', 'ExitCode': 0}, False),
            ({'Service': 'migrate', 'State': 'dead', 'ExitCode': 0}, True),
            ({'Service': 'migrate', 'State': 'exited'}, True),
        ]
        for row, fails in cases:
            with self.subTest(row=row):
                self.assertEqual(fails, failed_container([row], {'api', 'web'}) is not None)
