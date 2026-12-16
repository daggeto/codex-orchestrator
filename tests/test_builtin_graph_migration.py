"""Migration contracts. Written in the source stage; QA owns execution."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from orchestrator.state.store import StateStore, WorkflowRunRecord
from orchestrator.workflow_defs import WorkflowDefService, Conflict
from orchestrator.workflows import builtins
from orchestrator.workflows.feedback import feedback_analysis_workflow
from orchestrator.workflows.scope import scope_options_workflow
from orchestrator.workflows.engine import Workflow, continuation_checkpoint
from orchestrator.workflows.graph import GraphError, compile_graph, parse_graph
from orchestrator.workflows.step_types import build_steps, serialize_step, STEP_TYPES


def profiles(seed):
    graph, _ = parse_graph(seed)
    return dict.fromkeys(Workflow(name=graph.name, steps=build_steps(graph.nodes)).required_roles, object())


def compile_seed(seed):
    graph, errors = parse_graph(seed)
    assert not errors, errors
    return compile_graph(graph, profiles(seed))


class SeedParityTests(unittest.TestCase):
    def test_instruction_metadata_preserves_type_ids_for_top_level_and_embedded_steps(self):
        from orchestrator.workflows.steps import AssignStep, ReviewStep, ParallelStep
        from orchestrator.workflows.ux_contract import UXApplicabilityStep
        assignment = AssignStep('assign', role='implementer', message_template='Implement')
        review = ReviewStep('review', role='reviewer', review_template='Review')
        applicability = UXApplicabilityStep()
        for step, expected in ((assignment, 'assign'), (review, 'review'),
                               (applicability, 'ux-applicability')):
            with self.subTest(step=expected):
                serialized = serialize_step(step, {})
                self.assertEqual(serialized['step'], expected)
                self.assertIn(serialized['step'], STEP_TYPES)
        parallel = serialize_step(ParallelStep('parallel', sub_steps=[assignment, review]), {})
        self.assertEqual(parallel['step'], 'parallel')
        self.assertEqual([child['$step']['step'] for child in parallel['args']['sub_steps']], ['assign', 'review'])
        self.assertIn('message_template', serialize_step(applicability, {})['attrs'])

    def test_all_nine_factories_keep_their_contract(self):
        factories = [builtins.small_change_workflow, builtins.ui_small_workflow,
                     builtins.backend_feature_workflow, builtins.bugfix_workflow,
                     builtins.review_workflow, builtins.research_workflow,
                     builtins.pr_completion_workflow, feedback_analysis_workflow, scope_options_workflow]
        seeds = {s['name']: s for s in builtins.builtin_graph_seeds(include_retired=True)}
        self.assertEqual(len(seeds), 9)
        self.assertEqual({s['name'] for s in builtins.builtin_graph_seeds()}, set(seeds) - builtins.RETIRED_WORKFLOWS)
        for factory in factories:
            expected = factory()
            expected.group = builtins.WORKFLOW_GROUPS.get(expected.name, '')
            with self.subTest(name=expected.name):
                seed = seeds[expected.name]
                graph, errors = parse_graph(seed)
                self.assertEqual(errors, [])
                self.assertEqual(graph.to_dict(), seed)
                actual = compile_seed(seed)
                for key in ('signature', 'name', 'description', 'max_iterations', 'initial_variables',
                            'publication_policy', 'review_policy', 'ux_policy_version', 'role_overrides',
                            'internal', 'group', 'required_roles'):
                    self.assertEqual(getattr(actual, key), getattr(expected, key), key)
                self.assertEqual([s.step_id for s in actual.steps], [s.step_id for s in expected.steps])

    def test_legacy_checkpoint_keeps_step_and_budget(self):
        for step in ('revise', 'validate'):
            old = builtins.small_change_workflow()
            seed = next(s for s in builtins.builtin_graph_seeds() if s['name'] == old.name)
            record = WorkflowRunRecord(run_id='legacy', workflow_name=old.name, status='paused',
                config={'workflow_signature': old.signature, 'review_policy': old.review_policy,
                        'ux_policy_version': old.ux_policy_version, 'iteration_limit': 91},
                state={'checkpoint': {'next_step': step, 'variables': {}, 'iteration': 8, 'threads': {}}})
            checkpoint = continuation_checkpoint(compile_seed(seed), record)
            self.assertEqual(checkpoint['next_step'], step)
            self.assertEqual(record.config['iteration_limit'], 91)


class StoredMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = StateStore(Path(directory.name) / 'state.db')
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        self.seeds = builtins.builtin_graph_seeds()
        from orchestrator.roles.loader import load_all_roles
        roles = load_all_roles(Path(__file__).resolve().parents[1] / 'roles')
        self.orch = SimpleNamespace(store=self.store, workflows={}, roles=roles)
        self.service = WorkflowDefService(self.orch)
        await self.service.seed_defaults()
        await self.service.adopt_builtin_graphs()
        await self.service.reload()

    async def test_catalog_versions_and_repeat_seed(self):
        await self.service.seed_defaults()
        listing = await self.service.list()
        self.assertEqual(listing['system'], [])
        expected = [
            'feedback-analysis', 'small-change', 'pr-completion', 'scope-options',
            'feedback', 'feature', 'feature-lite', 'design-system',
            'feature-designed',  # Inherited from the rebased base, not migrated.
        ]
        self.assertCountEqual([workflow['name'] for workflow in listing['workflows']], expected)
        self.assertEqual(set(self.orch.workflows), set(expected))
        for seed in self.seeds:
            revisions = await self.service.revisions(seed['name'])
            self.assertEqual([r['version'] for r in revisions], [1])
            self.assertEqual(revisions[0]['definition'], seed)

    async def test_fixed_update_owns_structure_and_rejects_stale_version(self):
        stored = await self.service.get('small-change')
        incoming = deepcopy(stored['definition'])
        incoming['description'] = 'New description'
        incoming['max_iterations'] = 80
        incoming['settings'] = {'internal': True}
        incoming['entry'] = 'done'
        incoming['edges'] = []
        incoming['nodes'][0].update(label='Tampered', profile='missing', config={})
        incoming['nodes'][0]['position'] = {'x': 20, 'y': 30}
        signature = self.orch.workflows['small-change'].signature
        updated = await self.service.update('small-change', incoming, 1)
        self.assertEqual(updated['version'], 2)
        self.assertEqual(self.orch.workflows['small-change'].signature, signature)
        self.assertEqual(updated['definition']['settings'], stored['definition']['settings'])
        self.assertEqual(updated['definition']['nodes'][0]['config'], stored['definition']['nodes'][0]['config'])
        self.assertEqual(updated['definition']['nodes'][0]['position'], {'x': 20, 'y': 30})
        with self.assertRaises(Conflict):
            await self.service.update('small-change', incoming, 1)
        incoming['nodes'].pop()
        with self.assertRaises(GraphError):
            await self.service.update('small-change', incoming, 2)
        with self.assertRaises(GraphError):
            await self.service.create(stored['definition'])

    async def test_missing_nested_qa_is_visible_and_not_runnable(self):
        self.orch.roles.pop('qa')
        await self.service.reload()
        for name in ('small-change',):
            item = await self.service.get(name)
            self.assertFalse(item['runnable'])
            self.assertTrue(any("unknown profile 'qa'" in p['message'] for p in item['errors']))

    async def test_delete_is_permanent_and_plain_graph_can_reuse_name(self):
        await self.service.delete('small-change')
        await self.service.seed_defaults()
        await self.service.adopt_builtin_graphs()
        await self.service.reload()
        self.assertNotIn('small-change', self.orch.workflows)
        definition = {'name': 'small-change', 'nodes': [{'id': 'new', 'kind': 'human', 'instructions': 'Continue?'}]}
        row = await self.service.create(definition)
        self.assertTrue(row['runnable'])
        self.assertNotIn('settings', row['definition'])
        record = WorkflowRunRecord(run_id='old', workflow_name='small-change', status='paused',
            config={}, state={'checkpoint': {'next_step': 'validate', 'variables': {}}})
        with self.assertRaisesRegex(ValueError, 'saved step validate is unavailable in workflow small-change'):
            continuation_checkpoint(self.orch.workflows['small-change'], record)

    async def test_retire_unused_tombstones_once_and_keeps_history(self):
        import json
        from orchestrator.state.models import now
        await self.store.write("DELETE FROM meta WHERE key='workflow_retire_unused_2026_12'")
        for name in ('ui-small', 'prototype'):
            await self.store.write("INSERT INTO workflow_defs (name,definition_json,version,created_at,updated_at) VALUES (?,?,1,?,?)",
                                   (name, json.dumps({'name': name, 'nodes': [{'id': 'a', 'kind': 'agent', 'profile': 'prototype-architect'}]}), now(), now()))
        for name in ('prototype-architect', 'implementer'):
            await self.store.write("INSERT OR IGNORE INTO agent_profiles (name,provider,config_json,source,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                                   (name, 'codex', '{}', 'user', now(), now()))
        await self.service.retire_unused()
        rows = {r['name']: r['deleted_at'] for r in await self.store.rows('SELECT name,deleted_at FROM workflow_defs')}
        self.assertIsNotNone(rows['ui-small'])
        self.assertIsNotNone(rows['prototype'])
        self.assertIsNone(rows['small-change'])
        profiles = {r['name']: r['deleted_at'] for r in await self.store.rows('SELECT name,deleted_at FROM agent_profiles')}
        self.assertIsNotNone(profiles['prototype-architect'])
        self.assertIsNone(profiles['implementer'])
        await self.service.seed_defaults()
        await self.service.reload()
        self.assertNotIn('ui-small', self.orch.workflows)

    async def test_shadow_row_is_adopted_once_with_history(self):
        import json
        await self.store.write("DELETE FROM meta WHERE key='workflow_builtin_graphs_v1'")
        shadow = {'name': 'small-change', 'nodes': [{'id': 'shadow', 'kind': 'human', 'instructions': 'Old graph'}]}
        await self.store.write('UPDATE workflow_defs SET definition_json=?,deleted_at=? WHERE name=?',
                               (json.dumps(shadow), 'deleted', 'small-change'))
        await self.service.adopt_builtin_graphs()
        row = await self.service.get('small-change')
        self.assertEqual(row['version'], 2)
        self.assertEqual(row['definition']['settings']['template'], 'small-change')
        self.assertEqual(len(await self.service.revisions('small-change')), 2)
        await self.service.adopt_builtin_graphs()
        self.assertEqual((await self.service.get('small-change'))['version'], 2)
        await self.service.delete('small-change')
        await self.service.adopt_builtin_graphs()
        with self.assertRaises(LookupError):
            await self.service.get('small-change')

    async def test_unchanged_save_preserves_all_fixed_configuration(self):
        for seed in self.seeds:
            with self.subTest(name=seed['name']):
                before = await self.service.get(seed['name'])
                signature = self.orch.workflows[seed['name']].signature
                after = await self.service.update(seed['name'], before['definition'], before['version'])
                self.assertEqual(after['definition'], before['definition'])
                self.assertEqual(after['fixed_settings'], before['fixed_settings'])
                self.assertEqual(self.orch.workflows[seed['name']].signature, signature)
                self.assertEqual(len(await self.service.revisions(seed['name'])), 2)

    async def test_settings_and_fixed_node_injection_rejected_on_plain_graphs(self):
        definition = {'name': 'custom', 'settings': {}, 'nodes': [{'id': 'ask', 'kind': 'human', 'instructions': 'Go?'}]}
        with self.assertRaises(GraphError):
            await self.service.create(definition)
        stored = await self.service.get('small-change')
        incoming = deepcopy(stored['definition'])
        incoming['nodes'].append({'id': 'extra', 'kind': 'agent'})
        with self.assertRaises(GraphError):
            await self.service.update('small-change', incoming, stored['version'])

    async def test_concurrent_seeding_creates_one_initial_revision(self):
        import asyncio
        await self.store.write('DELETE FROM workflow_def_revisions')
        await self.store.write('DELETE FROM workflow_defs')
        await asyncio.gather(self.service.seed_defaults(), self.service.seed_defaults())
        for seed in self.seeds:
            revisions = await self.service.revisions(seed['name'])
            self.assertEqual([r['version'] for r in revisions], [1])

    async def test_recreated_definition_cannot_replace_historical_progress(self):
        from orchestrator.api.workflow_progress import presentation
        original = self.orch.workflows['small-change']
        await self.service.delete('small-change')
        for new_id in ('new', 'review'):
            with self.subTest(replacement_step=new_id):
                await self.service.create({'name': 'small-change', 'prepare_worktree': False,
                    'nodes': [{'id': new_id, 'label': 'Replacement label', 'kind': 'human', 'instructions': 'Continue?'}]})
                run = {'workflow_name': 'small-change', 'run_id': 'old', 'status': 'paused',
                       'created_at': '2000-01-01T00:00:00+00:00',
                       'state': {'current_step': 'revise', 'checkpoint': {'next_step': 'revise'}}}
                executions = [dict(run_id='old', step_id=step, parent_id=None, agent_id='old-agent',
                                   status='completed', created_at='2000-01-01T00:00:00+00:00')
                              for step in ('implement', 'review', 'revise')]
                # A nested operation and an unrelated run must not become progress rows.
                executions += [dict(executions[0], parent_id='parent', step_id='child'),
                               dict(executions[0], run_id='other', step_id='other')]
                result = await presentation(self.orch, {'kind': 'workflow', 'task_id': 'task', 'status': 'interrupted'},
                                            run, [], executions)
                self.assertEqual([s['step_id'] for s in result['steps']], ['implement', 'review', 'revise'])
                self.assertEqual([s['label'] for s in result['steps']],
                                 [original.get_step(step).name for step in ('implement', 'review', 'revise')])
                self.assertEqual(result['steps'][-1]['status'], 'paused')
                self.assertTrue(result['steps'][-1]['current'])
                self.assertEqual(result['steps'][0]['agent_id'], 'old-agent')
                await self.service.delete('small-change')

    async def test_progress_retains_execution_order_and_appends_compatible_pending_steps(self):
        from orchestrator.api.workflow_progress import presentation
        run = {'workflow_name': 'small-change', 'run_id': 'old', 'status': 'paused',
               'created_at': '2000-01-01T00:00:00+00:00',
               'state': {'current_step': 'validate', 'checkpoint': {'next_step': 'validate'}}}
        executions = [dict(run_id='old', step_id=step, parent_id=None, agent_id=None,
                           status=status, created_at='2000-01-01T00:00:00+00:00')
                      for step, status in [('review', 'completed'), ('revise', 'completed'), ('review', 'failed')]]
        result = await presentation(self.orch, {'kind': 'workflow', 'task_id': 'task', 'status': 'interrupted'},
                                    run, [], executions)
        self.assertEqual([s['step_id'] for s in result['steps'][:2]], ['review', 'revise'])
        self.assertEqual(result['steps'][0]['status'], 'failed')
        self.assertEqual(len(result['steps']), len(self.orch.workflows['small-change'].steps))
        self.assertIn('validate', [s['step_id'] for s in result['steps']])

    async def test_run_started_after_recreation_uses_recreated_labels(self):
        from orchestrator.api.workflow_progress import presentation
        await self.service.delete('small-change')
        await self.service.create({'name': 'small-change', 'prepare_worktree': False,
            'nodes': [{'id': 'review', 'label': 'New review', 'kind': 'human', 'instructions': 'Continue?'}]})
        run = {'workflow_name': 'small-change', 'run_id': 'new-run', 'status': 'paused',
               'created_at': '9999-01-01T00:00:00+00:00',
               'state': {'current_step': 'review', 'checkpoint': {'next_step': 'review'}}}
        execution = dict(run_id='new-run', step_id='review', parent_id=None, agent_id=None,
                         status='completed', created_at=run['created_at'])
        result = await presentation(self.orch, {'kind': 'workflow', 'task_id': 'task', 'status': 'interrupted'},
                                    run, [], [execution])
        self.assertEqual(result['steps'][0]['label'], 'New review')
