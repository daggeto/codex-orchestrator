"""Smoke runs of every seeded graph workflow with scripted agents.

Real pieces: the workflow engine, graph compilation, SQLite state, Git and the
role files in roles/. Fake pieces: agents (agents/fake.py), the person who
answers approvals, the Claude Design launcher and the feedback approval guard,
which needs a saved feedback approval. No provider, network or live service is
used. ``make smoke`` runs this file, and backend restarts run it first.
"""
from __future__ import annotations

import asyncio
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from orchestrator import fallback
from orchestrator.agents.fake import USAGE_LIMIT_ERROR, FakeAgent, FakeReply, FakeTurn
from orchestrator.events.bus import EventBus
from orchestrator.roles.loader import load_all_roles
from orchestrator.state.store import AgentRecord, StateStore
from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
from orchestrator.workflows.engine import WorkflowEngine, continuation_checkpoint
from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
from orchestrator.workflows.feature_graph import FEATURE_GRAPH
from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
from orchestrator.workflows.feedback import FEEDBACK_GRAPH
from orchestrator.workflows import approved_brief
from orchestrator.workflows.graph import WAITING_FOR_HUMAN_PHASE, compile_graph, parse_graph
from orchestrator.workflows.steps import Step, StepResult
from orchestrator.workspace import WorkspaceManager

ROOT = Path(__file__).resolve().parents[1]
ROLES = load_all_roles(ROOT / "roles")
# Blocking review findings must say why, whether the task caused it, and how to fix it.
ANALYZED_FINDING = {"severity": "major", "text": "Missing empty state", "file": "web/src/List.tsx", "line": 12,
                    "cause": "The list renders nothing when items is empty.", "origin": "task",
                    "fix": "Render the shared EmptyState component when items is empty."}
SEEDED = (FEEDBACK_GRAPH, FEATURE_GRAPH, FEATURE_LITE_GRAPH, FEATURE_DESIGNED_GRAPH, DESIGN_SYSTEM_GRAPH)


def git(cwd, *args) -> str:
    identity = ["-c", "user.name=Smoke", "-c", "user.email=smoke@localhost"]
    return subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path: Path, *, commit: bool = True) -> str:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    if commit:
        (path / "README.md").write_text("Smoke repository\n")
        git(path, "add", "README.md")
        git(path, "commit", "-q", "-m", "Initial")
    return str(path.resolve())


class FeedbackGuardStub(Step):
    """Stands in for FeedbackIsolationGuard, which checks a saved feedback approval."""

    async def execute(self, ctx):
        return StepResult(True, output={
            "approved_plan": "Make the empty state friendlier.",
            "feedback_context_path": "(smoke run)", "feedback_screenshot_path": "(no screenshot captured)",
            "feedback_html_path": "(no HTML snapshot captured)", "routing": {},
        })


async def fake_design(step, ctx, results):
    """Stands in for the Claude Design launcher, which starts the Claude desktop app."""
    results[step.step_id] = {"status": "done", "summary": "Fake design.", "findings": [], "artifacts": {},
                             "outputs": {key: f"Fake {key}." for key in step.node.get("outputs") or []},
                             "questions": [], "next": None, "legacy": False}
    visits = dict(ctx.variables.get("_graph_visits") or {})
    visits[step.step_id] = visits.get(step.step_id, 0) + 1
    return StepResult(True, output={"_graph": results, "_graph_visits": visits},
                      next_step=step.table.get("done") or "__end__")


class FakePeople:
    """Answers human nodes: scripted answers by node label, otherwise "approve".

    ``hold`` makes the named node wait until the run is cancelled, like a person
    who has not answered yet when the service restarts."""

    def __init__(self, answers=None, hold=None):
        self.answers = {label: list(values) for label, values in (answers or {}).items()}
        self.hold = hold
        self.asked: list[str] = []
        self.options: dict[str, list] = {}
        self.waiting = asyncio.Event()

    async def request_input(self, task_id, prompt, kind="text", agent_id=None, execution_id=None,
                            options=None, timeout=3600, channel=None):
        label = prompt.split("**")[1].removesuffix(" needs input") if prompt.startswith("**") else ""
        self.asked.append(label)
        self.options[label] = list(options or [])
        if label == self.hold:
            self.waiting.set()
            await asyncio.Event().wait()
        queue = self.answers.get(label) or []
        return queue.pop(0) if queue else "approve"


