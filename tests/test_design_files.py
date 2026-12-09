"""Design folders, the design brief frame and the Pencil-to-folder graph upgrade."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator.design_files import (DESIGN_MODE_PROMPT, discover_design_files, grant_design_access,
                                       normalize_design_file, read_manifest)
from orchestrator.design_interview import slugify, split_brief, wrap_brief
from orchestrator.workflow_defs import WorkflowDefService
from orchestrator.workflows.feature_graph import FEATURE_GRAPH
from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH


def make_design(root: Path, slug: str, manifest=None, screens=('home-empty',)) -> Path:
    folder = root / 'design' / slug
    (folder / 'screens').mkdir(parents=True)
    for screen in screens:
        (folder / 'screens' / f'{screen}.html').write_text('<!doctype html><title>x</title>')
    data = manifest if manifest is not None else {
        'version': 1, 'name': slug.replace('-', ' ').title(),
        'screens': [{'id': s, 'file': f'screens/{s}.html'} for s in screens]}
    (folder / 'design.json').write_text(data if isinstance(data, str) else json.dumps(data))
    return folder


class DesignFolderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def test_valid_manifest_is_read(self):
        folder = make_design(self.root, 'home-dashboard', screens=('home-empty', 'home-dense'))
        self.assertEqual(len(read_manifest(folder)['screens']), 2)

    def test_manifest_problems_are_reported(self):
        cases = {
            'bad-json': '{nope',
            'no-version': {'name': 'x', 'screens': [{'file': 'screens/home-empty.html'}]},
            'no-screens': {'version': 1, 'name': 'x', 'screens': []},
            'missing-screen': {'version': 1, 'name': 'x', 'screens': [{'file': 'screens/gone.html'}]},
            'escapes': {'version': 1, 'name': 'x', 'screens': [{'file': '../../outside.html'}]},
        }
        for slug, manifest in cases.items():
            with self.subTest(slug):
                with self.assertRaises(ValueError):
                    read_manifest(make_design(self.root, slug, manifest))

    def test_normalize_accepts_folder_or_manifest_and_rejects_others(self):
        folder = make_design(self.root, 'home')
        self.assertEqual(normalize_design_file(str(folder)), str(folder))
        self.assertEqual(normalize_design_file(str(folder / 'design.json')), str(folder))
        self.assertEqual(normalize_design_file(''), 'none')
        self.assertEqual(normalize_design_file('None'), 'none')
        for value in ('design/home', str(self.root / 'missing'), str(self.root / 'app.pen')):
            with self.subTest(value), self.assertRaises(ValueError):
                normalize_design_file(value)

    def test_discovery_lists_valid_and_invalid_folders(self):
        make_design(self.root, 'good')
        make_design(self.root, 'broken', {'version': 1, 'name': 'Broken', 'screens': []})
        (self.root / 'design' / 'no-manifest').mkdir()
        found = {item['label']: item for item in discover_design_files(self.root)}
        self.assertEqual(set(found), {'design/good', 'design/broken'})
        self.assertEqual(found['design/good']['screens'], 1)
        self.assertNotIn('error', found['design/good'])
        self.assertIn('screens', found['design/broken']['error'])
        self.assertEqual(discover_design_files(self.root / 'nothing-here'), [])

    def test_access_adds_rules_and_readable_folder_only(self):
        role = {'system_prompt': 'Base', 'claude_flags': ['--x'], 'config_overrides': {}}
        grant_design_access(role, '/repo/design/home')
        self.assertTrue(role['system_prompt'].endswith(DESIGN_MODE_PROMPT))
        self.assertEqual(role['claude_flags'], ['--x', '--add-dir', '/repo/design/home'])
        self.assertEqual(role['config_overrides'], {})
        self.assertIn('Never copy markup', DESIGN_MODE_PROMPT)


class BriefTests(unittest.TestCase):
    def test_split_keeps_nested_fences_and_metadata(self):
        reply = ('Here it is.\n\n```design-brief\nslug: Home Dash!\nname: Home dashboard\n'
                 '## Problem\nSlow triage\n```text\n[ list ]\n```\n## States\nall\n```\n')
        visible, brief = split_brief(reply)
        self.assertEqual(visible, 'Here it is.')
        self.assertEqual((brief['slug'], brief['name']), ('home-dash', 'Home dashboard'))
        self.assertTrue(brief['body'].startswith('## Problem'))
        self.assertIn('[ list ]', brief['body'])
        self.assertTrue(brief['body'].endswith('all'))

    def test_reply_without_brief(self):
        self.assertEqual(split_brief('Who uses this screen?'), ('Who uses this screen?', None))

    def test_wrap_has_metadata_folder_and_contract(self):
        text = wrap_brief({'name': 'Home', 'slug': 'home', 'body': '## Problem\nx'},
                          repository='orch', checkout='/repo', branch='main', today='2026-12-09')
        for expected in ('| Project | orch |', '`/repo/design/home/`', 'design.json', 'BRIEF.md',
                         'tokens.json', 'screens/', '"version": 1', '## Problem\nx', 'Before you export'):
            self.assertIn(expected, text)

    def test_slugify(self):
        self.assertEqual(slugify('  Home / Dashboard v2 '), 'home-dashboard-v2')
        self.assertEqual(slugify('!!!'), 'design')


class GraphUpgradeTests(unittest.IsolatedAsyncioTestCase):
    async def upgrade(self, rows):
        written = []
        store = SimpleNamespace(
            one=AsyncMock(side_effect=lambda sql, params: None if 'meta' in sql else rows.get(params[0])),
            write=AsyncMock(side_effect=lambda sql, params: written.append((sql, params))))
        service = WorkflowDefService(SimpleNamespace(store=store, workflows={}, roles={}))
        service.check = lambda data: (None, [])
        service._revision = AsyncMock()
        service.reload = AsyncMock()
        await service.adopt_design_folder_inputs()
        return written

    async def test_only_pencil_graphs_are_upgraded(self):
        pencil = json.loads(json.dumps(FEATURE_GRAPH))
        ux = next(node for node in pencil['nodes'] if node['id'] == 'ux')
        ux['instructions'] = 'Read it through the Pencil tools.'
        custom = json.loads(json.dumps(FEATURE_LITE_GRAPH))
        written = await self.upgrade({
            'feature': {'name': 'feature', 'version': 3, 'definition': pencil},
            'feature-lite': {'name': 'feature-lite', 'version': 2, 'definition': custom}})
        updates = [params for sql, params in written if sql.startswith('UPDATE workflow_defs')]
        self.assertEqual([params[-1] for params in updates], ['feature'])
        saved = json.loads(updates[0][0])
        self.assertNotIn('pencil', json.dumps(saved).lower())
        self.assertEqual(updates[0][1], 4)
        self.assertTrue(any('meta' in sql for sql, _ in written))


if __name__ == '__main__':
    unittest.main()
