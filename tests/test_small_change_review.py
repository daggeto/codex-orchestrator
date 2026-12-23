"""small-change: skipping a small review, one fix, then asking the person."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator.state.store import StateStore
from orchestrator.workflow_defs import WorkflowDefService
from orchestrator.workflows.builtins import small_change_workflow
from orchestrator.workflows.small_change import SmallChangeRevisionGate, SmallChangeSummary


def context(answer=None, **variables):
    service = SimpleNamespace(request_input=AsyncMock(return_value=answer))
    return SimpleNamespace(variables={"task_id": "t", "review_text": "Broken label", **variables},
                           persist=AsyncMock(), registry=SimpleNamespace(task_service=service))


class RevisionGateTests(unittest.IsolatedAsyncioTestCase):
    async def gate(self, ctx):
        return await SmallChangeRevisionGate("revision-gate").execute(ctx)

    async def test_first_findings_get_one_fix_without_asking(self):
        ctx = context(source_revision_count=0)
        result = await self.gate(ctx)
        self.assertEqual(("revise", 1), (result.next_step, result.output["source_revision_count"]))
        ctx.registry.task_service.request_input.assert_not_awaited()

    async def test_second_findings_ask(self):
        result = await self.gate(context("Use the short label", source_revision_count=1))
        self.assertEqual("revise", result.next_step)
        self.assertIn("Use the short label", result.output["review_text"])
        result = await self.gate(context("approve", source_revision_count=1))
        self.assertEqual(("validate", "approved"), (result.next_step, result.output["review_decision"]))
        result = await self.gate(context("stop", source_revision_count=1))
        self.assertFalse(result.success)
        self.assertIn("Broken label", result.error)


class SkipTests(unittest.IsolatedAsyncioTestCase):
    async def review(self, step="review", **variables):
        workflow = small_change_workflow()
        ctx = context(**{**workflow.initial_variables, "task_commit": "head", **variables})
        with patch("orchestrator.workflows.review_skip.skip_reason", AsyncMock(return_value="small, low-risk change")), \
                patch("orchestrator.workflows.steps.task_snapshot", AsyncMock(return_value="head")):
            return await workflow.get_step(step)._skip_small_change(ctx)

    async def test_skip_is_recorded_as_a_skip(self):
        result = await self.review()
        self.assertEqual(("validate", "approved", "head"),
                         (result.next_step, result.output["review_decision"], result.output["review_commit"]))
        summary = await SmallChangeSummary("done").execute(context(implementation="Done", **{
            k: v for k, v in result.output.items() if k != "review_text"} | {"review_text": result.output["review_text"]}))
        self.assertIn("No agent reviewed this change", summary.output["summary"])
        self.assertNotIn("Source review approved", summary.output["summary"])

    async def test_work_that_comes_back_is_reviewed(self):
        self.assertIsNone(await self.review(review_text="Broken label"))
        self.assertIsNone(await self.review("verify", source_revision_count=1))


class FailingUiTests(unittest.IsolatedAsyncioTestCase):
    async def test_failing_ui_tests_are_always_reviewed(self):
        from orchestrator.workflows import review_skip, ui_tests
        variables = {"cwd": "/repo", "task_baseline": "base"}
        with patch.object(review_skip, "judge", return_value="small"), \
                patch("orchestrator.workflows.merge_request._run", AsyncMock(return_value="")):
            self.assertEqual("small", await review_skip.skip_reason(variables, "review"))
            for status, reason in (("passed", "small"), ("failed", None)):
                self.assertEqual(reason, await review_skip.skip_reason({**variables, ui_tests.RECORD: {"status": status}}, "review"))


class StoredDefinitionTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_limit_wording_is_updated_once(self):
        with tempfile.TemporaryDirectory() as folder:
            store = StateStore(Path(folder) / "state.db")
            await store.init()
            self.addAsyncCleanup(store.close)
            from orchestrator.roles.loader import load_all_roles
            orch = SimpleNamespace(store=store, workflows={}, temp_workflows=set(),
                                   roles=load_all_roles(Path(__file__).resolve().parents[1] / "roles"))
            service = WorkflowDefService(orch)
            await service.seed_defaults()
            row = await store.one("SELECT * FROM workflow_defs WHERE name='small-change'")
            old = json.dumps(row["definition"]).replace("{source_revision_count} (0 is", "{source_revision_count} of 10 (0 is")
            await store.write("UPDATE workflow_defs SET definition_json=? WHERE name='small-change'", (old,))
            await service.adopt_one_fix_review()
            await service.adopt_one_fix_review()
            stored = await service.get("small-change")
            self.assertEqual(2, stored["version"])
            self.assertNotIn("of 10 (0 is", json.dumps(stored["definition"]))
            self.assertIn("small-change", orch.workflows)


if __name__ == "__main__":
    unittest.main()
