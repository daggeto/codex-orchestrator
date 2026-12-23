"""Main Orchestrator — top-level coordinator that ties everything together."""

from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from orchestrator.agents.base import AgentStatus
from orchestrator.agents.registry import AgentRegistry
from orchestrator.config import OrchestratorConfig
from orchestrator.events.bus import EventBus
from orchestrator.hitl import HITLManager
from orchestrator.roles.loader import RoleConfig, load_all_roles
from orchestrator.skills import SkillRegistry, create_default_registry
from orchestrator.state.store import StateStore, WorkItemRecord, WorkItemStatus
from orchestrator.supervision import Supervisor, SupervisorConfig
from orchestrator.workflows.engine import Workflow, WorkflowEngine, WorkflowResult
from orchestrator.workspace import WorkspaceManager

if TYPE_CHECKING:
    from orchestrator.agents.base import Agent, ThreadInfo, TurnResult
    from orchestrator.audit import AuditLog
    from orchestrator.supervision import SupervisionResult

logger = logging.getLogger(__name__)


class Orchestrator:
    """
    Top-level coordinator.

    Manages the full lifecycle: loading roles, starting agents,
    running workflows, handling work items, and exposing an event bus
    for external consumers (CLI, API).

    Includes:
    - Audit: full turn-level logging with tokens, cost, timing, model, interactions
    - Supervision: ensures agents produce deliverables, not noise
    - HITL: approval gates, escalation, and human intervention
    - Skills: composable, reusable agent capabilities
    - Handoff: context transfer between agents
    """

    def __init__(self, config: OrchestratorConfig | None = None):
        self.config = config or OrchestratorConfig()
        self.bus = EventBus()
        self.store = StateStore(self.config.db_path)
        self.registry = AgentRegistry(self.config, self.store, self.bus)
        self.engine = WorkflowEngine(self.registry, self.store, self.bus)
        self.supervisor = Supervisor(bus=self.bus)
        self.hitl = HITLManager(self.bus)
        self.skills = create_default_registry()
        self.workspace = WorkspaceManager(self.config.data_dir / "worktrees")
        # Embedded terminals; workflow steps such as Claude Design start sessions here too.
        from orchestrator.terminals import TerminalManager
        self.terminals = TerminalManager()
        self.audit: "AuditLog | None" = None
        self.roles: dict[str, RoleConfig] = {}
        self.workflows: dict[str, Workflow] = {}
        # Temporary workflows from task plans (workflows/task_plan.py); never listed.
        self.temp_workflows: set[str] = set()
        from orchestrator.workspaces import WorkspaceService
        from orchestrator.tasks import TaskService
        self.workspaces = WorkspaceService(self)
        self.workspace.persistence = self.workspaces
        self.tasks = TaskService(self)
        from orchestrator.missions import MissionService
        self.missions = MissionService(self)
        from orchestrator.interviews import InterviewService
        self.interviews = InterviewService(self)
        from orchestrator.api.feedback import FeedbackService
        self.feedback = FeedbackService(self)
        from orchestrator.attachments import AttachmentService
        self.attachments = AttachmentService(self)
        from orchestrator.profiles import ProfileService
        self.profiles = ProfileService(self)
        from orchestrator.workflow_defs import WorkflowDefService
        self.workflow_defs = WorkflowDefService(self)
        self.registry.attachment_resolver = self.attachments.resolve_for_task
        self.registry.input_handler = self.tasks.request_input
        self.registry.task_service = self.tasks
        self.hitl.task_service = self.tasks
        from orchestrator.archives import ArchiveService
        self.archives = ArchiveService(self)
        self.workspace.archive_service = self.archives
        from orchestrator.merges import MergeService
        self.merges = MergeService(self)
        from orchestrator.recovery import WorkflowRecovery
        self.recovery = WorkflowRecovery(self)
        self.registry.workflow_recovery = self.recovery
        self.workspace.merge_service = self.merges
        self._team_lock = asyncio.Lock()
        self._running = False
        self._shutdown_event = asyncio.Event()

    async def start(self, restore: bool = True) -> None:
        """Initialize store, audit log, load roles, skills, optionally restore agents."""
        from orchestrator import preflight
        preflight.record_start()
        await self.store.init()
        await self.store.register_project(str(self.config.effective_project_dir.resolve()))

        await self.workspaces.reconcile()
        await self.merges.reconcile()
        await self.attachments.start()

        # Init audit log on the same DB connection
        from orchestrator.audit import AuditLog
        self.audit = AuditLog(self.store._db)
        await self.audit.init()
        self._load_roles()
        await self.profiles.sync_seeds(dict(self.roles))
        self._load_skills()
        await self._load_custom_workflows()

        if restore:
            n = await self.registry.restore(self.roles)
            if n:
                logger.info("Restored %d agent(s)", n)

        from orchestrator.fallback import load_cooldowns
        await load_cooldowns(self.store)
        await self.registry.start_health_monitor()
        self._running = True
        await self.recovery.start()
        await self.interviews.start()
        logger.info(
            "Orchestrator started (roles=%d, workflows=%d, agents=%d)",
            len(self.roles), len(self.workflows), len(self.registry.agents),
        )

    async def stop(self) -> None:
        """Graceful shutdown."""
        self._running = False
        self._shutdown_event.set()
        # The restart script waits 30 seconds for the process to exit. A phase that hangs (a
        # cancelled job awaiting something that never ends) once kept the process alive with its
        # port closed, so each phase is bounded and a stuck one is logged with its stack.
        deadline = asyncio.get_running_loop().time() + 25
        for name, phase in (("interviewer", self.interviews.stop), ("recovery", self.recovery.stop), ("tasks", self.tasks.shutdown),
                            ("agents", self.registry.shutdown), ("attachments", self.attachments.stop)):
            await self._bounded_phase(name, phase(), deadline)
        # Don't auto-cleanup worktrees — they have uncommitted work
        # User should explicitly merge or abandon via CLI/API
        await self.store.close()
        logger.info("Orchestrator stopped")

    @staticmethod
    async def _bounded_phase(name: str, work, deadline: float) -> None:
        task = asyncio.ensure_future(work)
        remaining = max(1.0, deadline - asyncio.get_running_loop().time())
        done, _ = await asyncio.wait({task}, timeout=remaining)
        if done:
            if not task.cancelled() and task.exception():
                logger.error("Shutdown: %s failed", name, exc_info=task.exception())
            return
        import io
        stack = io.StringIO()
        task.print_stack(file=stack)
        for other in asyncio.all_tasks():
            if other is not task and other is not asyncio.current_task() and not other.done():
                other.print_stack(limit=8, file=stack)
        logger.error("Shutdown: %s did not finish in %.0f seconds; continuing. Stacks:\n%s",
                     name, remaining, stack.getvalue()[-12000:])
        task.cancel()

    def _load_roles(self):
        # Load from configured roles dir
        roles_dir = self.config.effective_roles_dir
        if roles_dir.exists():
            self.roles.update(load_all_roles(roles_dir))
            logger.info("Loaded %d role(s) from %s", len(self.roles), roles_dir)
        # Also check project-local roles/
        local_roles = self.config.effective_project_dir / "roles"
        if local_roles.exists() and local_roles != roles_dir:
            self.roles.update(load_all_roles(local_roles))

    def _load_skills(self):
        skills_dir = self.config.data_dir / "skills"
        if skills_dir.exists():
            self.skills.load_dir(skills_dir)
        local_skills = self.config.effective_project_dir / "skills"
        if local_skills.exists() and local_skills != skills_dir:
            self.skills.load_dir(local_skills)
        logger.info("Loaded %d skill(s)", len(self.skills.list_all()))

    async def load_workflow_catalog(self):
        """Load stored definitions for offline catalog commands without starting agents."""
        await self.store.init()
        self._load_roles()
        await self._load_custom_workflows()

    async def _load_custom_workflows(self):
        """Seed default graphs, then compile web-built graph workflows stored in the database."""
        await self.workflow_defs.seed_defaults()
        await self.workflow_defs.adopt_builtin_graphs()
        await self.workflow_defs.retire_unused()
        await self.workflow_defs.inherit_profile_fallbacks()
        await self.workflow_defs.adopt_design_file_inputs()
        await self.workflow_defs.adopt_design_folder_inputs()
        await self.workflow_defs.adopt_checks_setup()
        await self.workflow_defs.adopt_fresh_qa_checks()
        await self.workflow_defs.adopt_split_design_system_build()
        await self.workflow_defs.adopt_how_to_run()
        await self.workflow_defs.adopt_approved_brief_skip()
        await self.workflow_defs.adopt_baseline_checks()
        await self.workflow_defs.adopt_lanes()
        await self.workflow_defs.remove_visual_qa()
        await self.workflow_defs.adopt_one_fix_review()
        from orchestrator.workflows.task_plan import restore_temp_workflows
        await restore_temp_workflows(self)

    # ── Agent Management ────────────────────────────────────────────────

    async def spawn_agent(self, role_name: str, agent_id: str | None = None) -> str:
        """Create and start an agent with the given role. Returns agent_id."""
        role = self.roles.get(role_name)
        if not role:
            raise ValueError(f"Unknown role: {role_name}. Available: {list(self.roles.keys())}")
        agent = await self.registry.create_agent(role, agent_id=agent_id)
        await self.registry.start_agent(agent.agent_id)
        return agent.agent_id

    async def spawn_team(self, role_names: list[str] | None = None, task_id=None, configurations=None) -> dict[str, str]:
        """Ensure each requested role has a started agent, reusing saved agents."""
        async with self._team_lock:
            return await self._spawn_team(role_names, task_id, configurations)

    async def _spawn_team(self, role_names, task_id=None, configurations=None):
        if role_names is None:
            role_names = list(self.roles.keys())
        role_names = list(dict.fromkeys(role_names))
        existing = {}
        for name in role_names:
            # Temporary profiles from a task plan exist only in the task's configurations.
            if name not in self.roles and not (configurations and name in configurations):
                raise ValueError(f"Unknown role: {name}. Available: {list(self.roles.keys())}")
            agents = self.registry.get_agents_by_role(name, task_id)
            if agents:
                existing[name] = next(
                    (a for a in agents if a.status in (AgentStatus.RUNNING, AgentStatus.DEGRADED)),
                    agents[0],
                )

        needed = len(role_names) - len(existing)
        available = self.config.max_agents - self.registry.live_count
        if needed > available:
            raise RuntimeError(
                f"Team needs {needed} new agent(s), but only {available} slot(s) "
                f"remain (max_agents={self.config.max_agents}). "
                "Remove unused agents or increase max_agents in the orchestrator config."
            )

        result = {}
        for name in role_names:
            if name in existing:
                agent = existing[name]
                if agent.status not in (AgentStatus.RUNNING, AgentStatus.DEGRADED):
                    await self.registry.start_agent(agent.agent_id)
                aid = agent.agent_id
            else:
                from copy import deepcopy
                role = RoleConfig(**configurations[name]) if configurations else deepcopy(self.roles[name])
                agent = await self.registry.create_agent(role, task_id=task_id)
                await self.registry.start_agent(agent.agent_id)
                aid = agent.agent_id
            result[name] = aid
        return result

    # ── Work Items ──────────────────────────────────────────────────────

    async def create_work_item(
        self,
        title: str,
        description: str = "",
        priority: int = 0,
        tags: list[str] | None = None,
        input_data: dict[str, Any] | None = None,
    ) -> str:
        """Create a new work item. Returns item_id."""
        import uuid
        item = WorkItemRecord(
            item_id=uuid.uuid4().hex[:16],
            title=title,
            description=description,
            priority=priority,
            tags=tags or [],
            input_data=input_data or {},
        )
        await self.store.save_work_item(item)
        await self.bus.publish("work.created", {
            "item_id": item.item_id, "title": title,
        }, source="orchestrator")
        return item.item_id

    async def assign_work(
        self,
        item_id: str,
        role: str,
        message: str | None = None,
        isolate: bool | None = None,
    ) -> str:
        """
        Assign a work item to an agent by role, send message, return response.

        If isolate=True (or auto for write-capable roles), creates a git worktree
        so the agent works on an isolated branch. Read-only roles share the main repo.
        """
        item = await self.store.get_work_item(item_id)
        if not item:
            raise ValueError(f'Work item {item_id} not found')
        from orchestrator.workflows.merge_request import _run
        path = await _run(str(Path(item.input_data.get('cwd') or self.config.effective_project_dir).resolve()),
                          'git', 'rev-parse', '--show-toplevel')
        await self.workspaces.register(path)
        workspace = await self.store.one('SELECT * FROM workspaces WHERE path=?', (path,))
        task = await self.tasks.submit(workspace['workspace_id'], message or item.description or item.title,
            kind='agent', settings={'role': role}, isolation='auto' if isolate is None else 'always' if isolate else 'never',
            idempotency_key='work-item-' + item_id)
        await self.store.write('UPDATE work_items SET task_id=? WHERE item_id=?', (task['task_id'], item_id))
        await self.store.update_work_item_status(item_id, WorkItemStatus.IN_PROGRESS)
        job = self.tasks.running.get(task['task_id'])
        if job:
            await asyncio.shield(job)
        latest = await self.store.task(task['task_id'])
        agents = await self.store.rows('SELECT agent_id FROM agents WHERE task_id=? ORDER BY created_at', (task['task_id'],))
        if agents:
            aid = agents[0]['agent_id']
            threads = await self.store.list_threads(aid)
            item.assigned_agent = aid
            item.assigned_thread = threads[-1].thread_id if threads else None
            await self.store.save_work_item(item)
        outcome = latest.get('last_turn') or {}
        response = outcome.get('full_text', '')
        resolved = await self.store.workspace_record(latest['workspace_id'])
        ok = latest['status'] == 'active' and outcome.get('ok') is True
        await self.store.update_work_item_status(item_id, WorkItemStatus.COMPLETED if ok else WorkItemStatus.FAILED,
            output_data={'response': response, 'files': outcome.get('files_changed', []),
                         'error': outcome.get('error'), 'task_id': task['task_id']}, history_entry={
                'action': 'assigned', 'agent': item.assigned_agent, 'role': role,
                'cwd': resolved['path'], 'worktree_id': resolved['workspace_id'] if resolved['kind'] == 'worktree' else None,
                'worktree_branch': resolved['branch']})
        if ok:
            await self.tasks.complete(task['task_id'])
        return response

    # ── Workflow Execution ──────────────────────────────────────────────

    async def run_workflow(
        self,
        workflow_name: str,
        variables: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> WorkflowResult:
        """Run a named workflow."""
        wf = self.workflows.get(workflow_name)
        if not wf:
            raise ValueError(f"Unknown workflow: {workflow_name}. Available: {list(self.workflows.keys())}")
        from orchestrator.workflows.engine import WorkflowResult
        variables = dict(variables or {})
        cwd = str(Path(variables.get('cwd') or self.config.effective_project_dir).resolve())
        await self.workspaces.register(cwd)
        workspace = await self.store.one('SELECT * FROM workspaces WHERE path=?', (cwd,))
        task = await self.tasks.submit(workspace['workspace_id'], variables.get('task_description') or workflow_name,
                                       settings={'workflow': workflow_name, 'variables': variables}, idempotency_key=run_id)
        job = self.tasks.running.get(task['task_id'])
        if job:
            await asyncio.shield(job)
        run = await self.store.one('SELECT * FROM workflow_runs WHERE task_id=?', (task['task_id'],))
        latest = await self.store.task(task['task_id'])
        return WorkflowResult(run_id=run['run_id'] if run else task['task_id'], success=latest['status']=='completed',
                              outputs=run['state'].get('final_variables', {}) if run else {},
                              error=None if latest['status']=='completed' else latest['phase'])

    # ── Direct Agent Interaction ────────────────────────────────────────

    async def _direct_agent(self, role):
        agents = self.registry.get_agents_by_role(role)
        if agents:
            agent = agents[0]
        else:
            saved = await self.store.one(
                'SELECT agent_id FROM agents WHERE role=? AND task_id IS NULL AND retired_at IS NULL ORDER BY created_at DESC LIMIT 1', (role,))
            if not saved:
                raise RuntimeError(f"No saved agents with role '{role}'; spawn one first")
            agent = await self.registry.materialize(saved['agent_id'])
        return agent

    async def send_to_role(
        self,
        role: str,
        message: str,
        cwd: str | None = None,
        thread_id: str | None = None,
    ) -> str:
        """Send a message to an agent by role. Returns the response text."""
        agent = await self._direct_agent(role)

        return await self._legacy_send(agent, message, cwd, thread_id)

    async def send_to_agent(
        self,
        agent_id: str,
        message: str,
        thread_id: str | None = None,
        cwd: str | None = None,
    ) -> str:
        """Send a message to a specific agent. Returns the response text."""
        agent = await self.registry.materialize(agent_id)
        if getattr(agent, 'task_id', None):
            raise ValueError('Use task messaging for a task-owned agent')
        return await self._legacy_send(agent, message, cwd, thread_id)

    async def _legacy_send(self, agent, message, cwd, thread_id, supervised=False):
        operation = self._legacy_operation(agent, message, thread_id, supervised)
        return await self.tasks.run_legacy(agent, message, operation, cwd=cwd, thread_id=thread_id, supervised=supervised)

    def _legacy_operation(self, agent, message, thread_id, supervised=False):
        async def operation(work_cwd):
            if thread_id:
                info = await agent.resume_thread(thread_id)
                if not await self.store.get_thread(info.thread_id):
                    await self._persist_thread(info)
            else:
                info = await agent.start_thread(cwd=work_cwd)
                await self._persist_thread(info)
            await self.store.participate(agent.task_id, agent.agent_id, info.thread_id)
            await self.store.write("UPDATE tasks SET settings_json=json_set(settings_json,'$.legacy_thread_id',?) WHERE task_id=?",
                                   (info.thread_id, agent.task_id))
            if supervised:
                return await self.supervisor.supervised_send(agent, info.thread_id, message)
            result = await agent.send_message(info.thread_id, message)
            await self.store.record_turn(agent.task_id, result)
            await self._audit_turn(agent, info.thread_id, message, result, cwd=work_cwd)
            return result.full_text
        return operation

    async def _persist_thread(self, info: "ThreadInfo"):
        from orchestrator.state.store import ThreadRecord
        rec = ThreadRecord(
            thread_id=info.thread_id,
            agent_id=info.agent_id,
            cwd=info.cwd,
            model=info.model,
            status=info.status,
        )
        await self.store.save_thread(rec)

    async def _audit_turn(
        self,
        agent: "Agent",
        thread_id: str,
        message: str,
        result: "TurnResult",
        cwd: str | None = None,
        supervision_result: Any | None = None,
        workflow_run_id: str | None = None,
        workflow_step_id: str | None = None,
    ):
        """Record a turn in the audit log."""
        if not self.audit:
            return
        from orchestrator.audit import TurnRecord

        tu = result.token_usage
        rec = TurnRecord(
            agent_id=agent.agent_id,
            role=agent.role.name,
            thread_id=thread_id,
            message=message,
            response=result.full_text,
            duration_ms=tu.get("duration_ms"),
            input_tokens=tu.get("input_tokens"),
            output_tokens=tu.get("output_tokens"),
            cached_tokens=tu.get("cached_tokens"),
            total_tokens=tu.get("total_tokens"),
            model=agent.role.model,
            files_changed=result.files_changed,
            commands_run=result.commands_run,
            error=result.error,
            workflow_run_id=workflow_run_id,
            workflow_step_id=workflow_step_id,
            cwd=cwd,
        )

        if supervision_result:
            rec.supervision_accepted = supervision_result.accepted
            rec.supervision_noise_ratio = supervision_result.noise_ratio
            rec.supervision_issues = supervision_result.issues
            rec.deliverables = [
                {"type": d.dtype.value, "evidence": d.evidence, "verified": d.verified}
                for d in supervision_result.deliverables
            ]

        await self.audit.log_turn(rec)

    # ── Supervised Interaction ──────────────────────────────────────────

    async def supervised_send(
        self,
        role: str,
        message: str,
        cwd: str | None = None,
        thread_id: str | None = None,
    ) -> "SupervisionResult":
        """Send a message with supervision — ensures deliverables, not noise."""
        agent = await self._direct_agent(role)
        return await self._legacy_send(agent, message, cwd, thread_id, supervised=True)

    # ── Skill Execution ─────────────────────────────────────────────────

    async def run_skill(
        self,
        skill_name: str,
        role: str,
        variables: dict[str, Any] | None = None,
        cwd: str | None = None,
        supervised: bool = True,
    ) -> str:
        """Run a skill on an agent with optional supervision."""
        skill = self.skills.get(skill_name)
        if not skill:
            raise ValueError(f"Unknown skill: {skill_name}")
        if skill.roles and role not in skill.roles:
            raise ValueError(f"Skill '{skill_name}' not available for role '{role}'")

        prompt = skill.build_prompt(variables or {})

        if supervised:
            result = await self.supervised_send(role, prompt, cwd=cwd)
            return result.raw_response
        else:
            return await self.send_to_role(role, prompt, cwd=cwd)

    # ── HITL ────────────────────────────────────────────────────────────

    async def request_human_approval(
        self,
        agent_id: str,
        action: str,
        context: str,
        risk_level: str = "medium",
    ) -> bool:
        """Request human approval. Returns True if approved."""
        import uuid
        req = await self.hitl.request_approval(
            request_id=uuid.uuid4().hex[:12],
            agent_id=agent_id,
            role=self.registry.get_agent(agent_id).role.name if self.registry.get_agent(agent_id) else "unknown",
            action=action,
            context=context,
            risk_level=risk_level,
        )
        return req.status.value == "approved"

    # ── Event stream ────────────────────────────────────────────────────

    async def wait_for_shutdown(self):
        """Block until shutdown is requested."""
        await self._shutdown_event.wait()
