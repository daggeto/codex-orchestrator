"""Claude Design hand-off: folder prep, output parsing, the design node and the feature-designed graph."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator import claude_design as cd
from orchestrator.workflows import claude_design as node
from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
from orchestrator.workflows.feature_graph import FEATURE_GRAPH
from orchestrator.workflows.graph import compile_graph, parse_graph, routes, validate_graph


def profiles(graph):
    return {n['profile']: SimpleNamespace(backend='claude', name=n['profile'], fallback=None)
            for n in graph['nodes'] if n.get('profile')}


def write_design(folder: Path, screens=('home-default',)):
    (folder / 'screens').mkdir(parents=True, exist_ok=True)
    for screen in screens:
        (folder / 'screens' / f'{screen}.html').write_text('<!doctype html><title>x</title>')
    (folder / 'design.json').write_text(json.dumps({'version': 1, 'name': 'Home', 'screens': [
        {'id': s, 'title': s, 'file': f'screens/{s}.html'} for s in screens]}))
    (folder / 'canvas-url.txt').write_text('https://claude.ai/artifact/CANVAS1\n')
    (folder / 'DECISIONS.md').write_text('- Kept one primary button.\n')


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def test_prepare_writes_brief_contract_and_instructions(self):
        result = cd.prepare_folder(self.root, 'home', 'Home', '# Design brief: Home\n\nBody', 'Acme System')
        folder = self.root / 'design' / 'home'
        self.assertEqual(result['files'], ['BRIEF.md', 'CONTRACT.md', 'INSTRUCTIONS.md'])
        instructions = (folder / 'INSTRUCTIONS.md').read_text()
        for phrase in ('EVERY screen and state', 'Write tool only', 'Never run shell commands', 'DECISIONS.md',
                       'canvas-url.txt', '"Acme System"', 'never stop to ask'):
            self.assertIn(phrase, instructions)
        self.assertIn('"version": 1', (folder / 'CONTRACT.md').read_text())
        self.assertIn('Use no claude.ai design system', cd.instructions_markdown('Home', 'home', None))

    def test_prepare_keeps_design_output_and_rejects_escapes(self):
        folder = self.root / 'design' / 'home'
        write_design(folder)
        self.assertTrue(cd.prepare_folder(self.root, 'home', 'Home', 'brief', None)['designed'])
        self.assertTrue((folder / 'design.json').is_file())
        with self.assertRaises(ValueError):
            cd.prepare_folder(self.root, '../outside', 'x', 'brief', None)
        with self.assertRaises(ValueError):
            cd.prepare_folder(self.root, 'home', 'Home', '  ', None)

    def test_brief_folders_are_required_for_design_stage(self):
        cd.prepare_folder(self.root, 'home', 'Home', '# Design brief: Home\n', None)
        folder = self.root / 'design' / 'home'
        self.assertEqual(cd.normalize_design_brief(str(folder)), str(folder))
        self.assertEqual(cd.normalize_design_brief(str(folder / 'INSTRUCTIONS.md')), str(folder))
        for value in ('', 'none', 'design/home', str(self.root)):
            with self.subTest(value), self.assertRaises(ValueError):
                cd.normalize_design_brief(value)
        [found] = cd.discover_design_briefs(self.root)
        self.assertEqual((found['name'], found['designed']), ('Home', False))

    def test_design_ready_needs_manifest_and_canvas_url(self):
        folder = self.root / 'design' / 'home'
        folder.mkdir(parents=True)
        self.assertIsNone(cd.design_ready(folder)[0])
        write_design(folder)
        manifest, missing = cd.design_ready(folder)
        self.assertEqual((manifest['name'], missing), ('Home', None))
        option = cd.review_option(folder, {'session_id': 's', 'workspace_id': 'w'})
        self.assertEqual(option['canvas_url'], 'https://claude.ai/artifact/CANVAS1')
        self.assertEqual([s['file'] for s in option['screens']], ['screens/home-default.html'])
        self.assertIn('primary button', option['decisions'])


class CommandAndOutputTests(unittest.TestCase):
    def test_prompt_comes_before_the_variadic_tool_list(self):
        argv = cd.claude_command('/design go', continue_session=True)
        self.assertEqual(argv[:3], ['claude', '/design go', '--continue'])
        self.assertEqual(argv[-2:], ['--disallowedTools', 'Bash'])
        self.assertIn('[orch] Claude Design run 3 exited', cd.shell_script(argv, 3))
        self.assertEqual(cd.launch_prompt('/r/design/home'), '/design Read design/home/INSTRUCTIONS.md and follow it.')
        self.assertTrue(cd.desktop_url('/design go', '/r').startswith('claude://code/new?q=%2Fdesign%20go&folder=%2Fr'))

    def test_parse_output_reads_progress(self):
        text = ('⏺ Artifact(→ new artifact from type https://claude.ai/artifact/TYPE)\n'
                '  ⎿  Created ⧉ https://claude.ai/artifact/CANVAS from Artifact type ⧉ https://claude.ai/artifact/TYPE\n'
                '⏺ Artifact("canvas/project/Main.dc.html")\n'
                '  ⎿  Updated ⧉ https://claude.ai/artifact/CANVAS\n'
                '⏺ Now the Investigate screen.\n'
                '  ⏵⏵ accept edits on · esc to interrupt\n')
        progress = cd.parse_output(text)
        self.assertEqual(progress.canvas_url, 'https://claude.ai/artifact/CANVAS')
        self.assertEqual(progress.artifact_calls, 2)
        self.assertTrue(progress.working)
        self.assertEqual(progress.last_line, 'Now the Investigate screen.')
        self.assertIsNone(progress.prompt)
        done = cd.parse_output("printf '[orch] Claude Design run 1 exited (%s)'\n[orch] Claude Design run 1 exited (0)\n")
        self.assertEqual(done.exits, {1: 0})
        self.assertIn('trust', cd.parse_output('Is this a project you created or one you trust?').prompt)


class GraphTests(unittest.TestCase):
    def test_feature_designed_compiles_and_feature_is_unchanged(self):
        graph, errors = parse_graph(FEATURE_DESIGNED_GRAPH)
        self.assertEqual(errors, [])
        self.assertEqual(validate_graph(graph, profiles(FEATURE_DESIGNED_GRAPH)), [])
        self.assertEqual(routes(graph, graph.node('design')), {'done': 'design-approval'})
        self.assertEqual(routes(graph, graph.node('design-approval')), {'approved': 'ux', 'changes_requested': 'design'})
        workflow = compile_graph(graph, profiles(FEATURE_DESIGNED_GRAPH))
        self.assertTrue(workflow.design_stage)
        feature = compile_graph(parse_graph(FEATURE_GRAPH)[0], profiles(FEATURE_GRAPH))
        self.assertFalse(feature.design_stage)
        self.assertEqual(FEATURE_GRAPH['entry'], 'ux')
        self.assertNotIn('design', {n['kind'] for n in FEATURE_GRAPH['nodes']})

    def test_design_nodes_take_no_profile(self):
        data = {'name': 'x', 'entry': 'd', 'nodes': [{'id': 'd', 'kind': 'design', 'profile': 'architect', 'instructions': 'go'}]}
        graph, _ = parse_graph(data)
        paths = [e['path'] for e in validate_graph(graph, {'architect': SimpleNamespace(backend='codex')})]
        self.assertIn('nodes[0].profile', paths)


class DesignNodeTests(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_mode_finishes_when_the_folder_is_written(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cd.prepare_folder(root, 'home', 'Home', '# Design brief: Home\n', None)
            folder = root / 'design' / 'home'
            ctx = SimpleNamespace(
                variables={'design_file': str(folder), 'claude_design_launch': 'desktop', 'task_id': 't1', '_graph_visits': {}},
                persist=AsyncMock(), registry=SimpleNamespace(task_service=None),
                store=SimpleNamespace(task_status=AsyncMock(), one=AsyncMock(return_value={'workspace_id': 'w1'}), task=AsyncMock()))
            step = SimpleNamespace(step_id='design', upstream=['design-approval'], table={'done': 'design-approval'},
                                   node={'instructions': 'Read {{design_folder}}/INSTRUCTIONS.md and follow it.'})

            async def designer():
                await asyncio.sleep(0.05)
                write_design(folder)
            with patch.object(node, 'POLL_SECONDS', 0.01), patch.object(node, 'QUIET_SECONDS', 0):
                started = time.time()
                writer = asyncio.create_task(designer())
                result = await asyncio.wait_for(node.run_design_node(step, ctx, {}), 5)
                await writer
            self.assertTrue(result.success, result.error)
            self.assertEqual(result.next_step, 'design-approval')
            state = result.output['_claude_design']
            self.assertEqual((state['status'], state['mode'], state['screens']), ('complete', 'desktop', 1))
            self.assertIn('claude://code/new', state['desktop_url'])
            self.assertGreaterEqual(state['started_at'], started - 1)
            outputs = result.output['_graph']['design']
            self.assertEqual(outputs['artifacts']['claude_design'], str(folder))

    async def test_unprepared_folder_fails(self):
        ctx = SimpleNamespace(variables={'design_file': 'none'}, registry=SimpleNamespace())
        step = SimpleNamespace(step_id='design', upstream=[], table={}, node={'instructions': ''})
        result = await node.run_design_node(step, ctx, {})
        self.assertFalse(result.success)
        self.assertIn('prepared from a design brief', result.error)


if __name__ == '__main__':
    unittest.main()
