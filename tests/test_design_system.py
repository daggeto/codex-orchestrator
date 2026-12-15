"""Repository design systems: discovery, loading, interviewer context and the seeded workflow."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from orchestrator.api import design
from orchestrator.state.store import StateStore

from orchestrator.design_interview import NO_DESIGN_SYSTEM, _design_system, wrap_brief
from orchestrator.design_system import design_system_folder, find_design_system, interviewer_context, load_design_system, summarize
from orchestrator.roles.loader import load_role
from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
from orchestrator.workflows.graph import parse_graph, validate_graph

ROOT = Path(__file__).resolve().parents[1]
README = """Calm control room for agents.
It stays quiet until you are needed.

1. **Status is the signal.** Color means state.
2. **Scan first.** Lists answer what needs me.

## Visual foundations
Use `surface` for cards.
"""


def make_system(root: Path, manifest=True, tokens=None):
    project = root / 'design-system' / 'project'
    (project / 'components' / 'Button').mkdir(parents=True)
    if manifest:
        (project / 'design-system.json').write_text(json.dumps({
            'v': 3, 'layout': 'files', 'title': 'Acme Design System', 'docs': {'readme': 'project/README.md'},
            'lastChange': {'by': 'Claude', 'at': '2026-12-08T18:00:00Z', 'note': 'First version.'}}))
    (project / 'README.md').write_text(README)
    (project / 'patterns.md').write_text('# Page patterns\n\nOne primary action.')
    (project / 'changes.md').write_text('# Changes\n\n- Dec 8: created.')
    (project / 'components' / 'Button' / 'README.md').write_text('# Button\n\nButtons trigger one action. More text.')
    (project / 'tokens.json').write_text(json.dumps(tokens if tokens is not None else {
        'color': {'themes': [{'id': 'dark'}, {'id': 'light'}],
                  'tokens': [{'name': 'surface', 'value': {'dark': '#111', 'light': '#fff'}, 'usage': 'Cards.'}]},
        'type': {'families': {'sans': 'Plex'}, 'groups': [{'name': 'UI', 'family': 'sans',
                 'styles': [{'name': 'body', 'fontSize': '14px', 'fontWeight': 400}]}]},
        'spacing': {'tokens': [{'name': 'space-1', 'value': '4px', 'usage': 'Tight gaps.'}]}}))
    return project


class DesignSystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def test_loads_claude_design_export(self):
        make_system(self.root)
        system = load_design_system(self.root)
        self.assertNotIn('error', system)
        self.assertEqual((system['title'], system['path']), ('Acme Design System', 'design-system'))
        self.assertEqual([doc['id'] for doc in system['docs']], ['rules', 'patterns', 'changes'])
        self.assertEqual(system['counts'], {'colors': 1, 'type': 1, 'components': 1, 'planned': 0, 'docs': 3})
        self.assertEqual(system['tokens']['type'][0]['family'], 'sans')
        self.assertEqual(system['last_change']['by'], 'Claude')

    def test_preview_folder_and_paths(self):
        project = make_system(self.root)
        self.assertEqual(design_system_folder(self.root), self.root / 'design-system')
        component = load_design_system(self.root)['components'][0]
        self.assertFalse(component['preview'])
        self.assertIsNone(component['preview_path'])
        preview = project / 'components/Button/preview.html'
        preview.write_text('<button>Preview</button>')
        component = load_design_system(self.root)['components'][0]
        self.assertTrue(component['preview'])
        self.assertEqual(component['preview_path'], 'project/components/Button/preview.html')
        preview.unlink()
        outside = self.root / 'outside.html'
        outside.write_text('Outside')
        preview.symlink_to(outside)
        component = load_design_system(self.root)['components'][0]
        self.assertFalse(component['preview'])
        self.assertIsNone(component['preview_path'])

    def test_preview_folder_rejects_checkout_root_and_missing_folder(self):
        self.assertIsNone(design_system_folder(self.root / 'missing'))
        self.assertIsNone(design_system_folder(self.root))
        (self.root / 'design-system.json').write_text('{}')
        self.assertIsNone(design_system_folder(self.root))
        (self.root / 'design-system.json').unlink()
        (self.root / 'project').mkdir()
        (self.root / 'project/design-system.json').write_text('{}')
        self.assertIsNone(design_system_folder(self.root))

    def test_checkout_root_system_keeps_docs_without_preview(self):
        (self.root / 'design-system.json').write_text('{"title": "Root system"}')
        (self.root / 'README.md').write_text('# Root rules')
        component = self.root / 'components/Button'
        component.mkdir(parents=True)
        (component / 'README.md').write_text('# Button')
        (component / 'preview.html').write_text('<button>Preview</button>')
        system = load_design_system(self.root)
        self.assertEqual(system['title'], 'Root system')
        self.assertEqual(system['docs'][0]['markdown'], '# Root rules')
        self.assertFalse(system['components'][0]['preview'])
        self.assertIsNone(system['components'][0]['preview_path'])

    def test_summary_takes_paragraph_and_principles(self):
        summary = summarize(README)
        self.assertEqual(summary['text'], 'Calm control room for agents. It stays quiet until you are needed.')
        self.assertEqual(len(summary['principles']), 2)

    def test_hand_written_folder_and_none(self):
        self.assertIsNone(load_design_system(self.root))
        make_system(self.root, manifest=False)
        (self.root / 'design-system' / 'README.md').write_text('# Design system\nHand-written rules.')
        self.assertTrue(find_design_system(self.root).is_dir())
        system = load_design_system(self.root)
        self.assertEqual(system['title'], 'Design system')
        self.assertEqual(system['counts']['components'], 1)

    def test_nested_manifest_is_found(self):
        nested = self.root / 'packages' / 'ui'
        nested.mkdir(parents=True)
        (nested / 'design-system.json').write_text('{"title": "UI kit"}')
        (nested / 'README.md').write_text('Kit rules.')
        (self.root / 'node_modules' / 'x').mkdir(parents=True)
        (self.root / 'node_modules' / 'x' / 'design-system.json').write_text('{}')
        self.assertEqual(find_design_system(self.root), nested / 'design-system.json')

    def test_bad_json_is_reported_not_raised(self):
        make_system(self.root)
        (self.root / 'design-system' / 'project' / 'tokens.json').write_text('{nope')
        self.assertIn('tokens.json', load_design_system(self.root)['error'])

    def test_escaping_readme_is_ignored(self):
        project = make_system(self.root)
        (project / 'design-system.json').write_text(json.dumps({'title': 'X', 'docs': {'readme': '../../../../etc/passwd'}}))
        system = load_design_system(self.root)
        self.assertTrue(all(doc['path'].startswith('design-system/') for doc in system['docs']))

    def test_context_names_tokens_components_and_is_capped(self):
        make_system(self.root)
        system = load_design_system(self.root)
        text = interviewer_context(system)
        for expected in ('Status is the signal', 'color surface: dark #111, light #fff. Cards.', '- Button: Buttons trigger one action.'):
            self.assertIn(expected, text)
        self.assertLess(len(interviewer_context(system, limit=100)), 200)
        self.assertIn('truncated', interviewer_context(system, limit=100))


class DesignSystemFilesApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.store = StateStore(self.root / 'state.db')
        self.addAsyncCleanup(self.store.close)
        await self.store.init()
        for rid in ('repo', 'other'):
            checkout = self.root / rid
            checkout.mkdir()
            await self.store.write(
                "INSERT INTO repositories VALUES (?,?,?,?,1,'now','now')",
                (rid, rid, str(checkout), str(checkout / '.git')))
        for wid, rid in (('wt', 'repo'), ('other-wt', 'other'), ('root-system', 'repo'), ('gone', 'repo'), ('main', 'repo')):
            checkout = self.root / wid
            checkout.mkdir()
            await self.store.write(
                "INSERT INTO workspaces VALUES (?,?,?,?,?,'sha','active','now','now')",
                (wid, rid, 'main' if wid == 'main' else 'worktree', str(checkout), wid))
        self.project = make_system(self.root / 'wt')
        (self.project / 'components/Button/preview.html').write_text(
            '<link rel="stylesheet" href="../../../css/tokens.css">'
            '<link rel="stylesheet" href="../bundle.css"><button>Worktree</button>')
        (self.project / 'components/bundle.css').write_text('button { color: red; }')
        folder = self.project.parent
        (folder / 'css').mkdir()
        (folder / 'css/tokens.css').write_text(':root { --color: red; }')
        (self.root / 'secret.html').write_text('Secret')
        (folder / 'escape.html').symlink_to(self.root / 'secret.html')
        (folder / 'secret.py').write_text('secret = True')
        (folder / 'alias.html').symlink_to(folder / 'secret.py')
        for suffix in ('js', 'md'):
            (folder / f'secret.{suffix}').write_text('Secret')
        (self.root / 'root-system/design-system.json').write_text('{}')
        make_system(self.root / 'gone')
        shutil.rmtree(self.root / 'gone')
        main_project = make_system(self.root / 'main')
        (main_project / 'components/Button/preview.html').write_text('<button>Main</button>')
        app = web.Application()
        app['orch'] = SimpleNamespace(store=self.store)
        design.register(app)
        self.client = TestClient(TestServer(app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()

    def file_url(self, path, workspace='wt', repository='repo'):
        return URL(f'/api/repositories/{repository}/design-system/workspaces/{workspace}/files/{path}', encoded=True)

    async def test_files_and_security_headers(self):
        for path, text in (
            ('project/components/Button/preview.html', 'Worktree'),
            ('project/components/bundle.css', 'button'), ('css/tokens.css', '--color'),
        ):
            with self.subTest(path=path):
                response = await self.client.get(self.file_url(path))
                self.assertEqual(response.status, 200)
                self.assertIn(text, await response.text())
                self.assertEqual(response.headers['Content-Security-Policy'], 'sandbox allow-scripts')
                self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertNotIn('Access-Control-Allow-Origin', response.headers)
        response = await self.client.get(self.file_url('project/components/Button/preview.html', workspace='main'))
        self.assertEqual(response.status, 200)
        self.assertIn('Main', await response.text())

    async def test_missing_and_unsafe_files(self):
        # Encode dot segments so the client sends them to this endpoint instead
        # of resolving the URL to a different route before the request.
        cases = [
            ('missing.html', 'wt', 'repo'), ('preview.html', 'unknown', 'repo'),
            ('preview.html', 'other-wt', 'repo'), ('preview.html', 'wt', 'other'),
            ('..%2F..%2Fsecret.html', 'wt', 'repo'), ('project/%2e%2e/%2e%2e/secret.html', 'wt', 'repo'),
            ('%2Fetc%2Fpasswd', 'wt', 'repo'), ('%5Cetc%5Cpasswd', 'wt', 'repo'),
            ('bad%00.html', 'wt', 'repo'), ('escape.html', 'wt', 'repo'),
            ('alias.html', 'wt', 'repo'), ('secret.py', 'wt', 'repo'),
            ('secret.js', 'wt', 'repo'), ('secret.md', 'wt', 'repo'),
            ('preview.html', 'gone', 'repo'), ('design-system.json', 'root-system', 'repo'),
        ]
        for path, workspace, repository in cases:
            with self.subTest(path=path, workspace=workspace, repository=repository):
                response = await self.client.get(self.file_url(path, workspace, repository))
                self.assertEqual(response.status, 404)
                self.assertEqual(await response.text(), 'Preview file not found.')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')

    async def test_presence_remains_after_workspace_archival(self):
        await self.store.write("UPDATE workspaces SET status='archived' WHERE workspace_id='wt'")
        response = await self.client.get('/api/repositories/repo/design-system?workspace_id=wt')
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertTrue(data['available'])
        self.assertTrue(data['files_available'])
        self.assertEqual(data['preview']['workspace_id'], 'wt')
        self.assertEqual(data['design_system']['title'], 'Acme Design System')

    async def test_presence_preserves_root_system_docs_without_files(self):
        response = await self.client.get('/api/repositories/repo/design-system?workspace_id=root-system')
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertIsNotNone(data['design_system'])
        self.assertTrue(data['available'])
        self.assertFalse(data['files_available'])

    async def test_presence_hides_missing_checkout(self):
        for workspace in ('gone', 'other-wt'):
            response = await self.client.get(f'/api/repositories/repo/design-system?workspace_id={workspace}')
            if workspace == 'other-wt':
                self.assertEqual(response.status, 404)
            else:
                self.assertEqual(response.status, 200)
                self.assertIsNone((await response.json())['design_system'])


class InterviewerTests(unittest.IsolatedAsyncioTestCase):
    async def test_worktree_falls_back_to_main_checkout(self):
        with tempfile.TemporaryDirectory() as main, tempfile.TemporaryDirectory() as worktree:
            make_system(Path(main))
            system, root = await _design_system(Path(worktree), main)
            self.assertEqual((system['title'], root), ('Acme Design System', Path(main)))
            self.assertEqual(await _design_system(Path(worktree), None), (None, None))
        self.assertIn('No design system', NO_DESIGN_SYSTEM)

    def test_brief_names_design_system(self):
        with_system = wrap_brief({'name': 'H', 'slug': 'h', 'body': 'x'}, repository='r', checkout='/repo', branch='main',
                                 design_system='/repo/design-system')
        self.assertIn('| Design system | `/repo/design-system/` |', with_system)
        self.assertIn('Read and follow', with_system)
        without = wrap_brief({'name': 'H', 'slug': 'h', 'body': 'x'}, repository='r', checkout='/repo', branch='main')
        self.assertIn('| Design system | none |', without)


class WorkflowTests(unittest.TestCase):
    def test_seeded_graph_validates_with_repository_roles(self):
        roles = {role.name: role for role in map(load_role, (ROOT / 'roles').glob('*.toml'))}
        graph, errors = parse_graph(DESIGN_SYSTEM_GRAPH)
        self.assertEqual(errors, [])
        self.assertEqual(validate_graph(graph, roles, set()), [])
        self.assertEqual(roles['design-system-architect'].sandbox, 'workspace-write')
        self.assertEqual(roles['design-system-writer'].sandbox, 'workspace-write')
        ids = [node['id'] for node in DESIGN_SYSTEM_GRAPH['nodes']]
        self.assertEqual(ids, ['discover', 'direction-approval', 'build-foundation', 'build-components', 'review', 'acceptance'])
        text = json.dumps(DESIGN_SYSTEM_GRAPH)
        self.assertNotIn('{{build.', text)
        self.assertIn('{{design_system_tool}} check design-system', text)

    def test_design_system_tool_is_a_builtin_template_value(self):
        from orchestrator.design_system_tools import tool_command
        from orchestrator.workflows.graph import render_template
        self.assertEqual(render_template('{{design_system_tool}} check', {}, {}), tool_command() + ' check')
        self.assertTrue(tool_command().endswith('-m orchestrator.design_system_tools'))


if __name__ == '__main__':
    unittest.main()
