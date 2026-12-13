"""Repository design systems: discovery, loading, interviewer context and the seeded workflow."""
import json
import tempfile
import unittest
from pathlib import Path

from orchestrator.design_interview import NO_DESIGN_SYSTEM, _design_system, wrap_brief
from orchestrator.design_system import find_design_system, interviewer_context, load_design_system, summarize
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
        self.assertEqual(system['counts'], {'colors': 1, 'type': 1, 'components': 1, 'docs': 3})
        self.assertEqual(system['tokens']['type'][0]['family'], 'sans')
        self.assertEqual(system['last_change']['by'], 'Claude')

    def test_summary_takes_paragraph_and_principles(self):
        summary = summarize(README)
        self.assertEqual(summary['text'], 'Calm control room for agents. It stays quiet until you are needed.')
        self.assertEqual(len(summary['principles']), 2)

    def test_hand_written_folder_and_none(self):
        self.assertIsNone(load_design_system(self.root))
        make_system(self.root, manifest=False)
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
