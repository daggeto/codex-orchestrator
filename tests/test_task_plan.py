"""Task plans: per-item completion criteria, and the rules for workflows the interviewer builds."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator.roles.loader import RoleConfig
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

    def test_assumptions_reach_every_item_and_open_questions_do_not(self):
        plan = plan_with(workflow_item("backend"), workflow_item("ui"))
        plan["brief"]["assumptions"] = ["RMVPE stays the pitch tracker"]
        plan["brief"]["open_questions"] = ["Which songs form the golden set?"]
        for item in plan["items"]:
            with self.subTest(item=item["id"]):
                prompt, _, _ = submission(plan, item)
                self.assertIn("## Assumptions\n- RMVPE stays the pitch tracker", prompt)
                self.assertNotIn("golden set", prompt)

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



ROLES = {
    "implementer": RoleConfig(name="implementer", backend="codex", sandbox="workspace-write"),
    "feature-reviewer": RoleConfig(name="feature-reviewer", backend="claude", sandbox="read-only"),
    "reviewer": RoleConfig(name="reviewer", backend="codex", sandbox="read-only"),
}


def built(review_profile="feature-reviewer", **extra):
    graph = {"description": "Implement, then one review", "entry": "implement", "max_iterations": 20,
             "nodes": [{"id": "implement", "label": "Implement", "kind": "agent", "profile": "implementer",
                        "effort": "medium", "instructions": "Implement {{task}} in {{cwd}} and commit."},
                       {"id": "review", "label": "Review", "kind": "agent", "profile": review_profile,
                        "instructions": "Review git diff {{task_baseline}}..HEAD in {{cwd}}."}],
             "edges": [{"from": "implement", "to": "review", "relation": "review", "condition": "*", "max_rounds": 1}]}
    return workflow_item("grid", workflow=None, temp_workflow=graph, **extra)


class BuiltWorkflowTests(unittest.IsolatedAsyncioTestCase):
    """The interviewer builds every workflow; saved ones and lanes are refused, and the team rule holds."""

    def orch(self):
        return SimpleNamespace(roles=dict(ROLES), workflows={},
                               workflow_defs=SimpleNamespace(_compiled=set(), list=AsyncMock(return_value={"workflows": []})))

    async def test_built_workflow_is_accepted_with_node_effort_in_chain(self):
        plan, problems = await validate_plan(self.orch(), plan_with(built(roles={"feature-reviewer": {"effort": "low"}})))
        self.assertEqual(problems, [])
        chain = plan["items"][0]["chain"]
        self.assertEqual([(step["id"], step.get("effort")) for step in chain], [("implement", "medium"), ("review", "low")])

    async def test_saved_workflow_and_lanes_are_refused(self):
        item = workflow_item("grid", lanes={"ui": False, "mode": "quick"})
        _, problems = await validate_plan(self.orch(), plan_with(item))
        paths = {problem["path"] for problem in problems}
        self.assertTrue({"items[0].workflow", "items[0].lanes", "items[0].temp_workflow"} <= paths, problems)

    async def test_read_only_codex_profile_breaks_the_team_rule(self):
        _, problems = await validate_plan(self.orch(), plan_with(built(review_profile="reviewer")))
        self.assertEqual(["items[0].temp_workflow.nodes[1].profile"], [p["path"] for p in problems])
        self.assertIn("must run on claude", problems[0]["message"])

    async def test_model_override_must_match_the_provider(self):
        _, problems = await validate_plan(self.orch(), plan_with(built(roles={"implementer": {"model": "claude-opus-5-5"}})))
        self.assertEqual(["items[0].roles.implementer.model"], [p["path"] for p in problems])

    async def test_capture_node_hands_screenshots_to_the_review(self):
        from orchestrator.workflows.capture import DESIGN_COMPARE
        item = built()
        graph = item["temp_workflow"]
        graph["nodes"].insert(1, {"id": "shots", "label": "Screenshots", "kind": "capture",
                                  "instructions": "Stem page at 1440. Design: design/lanes/screens/page-default.html"})
        graph["edges"] += [{"from": "implement", "to": "shots", "relation": "handoff", "condition": "done"},
                           {"from": "shots", "to": "review", "relation": "handoff", "condition": "*"}]
        plan, problems = await validate_plan(self.orch(), plan_with(item))
        self.assertEqual(problems, [])
        nodes = {n["id"]: n for n in plan["items"][0]["temp_workflow"]["nodes"]}
        self.assertIn(DESIGN_COMPARE, nodes["review"]["instructions"])
        self.assertNotIn(DESIGN_COMPARE, nodes["implement"]["instructions"])
        self.assertIn("shots", [entry["id"] for entry in plan["items"][0]["chain"]])

    async def test_capture_node_without_a_handoff_is_refused(self):
        item = built()
        item["temp_workflow"]["nodes"].append({"id": "shots", "kind": "capture", "instructions": "Screens"})
        item["temp_workflow"]["edges"].append({"from": "review", "to": "shots", "relation": "handoff", "condition": "approved"})
        _, problems = await validate_plan(self.orch(), plan_with(item))
        self.assertIn("items[0].temp_workflow.nodes[2]", [p["path"] for p in problems])

    async def test_design_nodes_are_refused(self):
        item = built()
        item["temp_workflow"]["nodes"].append({"id": "draw", "kind": "design", "instructions": "Screens"})
        item["temp_workflow"]["edges"].append({"from": "review", "to": "draw", "relation": "handoff", "condition": "approved"})
        _, problems = await validate_plan(self.orch(), plan_with(item))
        self.assertIn("items[0].temp_workflow.nodes[2].kind", [p["path"] for p in problems])

if __name__ == "__main__":
    unittest.main()
