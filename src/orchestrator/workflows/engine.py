"""Workflow execution engine."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
import contextvars
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from orchestrator.agents.base import Agent
from orchestrator.agents.registry import AgentRegistry
from orchestrator.events.bus import EventBus
from orchestrator.state.store import StateStore, WorkflowRunRecord
from orchestrator.workflows.steps import Step, StepResult

logger = logging.getLogger(__name__)
_execution = contextvars.ContextVar("step_execution", default=None)


@dataclass
class WorkflowContext:
    """Shared context passed to every step in a workflow."""

    run_id: str
    registry: AgentRegistry
    store: StateStore
    bus: EventBus
    variables: dict[str, Any] = field(default_factory=dict)
    _threads: dict[str, str] = field(default_factory=dict)  # "role:backend:step_id" -> thread_id
    _attached: set[str] = field(default_factory=set)
    _persist_revision: str | None = None
    _persist_generation: str | None = None

    async def persist(self):
        record = await self.store.get_workflow_run(self.run_id)
        if record and record.state.get("checkpoint"):
            record.state["checkpoint"].update(variables=self.variables, threads=self._threads)
            await self.save_owned_run(record)

    async def save_owned_run(self, record):
        """Compare-and-save prevents late evidence overwriting cancellation or a newer run state."""
        if not self.variables.get("_ux_policy_version"):
            await self.store.save_workflow_run(record)
            return
        timestamp = datetime.now(timezone.utc).isoformat()
        async with self.store.transaction() as db:
            # Check the execution and every parent inside the same write transaction.
            # A newer root operation also supersedes children with different step IDs.
            eid = _execution.get() or self.variables.get('_last_execution')
            while eid:
                cursor = await db.execute('SELECT rowid AS sequence,* FROM step_executions WHERE execution_id=?', (eid,))
                execution = await cursor.fetchone()
                if (not execution or execution['run_id'] != self.run_id
                        or execution['task_id'] != self.variables.get('task_id')):
                    raise ValueError('Workflow execution ownership changed before persistence')
                cursor = await db.execute(
                    'SELECT execution_id FROM step_executions WHERE run_id=? AND parent_id IS ? '
                    'AND (? IS NULL OR step_id=?) ORDER BY rowid DESC LIMIT 1',
                    (self.run_id, execution['parent_id'], execution['parent_id'], execution['step_id']))
                latest = await cursor.fetchone()
                if not latest or latest['execution_id'] != eid:
                    raise ValueError('Newer workflow execution superseded this persistence operation')
                if _execution.get() and execution['status'] != 'active':
                    raise ValueError('Terminal execution cannot promote UX evidence')
                eid = execution['parent_id']
            cursor = await db.execute(
                "UPDATE workflow_runs SET status=?,config_json=?,state_json=?,updated_at=?,completed_at=? "
                "WHERE run_id=? AND updated_at=? AND status IN ('running','accepted') "
                "AND json_extract(state_json, '$._operation_generation') IS ? "
                "AND NOT EXISTS (SELECT 1 FROM tasks WHERE task_id=? AND "
                "(archived_at IS NOT NULL OR status IN ('cancelled','stopped','archived')))",
                (record.status, json.dumps(record.config), json.dumps(record.state), timestamp,
                 record.completed_at, self.run_id, self._persist_revision,
                 self._persist_generation, self.variables.get("task_id")))
            if cursor.rowcount != 1:
                raise ValueError("Workflow ownership changed; late UX output cannot replace saved evidence")
        record.updated_at = timestamp
        self._persist_revision = timestamp
        self._persist_generation = record.state.get('_operation_generation')

    async def acquire_thread(self, agent, step_id, cwd=None, model=None, fresh=False, thread_config=None):
        # thread_config: backend config overrides for a newly started thread only (Codex).
        # Role identity survives replacement of a stopped backend process.
        key = f"{agent.role.name}:{agent.role.backend}:{step_id}"
        if fresh:
            # One conversation per step attempt: earlier rounds' tool output
            # would otherwise be resent on every later model call. Step
            # messages carry the saved plan and prior results.
            self._threads.pop(key, None)
            self._attached.discard(key)
        thread = self._threads.get(key)
        if thread and key not in self._attached:
            from orchestrator.providers import get_provider
            if not get_provider(agent.role.backend).capabilities.resume_threads and agent._get_thread(thread) is None:
                # The saved conversation died with its process. Step messages carry
                # the assignment and prior step results, so a fresh thread can
                # continue from the checkpoint without rerunning completed steps.
                logger.warning("Workflow %s: %s cannot resume thread %s for %s; starting a fresh conversation",
                               self.run_id, agent.role.backend, thread, step_id)
                info = await agent.start_thread(cwd=cwd, model=model)
                self.variables.setdefault("_replaced_threads", []).append(
                    {"step": step_id, "role": agent.role.name, "previous": thread, "current": info.thread_id})
                thread = info.thread_id
                self._threads[key] = thread
            else:
                info = await agent.resume_thread(thread)
                info.cwd = cwd
        elif not thread:
            import inspect
            accepts = 'config' in inspect.signature(agent.start_thread).parameters
            extra = {'config': thread_config} if thread_config and accepts else {}
            info = await agent.start_thread(cwd=cwd, model=model, **extra)
            thread = info.thread_id
            self._threads[key] = thread
        self._attached.add(key)
        await self.persist()
        return thread

    def get_agent_for_role(self, role_name: str) -> Agent | None:
        agents = self.registry.get_agents_by_role(role_name, self.variables.get("task_id"))
        running = [a for a in agents if a.status.value == "running"]
        return running[0] if running else None

    def get_or_create_thread(self, agent: Agent, step_id: str) -> str | None:
        key = f"{agent.role.name}:{agent.role.backend}:{step_id}"
        return self._threads.get(key)

    def set_thread(self, agent: Agent, step_id: str, thread_id: str):
        key = f"{agent.role.name}:{agent.role.backend}:{step_id}"
        self._threads[key] = thread_id

    async def execute_step(self, step):
        from orchestrator.state.models import now
        eid = uuid.uuid4().hex
        parent = _execution.get()
        attempts = await self.store.one('SELECT COUNT(*) AS count FROM step_executions WHERE run_id=? AND step_id=?', (self.run_id, step.step_id))
        task_id = self.variables.get('task_id')
        agent = self.get_agent_for_role(step.role) if getattr(step, 'role', None) else None
        dependencies = [self.variables['_last_execution']] if not parent and self.variables.get('_last_execution') else []
        await self.store.write('INSERT INTO step_executions (execution_id,task_id,run_id,step_id,attempt,parent_id,dependencies_json,agent_id,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                               (eid, task_id, self.run_id, step.step_id, attempts['count']+1, parent, json.dumps(dependencies), agent.agent_id if agent else None, 'active', now(), now()))
        if task_id:
            await self.store.task_status(task_id, 'active', step.name + (' running' if agent else ''),
                                         expected=('active', 'queued') if self.variables.get('_ux_policy_version') else None)
        token = _execution.set(eid)
        result = None
        try:
            if self.variables.get('_ux_policy_version'):
                await self.ensure_execution_owner(eid)
            result = await step.execute(self)
            if self.variables.get('_ux_policy_version'):
                await self.ensure_execution_owner(eid)
            await self.store.write('UPDATE step_executions SET status=?,output_json=?,updated_at=? WHERE execution_id=?',
                                   ('completed' if result.success else 'failed', json.dumps({'output': result.output, 'error': result.error, 'next_step': result.next_step}), now(), eid))
            return result
        except BaseException as exc:
            state = self.variables.get('ux_contract')
            if isinstance(state, dict) and state.get('active_execution') == eid:
                for artifact in state.get('artifacts', []):
                    if artifact['execution_id'] == eid and artifact['outcome'] in {'assessing', 'planning'}:
                        artifact.update(outcome='blocked', missing_requirements=['Execution interrupted; explicitly retry assessment'])
            await self.store.write('UPDATE step_executions SET status=?,output_json=?,updated_at=? WHERE execution_id=?',
                                   ('interrupted' if isinstance(exc, asyncio.CancelledError) else 'failed', json.dumps({
                                       'error': str(exc), 'unpromoted_output': result.output if result else {},
                                       'ux_attempts': [a for a in (state or {}).get('artifacts', []) if a['execution_id'] == eid]}), now(), eid))
            raise
        finally:
            _execution.reset(token)
            if not parent:
                self.variables['_last_execution'] = eid

    async def ensure_execution_owner(self, eid):
        """A cancelled/archived or superseded execution may never promote evidence."""
        row = await self.store.one('SELECT status,task_id,run_id,step_id,parent_id FROM step_executions WHERE execution_id=?', (eid,))
        if not row or row['status'] != 'active' or row['run_id'] != self.run_id or row['task_id'] != self.variables.get('task_id'):
            raise ValueError('Stale workflow execution; output retained only in history')
        latest = await self.store.one(
            'SELECT execution_id FROM step_executions WHERE run_id=? AND step_id=? AND parent_id IS ? ORDER BY attempt DESC LIMIT 1',
            (self.run_id, row['step_id'], row['parent_id']))
        if not latest or latest['execution_id'] != eid:
            raise ValueError('A newer execution superseded this attempt')
        record = await self.store.get_workflow_run(self.run_id)
        if not record or record.status != 'running':
            raise ValueError('Workflow no longer owns the active execution')
        if self.variables.get('task_id'):
            task = await self.store.task(self.variables['task_id'])
            if not task or task['archived_at'] or task['status'] in {'cancelled', 'stopped', 'archived'}:
                raise ValueError('Task was cancelled or archived; UX evidence cannot advance')

    async def persist_step_thread(self, agent, thread_id):
        from orchestrator.state.store import ThreadRecord
        info = agent._get_thread(thread_id)
        await self.store.save_thread(ThreadRecord(thread_id=thread_id, agent_id=agent.agent_id,
                                                 cwd=info.cwd if info else None, model=agent.role.model))
        await self.store.write('UPDATE threads SET task_id=?,step_execution_id=? WHERE thread_id=?',
                               (self.variables.get('task_id'), _execution.get(), thread_id))
        await self.store.write('UPDATE step_executions SET thread_id=? WHERE execution_id=?', (thread_id, _execution.get()))


@dataclass
class Workflow:
    """A named, ordered sequence of steps with optional branching."""

    name: str
    description: str = ""
    steps: list[Step] = field(default_factory=list)
    initial_variables: dict[str, Any] = field(default_factory=dict)
    max_iterations: int = 20  # initial step budget; extensions require approval

    publication_policy: str = "none"
    review_policy: str | None = None
    ux_policy_version: int = 0
    role_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Profiles of nodes that read the task's design folder ({{design_file}}).
    design_roles: list[str] = field(default_factory=list)
    # A Claude Design step creates the design folder; the task names a prepared brief folder.
    design_stage: bool = False
    internal: bool = False
    group: str = ""

    @property
    def design_input(self) -> bool:
        return bool(self.design_roles)

    @property
    def required_roles(self) -> list[str]:
        """Collect roles from assignments, reviews, and nested steps."""
        roles: list[str] = []
        from orchestrator.workflows.plan_approval import PlanApprovalStep
        for index, step in enumerate(self.steps):
            if isinstance(step, PlanApprovalStep):
                earlier = {s.step_id for s in self.steps[:index]}
                if not step.sources or not set(step.targets).issubset(earlier) or step.next_step not in {s.step_id for s in self.steps[index + 1:]}:
                    raise ValueError('Invalid plan approval sources or routing targets')

        def collect(steps):
            for step in steps:
                role = getattr(step, "role", None) or getattr(step, "author_role", None)
                if role and role not in roles:
                    roles.append(role)
                collect(getattr(step, "sub_steps", []))

        collect(self.steps)
        return roles

    def add_step(self, step: Step) -> Workflow:
        self.steps.append(step)
        return self

    def get_step(self, step_id: str) -> Step | None:
        for s in self.steps:
            if s.step_id == step_id:
                return s
        return None

    @property
    def signature(self) -> str:
        def describe(value):
            if isinstance(value, Step):
                # New optional handoff/report behavior must not invalidate saved
                # checkpoints for workflows whose routing has not changed.
                options = {k: v for k, v in vars(value).items()
                           if not ((k == "next_step" and v is None)
                                   or (k in {"stable_snapshot", "advisory"} and v is False))}
                return {"type": type(value).__name__, "options": describe(options)}
            if isinstance(value, dict):
                return {k: describe(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [describe(v) for v in value]
            return value
        definition = describe(self.steps)
        if self.role_overrides:
            definition = {"steps": definition, "role_overrides": self.role_overrides}
        return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()


SCOPE_STOP_REASON = 'exceeds the selected workflow'


def scope_stop(variables):
    """Saved variables hold a scope stop, which normally needs a workflow choice."""
    return bool(variables.get('scope_suggestions') or variables.get('scope_suggestions_error')
                or 'SCOPE_ESCALATION' in str(variables.get('feedback_plan', ''))
                or SCOPE_STOP_REASON in str(variables.get('checkpoint_reason', '')))


def without_scope_stop(variables):
    """Drop the saved split so the stopped step runs again in this workflow."""
    cleaned = {key: value for key, value in variables.items() if key not in {'scope_suggestions', 'scope_suggestions_error'}}
    if 'SCOPE_ESCALATION' in str(cleaned.get('feedback_plan', '')):
        cleaned.pop('feedback_plan')
    if SCOPE_STOP_REASON in str(cleaned.get('checkpoint_reason', '')):
        cleaned.pop('checkpoint_reason')
    return cleaned


def restartable_steps(workflow):
    """Steps a person may choose to resume from. Worktree preparation never reruns."""
    return [step for step in workflow.steps if not step.step_id.startswith('prepare')]


def continuation_checkpoint(workflow, record, rerun_scope=False, from_step=None):
    """Validate saved progress against the current workflow, allowing definition changes.

    A scope stop needs a workflow choice. rerun_scope means the person chose to keep this
    workflow and retry the stopped step, so the saved split is discarded.

    from_step resumes at a step the person picked instead of the saved one. The newest
    saved outputs, agent conversations and worktree are kept; only the boundary moves.
    An accepted choice is stored as ``restart_from`` so the engine applies it again.
    """
    checkpoint = record.state.get("checkpoint")
    if checkpoint is None:
        # Old failed runs persisted outputs after each step, but not threads.
        # Interrupted old runs have no authoritative last successful boundary.
        step = record.state.get("current_step")
        saved = record.state.get("final_variables") or record.state.get("variables")
        if (record.status != "failed" or not step or not isinstance(saved, dict)
                or not str(record.state.get("error", "")).startswith(f"Step {step} failed:")):
            raise ValueError("This older run has no reliable checkpoint; restart it instead")
        if step.startswith("prepare"):
            raise ValueError("This older run stopped during preparation; inspect its files and restart")
        checkpoint = {"next_step": step, "variables": saved, "threads": {},
                      "iteration": max(0, record.state.get("iteration", 1) - 1)}
    saved_scope = checkpoint.get('variables', {})
    if isinstance(saved_scope, dict) and scope_stop(saved_scope):
        if not rerun_scope:
            raise ValueError('This scope checkpoint requires a workflow choice. Review recovery options on the task dashboard.')
        checkpoint = {**checkpoint, 'variables': without_scope_stop(saved_scope)}
    checkpoint = dict(checkpoint)
    if not isinstance(checkpoint.get("variables"), dict):
        raise ValueError("The saved checkpoint has no workflow variables")
    policy_changed = workflow.review_policy and record.config.get("review_policy") != workflow.review_policy
    if policy_changed and checkpoint.get("review_policy") != workflow.review_policy:
        # The reviewer-only transition preserves implementation progress, but
        # approval from an older protocol cannot authorize completion/publication.
        if record.config.get("review_policy") is not None or workflow.review_policy != "reviewer-v1":
            raise ValueError("No checkpoint migration is available for these review rules")
        review = next((s for s in workflow.steps if getattr(s, "role", None) == "reviewer"
                       and hasattr(s, "review_template") and not getattr(s, "advisory", False)), None)
        if review is None:
            raise ValueError("The current workflow has no reviewer step for saved work")
        saved_step = workflow.get_step(checkpoint.get("next_step"))
        if saved_step is None and checkpoint.get("next_step") not in {
            "review-gate", "ux-review", "ux-review-gate", "re-review-gate", "repeat-reviews", "__end__",
        }:
            raise ValueError(f"The saved step {checkpoint.get('next_step')} is unavailable in workflow {workflow.name}. Start a new task.")
        if saved_step is None or workflow.steps.index(saved_step) >= workflow.steps.index(review):
            checkpoint["next_step"] = review.step_id
        variables = dict(checkpoint["variables"])
        for key in list(variables):
            if key.startswith(("review_", "ux_review_")) or key in {
                "completion_reviewed_sha", "ux-consult_commit", "architect-consult_commit",
            }:
                variables.pop(key)
        checkpoint["variables"] = {**workflow.initial_variables, **variables}
        # Keep implementation conversations; a fresh reviewer conversation uses
        # the current protocol and saved plans rather than obsolete instructions.
        checkpoint["threads"] = {key: value for key, value in checkpoint.get("threads", {}).items()
                                 if not key.startswith("reviewer:")}
        checkpoint["review_policy"] = workflow.review_policy
    if checkpoint.get('next_step') != '__end__' and workflow.get_step(checkpoint.get('next_step')) is None:
        raise ValueError(f"The saved step {checkpoint.get('next_step')} is unavailable in workflow {workflow.name}. Start a new task.")
    saved_ux = checkpoint.get('ux_policy_version', record.config.get('ux_policy_version', 0))
    if type(saved_ux) is not int or saved_ux not in {0, 1}:
        raise ValueError('Unsupported UX policy version in saved checkpoint')
    if workflow.ux_policy_version and workflow.name != 'pr-completion' and saved_ux == 0:
        variables = dict(checkpoint['variables'])
        # Only the engine may choose where retained work resumes.
        variables.pop('ux_contract', None)
        variables['_ux_legacy_target'] = checkpoint['next_step']
        variables['_ux_policy_version'] = workflow.ux_policy_version
        variables['_ux_workflow'] = workflow.name
        checkpoint.update(next_step='ux-compatibility', variables=variables)
    failure = checkpoint['variables'].get('ux_gate_failure') or {}
    if workflow.ux_policy_version and failure.get('requires_planning'):
        checkpoint['next_step'] = 'ux-applicability' if workflow.name != 'pr-completion' else 'repair'
    elif (workflow.ux_policy_version and failure.get('mapping_kind') == 'implementation_mapping'
            and checkpoint['next_step'] != 'ux-compatibility'):
        checkpoint['next_step'] = 'ux-mapping-recovery'
    elif workflow.ux_policy_version and failure.get('owning_step'):
        child_owners = {'ux-legacy-assessment': 'ux-compatibility'}
        if workflow.name == 'pr-completion':
            child_owners['repair-ux-applicability'] = 'repair'
        owner = child_owners.get(failure['owning_step'], failure['owning_step'])
        if workflow.get_step(owner) is None:
            raise ValueError('Failed UX child gate has no supported owning workflow step: ' + owner)
        # Nested validation review/consultation must finish before QA can resume.
        checkpoint['next_step'] = owner
    checkpoint['ux_policy_version'] = workflow.ux_policy_version
    chosen = from_step or checkpoint.pop('restart_from', None)
    if chosen:
        if chosen not in {step.step_id for step in restartable_steps(workflow)}:
            raise ValueError(f"Step {chosen} can't be restarted in workflow {workflow.name}")
        checkpoint['next_step'] = chosen
        # A restart is a deliberate retry: forget "report once" memos so capture asks again.
        checkpoint.get('variables', {}).pop('_capture_missing', None)
    step = checkpoint.get("next_step")
    if step != "__end__" and not workflow.get_step(step):
        raise ValueError(f"The saved step {checkpoint.get('next_step')} is unavailable in workflow {workflow.name}. Start a new task.")
    return checkpoint


# Run phase for a workflow that a service drain stopped at a step boundary.
PAUSED_FOR_RESTART = "paused_for_restart"


class WorkflowEngine:
    """Executes workflows using the agent registry."""

    def __init__(self, registry: AgentRegistry, store: StateStore, bus: EventBus):
        self._registry = registry
        self._store = store
        self._bus = bus
        self._active_runs: dict[str, WorkflowContext] = {}
        # While draining, runs finish their current step and pause before the
        # next one, so a restart interrupts no agent turn.
        self.draining = False
        self.running_steps: dict[str, dict[str, Any]] = {}

    async def run(
        self,
        workflow: Workflow,
        variables: dict[str, Any] | None = None,
        run_id: str | None = None,
        *, accepted: bool = False, continuing: bool = False,
    ) -> WorkflowResult:
        if type(workflow.ux_policy_version) is not int or workflow.ux_policy_version not in {0, 1}:
            raise ValueError('Unsupported UX policy version in workflow definition')
        if continuing and not accepted:
            raise ValueError("Continuation requires an accepted, reserved run")
        rid = run_id or uuid.uuid4().hex[:16]
        merged_vars = {**workflow.initial_variables, **(variables or {})}
        # Submission/CLI variables cannot import completed UX gates or recovery destinations.
        for key in list(merged_vars):
            if key.startswith(('ux_', '_ux_')):
                merged_vars.pop(key)
        merged_vars['_ux_policy_version'] = workflow.ux_policy_version
        merged_vars['_ux_workflow'] = workflow.name
        merged_vars.update({key: value for key, value in workflow.initial_variables.items()
                            if key.startswith('ux_') and key != 'ux_contract'})

        ctx = WorkflowContext(
            run_id=rid,
            registry=self._registry,
            store=self._store,
            bus=self._bus,
            variables=merged_vars,
        )
        if rid in self._active_runs:
            raise ValueError("Workflow run is already active")
        if accepted:
            record = await self._store.get_workflow_run(rid)
            if not record or record.status != "accepted" or record.workflow_name != workflow.name:
                raise ValueError("No accepted submission for this run")
        else:
            record = WorkflowRunRecord(
                run_id=rid, workflow_name=workflow.name, status='accepted',
                config={"variables": merged_vars},
            )
            if not await self._store.reserve_workflow_run(record):
                raise ValueError("Workflow run ID already exists")
            record = await self._store.get_workflow_run(rid)
        if continuing:
            checkpoint = continuation_checkpoint(workflow, record)
            ctx.variables = dict(checkpoint["variables"])
            ctx._threads = dict(checkpoint.get("threads", {}))
        else:
            checkpoint = {"next_step": workflow.steps[0].step_id if workflow.steps else "__end__",
                          "iteration": 0, "variables": ctx.variables, "threads": {}}
        ctx._persist_revision = record.updated_at
        ctx._persist_generation = record.state.get('_operation_generation')
        record.state['_operation_generation'] = uuid.uuid4().hex
        if workflow.initial_variables.get("_requires_plan_approval"):
            record.config["plan_approval_policy"] = 1
            ctx.variables["_requires_plan_approval"] = True
        ctx.variables['_ux_policy_version'] = workflow.ux_policy_version
        ctx.variables['_ux_workflow'] = workflow.name
        checkpoint['ux_policy_version'] = workflow.ux_policy_version
        record.config['ux_policy_version'] = workflow.ux_policy_version
        record.config["workflow_signature"] = workflow.signature
        record.config["review_policy"] = workflow.review_policy
        record.state["checkpoint"] = checkpoint
        record.status = "running"
        record.completed_at = None
        record.state.update(phase="executing", required_roles=workflow.required_roles)
        iteration_limit = record.config.setdefault("iteration_limit", workflow.max_iterations)
        await ctx.save_owned_run(record)
        self._active_runs[rid] = ctx

        step_results: list[tuple[str, StepResult]] = []
        error: str | None = None
        paused = False
        pause_reason = None

        from orchestrator.workflows.merge_request import _recovery_environment
        environment_token = _recovery_environment.set(None)
        try:
            recovery = getattr(ctx.registry, 'workflow_recovery', None)
            if recovery and ctx.variables.get('_recovery_capabilities'):
                recovery.activate_capabilities(ctx.variables['_recovery_capabilities'])
            await self._bus.publish("workflow.started", {
                "run_id": rid, "workflow": workflow.name,
            }, source="engine")
            # Execute steps with branching support
            next_step = checkpoint["next_step"]
            current_idx = (len(workflow.steps) if next_step == "__end__" else
                           workflow.steps.index(workflow.get_step(next_step)))
            iterations = checkpoint["iteration"]

            while current_idx < len(workflow.steps) and iterations < iteration_limit:
                if self.draining:
                    # The checkpoint already points at this step; nothing ran yet.
                    paused = True
                    pause_reason = PAUSED_FOR_RESTART
                    logger.info("Workflow %s: paused before %s for a service restart",
                                rid[:8], workflow.steps[current_idx].step_id)
                    break
                iterations += 1
                step = workflow.steps[current_idx]

                logger.info("Workflow %s: executing step %s (%s)", rid[:8], step.step_id, step.name)
                await self._bus.publish("workflow.step.started", {
                    "run_id": rid, "step_id": step.step_id,
                }, source="engine")

                record = await self._store.get_workflow_run(rid) or record
                record.state.update(current_step=step.step_id, iteration=iterations)
                await ctx.save_owned_run(record)
                mr_status_before = ctx.variables.get('mr_status')
                self.running_steps[rid] = {
                    "run_id": rid, "task_id": ctx.variables.get("task_id"), "workflow": workflow.name,
                    "step_id": step.step_id, "started_at": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    result = await ctx.execute_step(step)
                except Exception as exc:
                    result = StepResult(False, error=str(exc))
                finally:
                    self.running_steps.pop(rid, None)
                if result.success and result.next_step and result.next_step != '__end__' and workflow.get_step(result.next_step) is None:
                    result = StepResult(False, output=result.output, error=f"Branch target '{result.next_step}' not found")
                if not result.success and not result.pause_reason:
                    ctx.variables['_recovery_pre_failure_mr_status'] = mr_status_before
                    ctx.variables.update(result.output)
                    recovery = getattr(ctx.registry, 'workflow_recovery', None)
                    if recovery and workflow.name != 'feedback-analysis':
                        try:
                            from orchestrator.recovery_actions import recover_step
                            result = await recover_step(recovery, ctx, workflow, step, result)
                        except Exception as exc:
                            logger.exception('Recovery failed; preserving original failure at %s', step.step_id)
                            try:
                                await recovery.assess(ctx, step.step_id, result.error or 'Step failed', {'boundary': 'unavailable_recovery', 'reason': str(exc)})
                            except Exception:
                                logger.exception('Could not persist recovery diagnosis for %s', step.step_id)
                record = await self._store.get_workflow_run(rid) or record
                step_results.append((step.step_id, result))
                # Bounded evidence loops (a review sending capture back) don't spend the step budget.
                if result.output.pop("_budget_exempt", False) and result.success:
                    iterations -= 1
                ctx.variables.pop("_budget_exempt", None)
                ctx.variables.update(result.output)
                recovery = getattr(ctx.registry, 'workflow_recovery', None)
                if recovery:
                    await recovery.reviewed(ctx)

                if result.success:
                    if result.next_step == "__end__":
                        current_idx = len(workflow.steps)
                    elif result.next_step:
                        target = workflow.get_step(result.next_step)
                        if target is None:
                            error = f"Branch target '{result.next_step}' not found"
                        else:
                            current_idx = workflow.steps.index(target)
                    else:
                        current_idx += 1
                else:
                    error = f"Step {step.step_id} failed: {result.error}"

                # Outputs and the next execution boundary are one durable write.
                # Never mark a successful step saved while still pointing at it.
                record.state.update(current_step=step.step_id, iteration=iterations,
                                    variables=ctx.variables)
                record.state.pop("waiting_for_human", None)
                record.state["checkpoint"].update(
                    next_step=(step.step_id if error or result.pause_reason else
                               workflow.steps[current_idx].step_id if current_idx < len(workflow.steps) else "__end__"),
                    iteration=iterations - 1 if error else iterations,
                    variables=ctx.variables, threads=ctx._threads,
                )
                await ctx.save_owned_run(record)
                if recovery and 'plan_approval' in result.output:
                    await recovery.plan_ready(ctx)
                await self._bus.publish("workflow.step.completed", {
                    "run_id": rid, "step_id": step.step_id,
                    "success": result.success, "output_keys": list(result.output.keys()),
                }, source="engine")
                if result.pause_reason:
                    paused = True
                    pause_reason = result.pause_reason
                    break
                if error:
                    logger.error("Workflow %s: %s", rid[:8], error)
                    break

            if not paused and not error and iterations >= iteration_limit and current_idx < len(workflow.steps):
                paused = True
                error = (f"Step budget reached ({iteration_limit}). "
                         "Allow 20 more steps to continue from the saved checkpoint.")

        except asyncio.CancelledError:
            await ctx.persist()
            record = await self._store.get_workflow_run(rid) or record
            record.status = "interrupted"
            from orchestrator.workflows.graph import WAITING_FOR_HUMAN, WAITING_FOR_HUMAN_PHASE
            task = await self._store.task(ctx.variables['task_id']) if ctx.variables.get('task_id') else None
            if record.state.get(WAITING_FOR_HUMAN) and not (task and task['status'] in {'cancelled', 'stopped'}):
                # Only a person's answer was pending; startup reopens the request.
                record.state.update(phase=WAITING_FOR_HUMAN_PHASE, error=None)
            elif task and task['status'] in {'cancelled', 'stopped'}:
                # The developer stopped the task; the service is still up.
                record.state.update(phase="interrupted", error="Stopped by the developer")
            else:
                record.state.update(phase="interrupted", error="Service stopped during execution")
            record.state["final_variables"] = ctx.variables
            await ctx.save_owned_run(record)
            await self._bus.publish("workflow.interrupted", {"run_id": rid}, source="engine")
            raise
        except Exception as e:
            error = str(e)
            logger.exception("Workflow %s failed", rid[:8])

        finally:
            _recovery_environment.reset(environment_token)
            del self._active_runs[rid]

        success = error is None
        await ctx.persist()
        record = await self._store.get_workflow_run(rid) or record
        record.status = "paused" if paused else "completed" if success else "failed"
        record.state.update(phase=(pause_reason or "waiting_for_step_budget") if paused else record.status, error=error)
        record.completed_at = None if paused else datetime.now(timezone.utc).isoformat()
        record.state["final_variables"] = ctx.variables
        await ctx.save_owned_run(record)

        await self._bus.publish("workflow.paused" if paused else "workflow.completed", {
            "run_id": rid, "workflow": workflow.name,
            "success": success, "error": error,
        }, source="engine")

        return WorkflowResult(
            run_id=rid,
            success=success,
            outputs=ctx.variables,
            step_results=step_results,
            error=error,
        )


@dataclass
class WorkflowResult:
    run_id: str
    success: bool
    outputs: dict[str, Any] = field(default_factory=dict)
    step_results: list[tuple[str, StepResult]] = field(default_factory=list)
    error: str | None = None
