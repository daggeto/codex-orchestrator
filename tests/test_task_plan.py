"""Per-item completion criteria for mission task prompts."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator.workflows.task_plan import submission, validate_plan


def workflow_item(item_id, **overrides):
    return {"id": item_id, "title": item_id, "kind": "workflow", "prompt": f"Implement {item_id}.",
            "workflow": "small-change", "temp_workflow": None, "temp_profiles": [],
            "lanes": None, "roles": {}, "depends_on": [], **overrides}


def plan_with(*items):
    return {"brief": {"title": "Grid and feedback", "acceptance": [
                "grid.py writes eval/results.csv", "split dialog shows an estimate", "Mission complete"],
                "out_of_scope": ["Do not run the real grid"]},
            "items": list(items)}


class SubmissionTests(unittest.TestCase):
    def test_two_items_use_their_own_criteria(self):
        backend = workflow_item("backend", acceptance=["grid.py writes eval/results.csv"])
        ui = workflow_item("ui", acceptance=["split dialog shows an estimate"])
        plan = plan_with(backend, ui)
        for item, sibling in ((backend, ui), (ui, backend)):
            with self.subTest(item=item["id"]):
                prompt, kind, settings = submission(plan, item)
                self.assertIn("## Done when\n- " + item["acceptance"][0], prompt)
                self.assertNotIn(sibling["acceptance"][0], prompt)
                self.assertNotIn("Mission complete", prompt)
                self.assertEqual(kind, "workflow")
                self.assertEqual(settings, {"plan": {"title": plan["brief"]["title"], "item": item["id"]},
                                            "variables": {}, "workflow": "small-change"})

    def test_single_item_falls_back_to_brief(self):
        for acceptance in (None, []):
            for with_human in (False, True):
                with self.subTest(acceptance=acceptance, with_human=with_human):
                    item = workflow_item("backend")
                    if acceptance is not None:
                        item["acceptance"] = acceptance
                    plan = plan_with(item)
                    if with_human:
                        plan["items"].append({"id": "manual", "kind": "human", "prompt": "Check output"})
                    prompt, _, _ = submission(plan, item)
                    expected = "## Done when\n" + "\n".join(f"- {line}" for line in plan["brief"]["acceptance"])
                    self.assertIn(expected, prompt)

    def test_legacy_multi_item_gets_no_inherited_criteria(self):
        plan = plan_with(workflow_item("backend"), workflow_item("ui"))
        for item in plan["items"]:
            with self.subTest(item=item["id"]):
                self.assertNotIn("acceptance", item)
                prompt, _, _ = submission(plan, item)
                self.assertNotIn("## Done when", prompt)
                for criterion in plan["brief"]["acceptance"]:
                    self.assertNotIn(criterion, prompt)

    def test_out_of_scope_on_every_item(self):
        plans = [plan_with(workflow_item("backend", acceptance=["Backend check"]),
                           workflow_item("ui", acceptance=["UI check"])),
                 plan_with(workflow_item("backend")),
                 plan_with(workflow_item("backend"), workflow_item("ui"))]
        for plan in plans:
            for item in plan["items"]:
                with self.subTest(items=len(plan["items"]), item=item["id"]):
                    prompt, _, _ = submission(plan, item)
                    self.assertIn("## Out of scope\n- Do not run the real grid", prompt)


class ValidatePlanTests(unittest.IsolatedAsyncioTestCase):
    async def test_validate_plan_keeps_item_acceptance(self):
        orch = SimpleNamespace(workflow_defs=SimpleNamespace(list=AsyncMock(return_value={"workflows": []})),
                               workflows={}, roles={})
        items = [{"id": "normalized", "kind": "human", "prompt": "Check output",
                  "acceptance": ["  Observable check  ", "", "  ", None, 42, "Second check"]},
                 {"id": "missing", "kind": "human", "prompt": "Check output"},
                 {"id": "invalid", "kind": "human", "prompt": "Check output", "acceptance": "Not a list"}]
        plan, problems = await validate_plan(orch, plan_with(*items))
        self.assertEqual(problems, [])
        self.assertEqual([item["acceptance"] for item in plan["items"]],
                         [["Observable check", "Second check"], [], []])


if __name__ == "__main__":
    unittest.main()
