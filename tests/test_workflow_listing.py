import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from builtin_graph_fixtures import migrated_workflows
from orchestrator.api.server import create_app
from orchestrator.events.bus import EventBus
from orchestrator.state.store import StateStore
from orchestrator.workflows.builtins import WORKFLOW_GROUPS
from orchestrator.workflows.engine import Workflow


class WorkflowListingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = StateStore(Path(self.tmp.name) / 'test.db')
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        self.workflows = {
            **migrated_workflows(),
            **{name: Workflow(name=name) for name in WORKFLOW_GROUPS if name not in migrated_workflows()},
            'custom-flow': Workflow(name='custom-flow'),
            'custom-group': Workflow(name='custom-group', group='My group'),
        }
        orch = SimpleNamespace(store=self.store, workflows=self.workflows, bus=EventBus())
        self.client = TestClient(TestServer(create_app(orch)))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()

    async def test_listing_exposes_metadata_without_hiding_internal_workflows(self):
        response = await self.client.get('/api/workflows')
        self.assertEqual(response.status, 200)
        listed = (await response.json())['workflows']
        self.assertEqual([item['name'] for item in listed], list(self.workflows))
        by_name = {item['name']: item for item in listed}
        self.assertIs(migrated_workflows()['feedback-analysis'].internal, True)
        self.assertIs(by_name['feedback-analysis']['internal'], True)
        self.assertEqual(self.workflows['feature'].group, '')
        for name, group in WORKFLOW_GROUPS.items():
            self.assertEqual(by_name[name]['group'], group)
        self.assertEqual(by_name['custom-flow']['group'], '')
        self.assertIs(by_name['custom-flow']['internal'], False)
        self.assertEqual(by_name['custom-group']['group'], 'My group')
        for item in listed:
            self.assertIsInstance(item['internal'], bool)
            self.assertIsInstance(item['group'], str)
            workflow = self.workflows[item['name']]
            self.assertEqual({key: value for key, value in item.items() if key not in {'internal', 'group'}}, {
                'name': workflow.name, 'description': workflow.description,
                'steps': [step.step_id for step in workflow.steps],
                'required_roles': workflow.required_roles,
                'publication_policy': workflow.publication_policy,
                'design_input': workflow.design_input,
                'design_stage': workflow.design_stage,
            })