class Registry:
    def __init__(self, script, people, store=None):
        self.turns: list[FakeTurn] = []
        self.script, self.store = script, store
        self.agents = {name: FakeAgent(f"fake-{name}", role, script, self.turns) for name, role in ROLES.items()}
        self.task_service = people

    async def create_agent(self, role, task_id=None):
        """Fallback roles get a fake agent that shares the script, keyed by node label."""
        agent = FakeAgent(f"fake-{role.name}", role, self.script, self.turns)
        self.agents[role.name] = agent
        if self.store:
            await self.store.save_agent(AgentRecord(agent.agent_id, role.name, "fake", status="running"))
        return agent

    async def start_agent(self, agent_id):
        return None

    def get_agents_by_role(self, role, task_id=None):
        return [self.agents[role]] if role in self.agents else []

    def get_agent(self, agent_id):
        return next((a for a in self.agents.values() if a.agent_id == agent_id), None)


def compile_seed(seed):
    graph, errors = parse_graph(seed)
    assert not errors, errors
    # The feedback seed, or a copy of it (such as an older stored version), runs behind the feedback guard.
    preamble = [FeedbackGuardStub("feedback-isolation", name="Verify feedback isolation")] if seed["name"].startswith(FEEDBACK_GRAPH["name"]) else None
    return graph, compile_graph(graph, ROLES, preamble=preamble)


class GraphSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name).resolve()
        self.store = StateStore(self.tmp / "state.db")
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        design = patch("orchestrator.workflows.claude_design.run_design_node", fake_design)
        design.start()
        self.addCleanup(design.stop)
        # The fake change is tiny, so its review would be skipped; only the skip tests want that.
        skip = patch("orchestrator.workflows.review_skip.skip_reason", return_value=None)
        self.no_skip = skip
        skip.start()
        self.addCleanup(patch.stopall)
        self.count = 0
        # Limit cooldowns are process-wide; no scenario may leak one into the next.
        fallback._cooldowns.clear()
        self.addCleanup(fallback._cooldowns.clear)

    async def start(self, seed, *, script=None, people=None, repo=None):
        """Create a repository and task row, and return a ready engine and run variables."""
        self.count += 1
        repo = repo or make_repo(self.tmp / f"repo-{self.count}")
        task_id = f"task-{self.count}"
        await self.store.write("INSERT INTO repositories VALUES (?,?,?,?,1,'now','now')",
                               (f"repo-{self.count}", "Repo", repo, f"{repo}/.git"))
        await self.store.write("INSERT INTO workspaces VALUES (?,?,'main',?,'main','sha','active','now','now')",
                               (f"ws-{self.count}", f"repo-{self.count}", repo))
        await self.store.write(
            "INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,status,fingerprint,created_at,updated_at) "
            "VALUES (?,?,'Smoke','Add a greeting','workflow',?,'active','','now','now')",
            (task_id, f"ws-{self.count}", json.dumps({"workflow": seed["name"]})))
        self.people = people or FakePeople()
        self.registry = Registry(script or {}, self.people, self.store)
        # Step executions reference their agent, as the live service's registered agents do.
        for agent in self.registry.agents.values():
            await self.store.save_agent(AgentRecord(agent.agent_id, agent.role.name, "fake", status="running"))
        self.engine = WorkflowEngine(self.registry, self.store, EventBus())
        variables = {"task_description": "Add a greeting to the home page", "cwd": repo,
                     "task_id": task_id, "workspace_resolved": True}
        return repo, variables

    async def run_to_end(self, seed, **kwargs):
        graph, workflow = compile_seed(seed)
        repo, variables = await self.start(seed, **kwargs)
        result = await asyncio.wait_for(self.engine.run(workflow, variables), timeout=60)
        self.assertTrue(result.success, f"{seed['name']}: {result.error}")
        return graph, result, repo

    def labels(self, graph, *ids):
        return [graph.node(nid).label or nid for nid in ids]

    async def test_every_seeded_graph_completes(self):
        for seed in SEEDED:
            with self.subTest(workflow=seed["name"]):
                graph, result, repo = await self.run_to_end(seed)
                reached = {turn.label for turn in self.registry.turns}
                agents = [n for n in graph.nodes if n.kind == "agent"]
                # Every agent on the forward path ran; escalation-only nodes may not, and
                # UI-only nodes after implementation are skipped because the fake changes touch no UI files.
                expected = {n.label or n.id for n in agents if n.id != "architect-consult"
                            and not (n.run_if == "ui" and n.id != "ux")}
                self.assertLessEqual(expected - {"UX Advisor"}, reached)
                humans = [n.label or n.id for n in graph.nodes if n.kind == "human"]
                self.assertEqual(humans, [label for label in self.people.asked if label in humans])
                # Writing nodes handed off committed work in the task checkout.
                self.assertTrue(git(repo, "log", "--oneline", "--", "fake-agent"))

    async def test_repository_without_commits(self):
        repo = make_repo(self.tmp / "empty", commit=False)
        graph, result, _ = await self.run_to_end(FEATURE_LITE_GRAPH, repo=repo)
        self.assertEqual("Initial commit", git(repo, "log", "--reverse", "--format=%s").splitlines()[0])

    async def test_worktree_from_repository_without_commits(self):
        repo = make_repo(self.tmp / "empty-worktree", commit=False)
        manager = WorkspaceManager(worktrees_dir=self.tmp / "worktrees")
        worktree = await manager.create_worktree(repo, "agent", task_title="Smoke empty repository")
        self.assertTrue(git(worktree.worktree_path, "rev-parse", "HEAD"))

    async def test_review_and_acceptance_loops_return_to_implementation(self):
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, implement, acceptance = self.labels(graph, "review", "implement", "acceptance")
        script = {review: [FakeReply(status="changes_requested", findings=[ANALYZED_FINDING])]}
        people = FakePeople(answers={acceptance: ["The button label is wrong; please fix it."]})
        graph, result, _ = await self.run_to_end(FEATURE_GRAPH, script=script, people=people)
        implemented = [turn for turn in self.registry.turns if turn.label == implement]
        # Once for the plan, once after review, once after acceptance.
        self.assertEqual(3, len(implemented))
        self.assertEqual(2, people.asked.count(acceptance))

    def capture_graph(self):
        # Seeds no longer capture; tasks started on an older stored graph still can.
        from orchestrator.workflows.capture import insert_capture
        legacy = copy.deepcopy(FEEDBACK_GRAPH)
        legacy["name"] = "feedback-with-capture"
        insert_capture(legacy, "implement", "review")
        graph, _ = compile_seed(legacy)
        implement, review, human = self.labels(graph, "implement", "review", "human-review")
        ui = FakeReply(path="web/src/Greeting.tsx")
        # The capture turn carries no assignment header, so the fake sees it as "unknown".
        missing = FakeReply(text='{"status": "playwright_missing", "reason": "Chromium would not launch."}')
        script = {implement: [ui, ui], "unknown": [missing, missing],
                  review: [FakeReply(status="changes_requested", findings=[{**ANALYZED_FINDING, "text": "Label"}])]}
        return legacy, script, implement, human

    async def test_capture_reports_failed_playwright_setup_once(self):
        legacy, script, implement, human = self.capture_graph()
        failed = (None, "npm is not on the orchestrator's PATH.")
        with patch("orchestrator.workflows.playwright_tools.prepare", return_value=failed) as prepare:
            graph, result, _ = await self.run_to_end(legacy, script=script)
        # The orchestrator could not install its own Playwright, so QA is never asked.
        self.assertEqual(2, prepare.await_count)
        self.assertEqual(0, [turn.label for turn in self.registry.turns].count("unknown"))
        # Each UI change without a Playwright test also gets one request for a test (workflows/ui_tests.py).
        self.assertEqual(4, [turn.label for turn in self.registry.turns].count(implement))
        capture = result.outputs["_graph"]["capture"]["artifacts"]["capture"]
        self.assertEqual("unavailable", capture["status"])
        self.assertIn("Playwright is still not installed", capture["reason"])
        shown = [o for o in self.people.options[human] if o.get("type") == "screenshots"]
        self.assertEqual(["unavailable"], [o["status"] for o in shown])

    async def test_capture_uses_shared_playwright(self):
        legacy, script, _, _ = self.capture_graph()
        ready = (Path("/orch-data/tools/playwright/node_modules/playwright"), "")
        with patch("orchestrator.workflows.playwright_tools.prepare", return_value=ready):
            graph, result, _ = await self.run_to_end(legacy, script=script)
        # With the shared install ready, QA is asked on every visit.
        self.assertEqual(2, [turn.label for turn in self.registry.turns].count("unknown"))

    async def test_seeded_graphs_take_no_screenshots(self):
        # The developer checks screens by hand: no capture step or visual UX review in any seed.
        for seed in (FEATURE_GRAPH, FEATURE_LITE_GRAPH, FEEDBACK_GRAPH):
            kinds = {node.get("kind") for node in seed["nodes"]}
            self.assertNotIn("capture", kinds, seed["name"])
            self.assertNotIn("ux-review", {node["id"] for node in seed["nodes"]}, seed["name"])
        ui = FakeReply(path="web/src/Greeting.tsx")
        graph, _ = compile_seed(FEATURE_LITE_GRAPH)
        implement, = self.labels(graph, "implement")
        await self.run_to_end(FEATURE_LITE_GRAPH, script={implement: [ui]})
        self.assertNotIn("unknown", [turn.label for turn in self.registry.turns])

    async def test_ui_tests_never_stop_a_run(self):
        # The fake repository has no Playwright: the implementer is asked once, then review goes ahead.
        graph, _ = compile_seed(FEATURE_LITE_GRAPH)
        implement, = self.labels(graph, "implement")
        _, result, _ = await self.run_to_end(FEATURE_LITE_GRAPH, script={implement: [FakeReply(path="web/src/Greeting.tsx")]})
        self.assertEqual(2, [turn.label for turn in self.registry.turns].count(implement))
        record = result.outputs["_ui_tests"]
        self.assertEqual("not_run", record["status"])
        self.assertEqual(["web/src/Greeting.tsx"], record["untested"])

    async def test_invalid_reply_is_repaired(self):
        graph, _ = compile_seed(FEATURE_LITE_GRAPH)
        plan, = self.labels(graph, "plan")
        script = {plan: [FakeReply(text="I forgot the result block.")]}
        await self.run_to_end(FEATURE_LITE_GRAPH, script=script)
        self.assertEqual(2, [turn.label for turn in self.registry.turns].count(plan))

    async def test_findings_without_analysis_are_sent_back(self):
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, = self.labels(graph, "review")
        bare = FakeReply(status="changes_requested", findings=[{"severity": "major", "text": "Missing empty state"}])
        analyzed = FakeReply(status="changes_requested", findings=[ANALYZED_FINDING])
        graph, result, _ = await self.run_to_end(FEATURE_GRAPH, script={review: [bare, analyzed]})
        reviews = [turn for turn in self.registry.turns if turn.label == review]
        # The bare finding is sent back once; the analyzed one routes to the implementer, then review approves.
        self.assertEqual(["changes_requested", "changes_requested", "approved"], [turn.status for turn in reviews])
        self.assertEqual("approved", result.outputs["_graph"]["review"]["status"])

    async def test_restart_while_waiting_for_approval_asks_again(self):
        graph, workflow = compile_seed(FEATURE_LITE_GRAPH)
        approval, = self.labels(graph, "plan-approval")
        people = FakePeople(hold=approval)
        repo, variables = await self.start(FEATURE_LITE_GRAPH, people=people)
        run = asyncio.create_task(self.engine.run(workflow, variables, run_id="restart-run"))
        await asyncio.wait_for(people.waiting.wait(), timeout=30)
        run.cancel()  # What a service stop does to a running workflow.
        with self.assertRaises(asyncio.CancelledError):
            await run
        record = await self.store.get_workflow_run("restart-run")
        self.assertEqual(("interrupted", WAITING_FOR_HUMAN_PHASE), (record.status, record.state["phase"]))
        planned = [turn.label for turn in self.registry.turns]

        # Startup recovery resumes the same node; nothing before it reruns.
        people.hold = None
        record.state.update(checkpoint=continuation_checkpoint(workflow, record), phase="accepted", error=None)
        record.status = "accepted"
        await self.store.save_workflow_run(record)
        result = await asyncio.wait_for(self.engine.run(workflow, run_id="restart-run", accepted=True, continuing=True), timeout=60)
        self.assertTrue(result.success, result.error)
        self.assertEqual(2, people.asked.count(approval))
        self.assertEqual(planned, [turn.label for turn in self.registry.turns][:len(planned)])
        self.assertNotIn(self.labels(graph, "plan")[0], [turn.label for turn in self.registry.turns][len(planned):])

    async def test_usage_limit_pauses_then_resumes(self):
        graph, workflow = compile_seed(FEATURE_LITE_GRAPH)
        implement, = self.labels(graph, "implement")
        limited = FakeReply(error=USAGE_LIMIT_ERROR)
        # The primary and its fallback both hit their limits.
        repo, variables = await self.start(FEATURE_LITE_GRAPH, script={implement: [limited, limited]})
        result = await asyncio.wait_for(self.engine.run(workflow, variables, run_id="limit-run"), timeout=60)
        self.assertTrue(result.success, result.error)
        record = await self.store.get_workflow_run("limit-run")
        self.assertEqual(("paused", fallback.USAGE_LIMIT_PAUSE), (record.status, record.state["phase"]))
        pause = record.state["checkpoint"]["variables"]["_usage_pause"]
        self.assertEqual(("implement", "implement"), (pause["step"], record.state["checkpoint"]["next_step"]))
        self.assertTrue(pause["resume_at"])
        self.assertEqual(1, len(result.outputs["_fallbacks"]))

        # At resume_at the service continues the run from the paused step.
        fallback._cooldowns.clear()
        record.state.update(checkpoint=continuation_checkpoint(workflow, record), phase="accepted", error=None)
        record.status = "accepted"
        await self.store.save_workflow_run(record)
        result = await asyncio.wait_for(self.engine.run(workflow, run_id="limit-run", accepted=True, continuing=True), timeout=60)
        self.assertTrue(result.success, result.error)
        self.assertEqual(3, [turn.label for turn in self.registry.turns].count(implement))
        self.assertEqual("completed", (await self.store.get_workflow_run("limit-run")).status)

    async def test_repeated_blocked_result_asks_the_person(self):
        graph, _ = compile_seed(FEATURE_LITE_GRAPH)
        implement, = self.labels(graph, "implement")
        blocked = FakeReply(status="blocked", summary="Needs the PAYMENTS_KEY secret.", edit=False)
        graph, result, _ = await self.run_to_end(FEATURE_LITE_GRAPH, script={implement: [blocked, blocked]})
        # The first blocked goes back to planning; the identical second one asks the person, who says retry.
        self.assertEqual(1, self.people.asked.count(implement))
        self.assertEqual(3, [turn.label for turn in self.registry.turns].count(implement))

    async def test_blocked_checks_prepare_the_environment_once(self):
        graph, _ = compile_seed(FEATURE_GRAPH)
        checks, = self.labels(graph, "checks")
        blocked = FakeReply(status="blocked", summary="pytest is not installed.")
        graph, result, _ = await self.run_to_end(FEATURE_GRAPH, script={checks: [blocked, blocked]})
        labels = [turn.label for turn in self.registry.turns]
        # One implementer setup turn (no assignment header), then the person is asked.
        self.assertEqual(1, labels.count("unknown"))
        self.assertEqual(1, self.people.asked.count(checks))
        self.assertEqual(3, labels.count(checks))
        self.assertIn("checks", result.outputs["_environment_reports"])

    async def test_review_still_requesting_changes_after_one_fix_asks(self):
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, implement = self.labels(graph, "review", "implement")
        same = FakeReply(status="changes_requested", findings=[ANALYZED_FINDING])
        graph, result, _ = await self.run_to_end(FEATURE_GRAPH, script={review: [same, same]})
        # The first result goes back to the implementer; the second asks the person, who approves.
        self.assertEqual(1, self.people.asked.count(review))
        labels = [turn.label for turn in self.registry.turns]
        self.assertEqual((2, 2), (labels.count(review), labels.count(implement)))
        self.assertEqual("approved", result.outputs["_graph"]["review"]["status"])

    async def test_continue_allows_one_more_fix(self):
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, implement = self.labels(graph, "review", "implement")
        same = FakeReply(status="changes_requested", findings=[ANALYZED_FINDING])
        people = FakePeople(answers={review: ["continue", "approve"]})
        await self.run_to_end(FEATURE_GRAPH, script={review: [same, same, same]}, people=people)
        self.assertEqual(2, people.asked.count(review))
        self.assertEqual(3, [turn.label for turn in self.registry.turns].count(implement))

    async def test_small_low_risk_change_skips_review_once(self):
        self.no_skip.stop()
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, acceptance = self.labels(graph, "review", "acceptance")
        people = FakePeople(answers={acceptance: ["Please change the label."]})
        graph, result, _ = await self.run_to_end(FEATURE_GRAPH, people=people)
        # The first version skips review; the version you sent back is reviewed.
        self.assertEqual(1, [turn.label for turn in self.registry.turns].count(review))
        self.assertEqual(["review"], result.outputs["_skipped_reviews"])

    async def test_sensitive_change_is_reviewed(self):
        self.no_skip.stop()
        graph, _ = compile_seed(FEATURE_GRAPH)
        review, implement = self.labels(graph, "review", "implement")
        await self.run_to_end(FEATURE_GRAPH, script={implement: [FakeReply(path="src/auth/login.py")]})
        self.assertEqual(1, [turn.label for turn in self.registry.turns].count(review))

    async def test_missing_screenshots_do_not_block_review(self):
        legacy, script, implement, _ = self.capture_graph()
        graph, _ = compile_seed(legacy)
        review, = self.labels(graph, "review")
        script[review] = [FakeReply(text='```orchestrator-result\n' + json.dumps({
            "status": "blocked", "summary": "No screenshots.", "outputs": {"findings": "none"}, "next": "capture"}) + '\n```')]
        legacy["nodes"] = [{**n, "allowed_statuses": ["approved", "changes_requested", "blocked"]} if n["id"] == "review" else n
                           for n in legacy["nodes"]]
        failed = (None, "npm is not on the orchestrator's PATH.")
        with patch("orchestrator.workflows.playwright_tools.prepare", return_value=failed):
            graph, result, _ = await self.run_to_end(legacy, script=script)
        # The reviewer is told to decide from source in the same visit; nobody is asked and nothing reruns.
        self.assertEqual("approved", result.outputs["_graph"]["review"]["status"])
        # The second implementer turn is the one request for a Playwright test (workflows/ui_tests.py).
        self.assertEqual(2, [turn.label for turn in self.registry.turns].count(implement))
        self.assertNotIn(review, self.people.asked)

    async def test_approved_design_skips_plan_approval(self):
        graph, workflow = compile_seed(FEATURE_DESIGNED_GRAPH)
        plan, approval = self.labels(graph, "plan", "plan-approval")
        folder = self.tmp / "approved-design"
        folder.mkdir()
        (folder / "BRIEF.md").write_text("Approved brief\n")
        brief = approved_brief.record(str(folder), "design-approval")
        repo, variables = await self.start(FEATURE_DESIGNED_GRAPH,
                                           script={plan: [FakeReply(outputs={"design_changes": "none"})]})
        result = await asyncio.wait_for(self.engine.run(workflow, {**variables, "approved_brief": brief}), timeout=60)
        self.assertTrue(result.success, result.error)
        self.assertNotIn(approval, self.people.asked)
        self.assertEqual(["plan-approval"], [a["step"] for a in result.outputs["_auto_approvals"]])


