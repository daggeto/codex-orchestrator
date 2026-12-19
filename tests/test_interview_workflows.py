"""Workflows the interviewer built: recorded on start, voted good or bad, fed back as examples."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from orchestrator import interview_workflows
from orchestrator.state.store import StateStore

GRAPH = {"entry": "implement",
         "nodes": [{"id": "implement", "kind": "agent", "profile": "implementer", "effort": "medium", "instructions": "Do it"},
                   {"id": "review", "kind": "agent", "profile": "feature-reviewer", "instructions": "Review it"}],
         "edges": [{"from": "implement", "to": "review", "relation": "review", "condition": "*", "max_rounds": 1}]}
PLAN = {"brief": {"title": "Stems Phase 4"}, "rationale": "Spec is written, so no plan node."}
ITEM = {"id": "grid", "title": "Eval grid runner", "prompt": "Build grid.py", "temp_workflow": GRAPH,
        "temp_profiles": [], "roles": {"feature-reviewer": {"effort": "low"}},
        "chain": [{"id": "implement", "label": "implement", "kind": "agent"}]}


class InterviewWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = StateStore(Path(self.directory.name) / "state.db")
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        self.orch = SimpleNamespace(store=self.store)
        await self.store.write("INSERT INTO repositories VALUES ('r','Repo','/repo','/repo/.git',1,'now','now')")
        await self.store.write("INSERT INTO workspaces VALUES ('w','r','main','/repo','main','sha','active','now','now')")
        await self.store.write(
            "INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,status,fingerprint,created_at,updated_at) "
            "VALUES ('t1','w','Grid','Build grid.py','workflow',?,'completed','','now','now')",
            (json.dumps({"workflow": "temp-abc123"}),))

    async def test_record_vote_and_examples(self):
        await interview_workflows.record(self.orch, PLAN, ITEM, {"task_id": "t1"})
        await interview_workflows.record(self.orch, PLAN, ITEM, {"task_id": "t1"})  # the same graph again is one entry
        rows = await interview_workflows.list_all(self.orch)
        self.assertEqual(["temp-abc123"], [row["workflow_name"] for row in rows])
        self.assertEqual(["t1"], [task["task_id"] for task in rows[0]["tasks"]])
        self.assertEqual("", await interview_workflows.examples(self.orch))

        voted = await interview_workflows.vote(self.orch, "temp-abc123", "good", "  Fast and enough  ")
        self.assertEqual(("good", "Fast and enough"), (voted["vote"], voted["vote_note"]))
        text = await interview_workflows.examples(self.orch)
        self.assertIn("Good examples", text)
        self.assertIn("Fast and enough", text)
        self.assertIn("review (agent, feature-reviewer, effort low)", text)
        self.assertIn("implement -review/*-> review", text)

        cleared = await interview_workflows.vote(self.orch, "temp-abc123", None)
        self.assertIsNone(cleared["vote"])

    async def test_chat_items_and_bad_input_are_not_recorded(self):
        await interview_workflows.record(self.orch, PLAN, {**ITEM, "temp_workflow": None}, {"task_id": "t1"})
        self.assertEqual([], await interview_workflows.list_all(self.orch))
        with self.assertRaises(LookupError):
            await interview_workflows.vote(self.orch, "temp-missing", "bad")
        with self.assertRaises(ValueError):
            await interview_workflows.vote(self.orch, "temp-abc123", "maybe")


if __name__ == "__main__":
    unittest.main()