class OrphanedRunTests(unittest.IsolatedAsyncioTestCase):
    """Startup marks runs left "running" by a dead service as interrupted."""

    async def test_dead_owner_runs_are_interrupted(self):
        from orchestrator.recovery import WorkflowRecovery
        from orchestrator.state.store import WorkflowRunRecord
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = StateStore(Path(directory.name) / "state.db")
        await store.init()
        self.addAsyncCleanup(store.close)
        await store.write("INSERT INTO repositories VALUES ('repo','Repo','/repo','/repo/.git',1,'now','now')")
        await store.write("INSERT INTO workspaces VALUES ('ws','repo','main','/repo','main','sha','active','now','now')")
        cases = {"waiting": ("waiting_input", {"waiting_for_human": "acceptance"}, 999999),
                 "working": ("active", {}, 999999),
                 "live": ("active", {}, None)}
        for name, (status, state, pid) in cases.items():
            await store.write(
                "INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,status,fingerprint,created_at,updated_at,owner_pid,owner_started) "
                "VALUES (?,'ws','T','T','workflow','{}',?,'','now','now',?,?)", (name, status, pid, "dead" if pid else None))
            await store.save_workflow_run(WorkflowRunRecord(run_id=name, workflow_name="feature-lite", status="running",
                                                            state={"phase": "executing", **state}))
            await store.write("UPDATE workflow_runs SET task_id=? WHERE run_id=?", (name, name))
        orch = SimpleNamespace(store=store, tasks=SimpleNamespace(running={}, owner_pid=1))
        await WorkflowRecovery(orch)._close_orphaned_runs()
        runs = {name: await store.get_workflow_run(name) for name in cases}
        tasks = {name: (await store.task(name))["status"] for name in cases}
        self.assertEqual(("interrupted", WAITING_FOR_HUMAN_PHASE, "interrupted"),
                         (runs["waiting"].status, runs["waiting"].state["phase"], tasks["waiting"]))
        self.assertEqual(("interrupted", "interrupted"), (runs["working"].status, tasks["working"]))
        # No recorded owner: it may belong to an older live service, so it is left alone.
        self.assertEqual(("running", "active"), (runs["live"].status, tasks["live"]))


if __name__ == "__main__":
    unittest.main()
