"""Service-owned workflow and conversational task lifecycle."""
from __future__ import annotations

import asyncio
import copy
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import uuid

from orchestrator.processes import owner_alive, process_identity
from orchestrator.workflows.engine import PAUSED_FOR_RESTART
from orchestrator.fallback import USAGE_LIMIT_PAUSE, resume_label
from orchestrator.workflows.feedback import FEEDBACK_WORKFLOW
from orchestrator.workflows.merge_request import _run, resolve_publication_identity
from orchestrator.roles.loader import RoleConfig
from orchestrator.state.models import now
from orchestrator.state.store import WorkflowRunRecord


class Conflict(RuntimeError):
    def __init__(self, message, *, details=None):
        super().__init__(message)
        self.details = details


BRIEF_LIMIT = 40_000


def brief_variables(prompt, source, cwd):
    """Append a PR brief to the workflow description: its markdown files, else the PR body."""
    if not isinstance(source, dict):
        return {}
    variables = {'source_pr_url': source.get('url', ''), 'source_pr_number': source.get('number')}
    if not source.get('brief'):
        return variables
    root = Path(cwd).resolve()
    sections = []
    for name in source.get('files') or []:
        path = (root / name).resolve()
        # Only files inside the checkout; the PR head is what the worktree holds.
        if path.is_relative_to(root) and path.is_file():
            sections.append(f'### {name}\n\n' + path.read_text(errors='replace')[:BRIEF_LIMIT])
    if not sections and source.get('body', '').strip():
        sections.append('### Pull request description\n\n' + source['body'][:BRIEF_LIMIT])
    variables['brief_files'] = list(source.get('files') or [])
    if sections:
        variables['task_description'] = f"{prompt}\n\n## Brief\n\n" + '\n\n'.join(sections)
    return variables


TERMINAL = {'completed', 'failed', 'cancelled'}


class TaskService:
    def __init__(self, orch):
        self.orch = orch
        self.store = orch.store
        self.running = {}
        self.accept_lock = asyncio.Lock()
        self.input_waiters = {}
        self.review_channels = {}
        self.input_handlers = {}
        self.cancelling = set()
        self.owner_pid = os.getpid()
        self.owner_started = process_identity(self.owner_pid)

    def refuse_while_draining(self):
        if self.orch.engine.draining:
            raise Conflict('The orchestrator is restarting. Try again once it is back.')

    def schedule(self, task_id, operation):
        job = asyncio.create_task(operation)
        self.running[task_id] = job
        def finished(done):
            if self.running.get(task_id) is done:
                self.running.pop(task_id, None)
            if not done.cancelled():
                done.exception()
        job.add_done_callback(finished)
        return job

    def role(self, settings):
        selected = settings.get('role')
        if selected and selected not in self.orch.roles:
            raise ValueError('Unknown agent role')
        config = asdict(self.orch.roles[selected]) if selected else asdict(RoleConfig(
            name='default', model=self.orch.config.default_model,
            approval_policy=self.orch.config.default_approval_policy,
            sandbox=self.orch.config.default_sandbox))
        if config['backend'] == 'codex':
            config['model'] = config['model'] or self.orch.config.default_model
        recipe = settings.get('recipe')
        if recipe:
            skill = self.orch.skills.get(recipe)
            if not skill or (skill.roles and config['name'] not in skill.roles):
                raise ValueError('Recipe is unavailable for this role')
            config['system_prompt'] += '\n\n' + skill.build_prompt(settings.get('variables', {}))
            if skill.settings.get('model'):
                config['model'] = skill.settings['model']
            if skill.settings.get('effort'):
                config['effort'] = skill.settings['effort']
        if settings.get('model'):
            if not isinstance(settings['model'], str) or not settings['model'].strip():
                raise ValueError('Model must be a nonempty string')
            config['model'] = settings['model']
        if settings.get('effort'):
            from orchestrator.providers import get_provider
            if settings['effort'] not in get_provider(config['backend']).capabilities.reasoning_effort_levels:
                raise ValueError('Unsupported reasoning effort for backend')
            config['effort'] = settings['effort']
        return config

    def _workflow(self, name):
        workflow = self.orch.workflows.get(name)
        if workflow is None:
            raise ValueError(f'Unknown workflow: {name}. Start a new task with an available workflow.')
        return workflow

    async def submit(self, workspace_id, prompt, kind='workflow', settings=None, isolation='auto', idempotency_key=None, attachment_ids=None, draft_id=None, copy_from_task_id=None, omit_unavailable=False):
        from orchestrator.attachments import AttachmentService, identities
        attachment_ids = identities([] if attachment_ids is None else attachment_ids)
        self.refuse_while_draining()
        settings = dict(settings or {})
        if any(key.startswith('legacy_') for key in settings):
            raise ValueError('Legacy sessions use saved-agent commands')
        if not isinstance(settings.get('variables', {}), dict):
            raise ValueError('variables must be an object')
        if (settings.get('variables') or {}).get('lanes') is not None:
            from orchestrator.workflows.lanes import normalize
            settings['variables'] = {**settings['variables'], 'lanes': normalize(settings['variables']['lanes'])}
        if kind not in {'workflow','agent'} or isolation not in {'auto','always','never'}:
            raise ValueError('Invalid task kind or isolation policy')
        if not isinstance(prompt, str) or not (prompt.strip() or attachment_ids or copy_from_task_id):
            raise ValueError('A prompt is required')
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 128):
            raise ValueError('Invalid idempotency key')
        prompt = prompt.strip()
        fingerprint_parts = [workspace_id, prompt, kind, settings, isolation]
        if attachment_ids or copy_from_task_id:
            fingerprint_parts += [attachment_ids, copy_from_task_id, omit_unavailable]
        fingerprint = hashlib.sha256(json.dumps(fingerprint_parts, sort_keys=True).encode()).hexdigest()
        async with self.accept_lock:
            if idempotency_key:
                previous = await self.store.one('SELECT * FROM tasks WHERE idempotency_key=?', (idempotency_key,))
                if previous:
                    if previous['fingerprint'] != fingerprint:
                        raise Conflict('Idempotency key belongs to a different submission')
                    return previous
            if idempotency_key and await self.store.get_workflow_run(idempotency_key):
                raise Conflict('Run ID belongs to legacy workflow history')
            workspace = await self.store.workspace_record(workspace_id)
            if not workspace:
                raise LookupError('Workspace not found')
            if workspace['status'] != 'active':
                raise Conflict('Workspace is merging, awaiting merge recovery, being archived, or unavailable')
            if kind == 'workflow':
                temp_profiles = {}
                if settings.get('graph') is not None:
                    # A temporary workflow from a task plan: compiled from the task's own snapshot.
                    from orchestrator.workflows.task_plan import register_temp
                    workflow, profiles = register_temp(self.orch, settings['graph'], settings.get('temp_profiles'))
                    settings['temp_profiles'] = profiles
                    temp_profiles = {p['name']: p for p in profiles if p['name'] not in self.orch.roles}
                else:
                    workflow = self.orch.workflows.get(settings.get('workflow', 'small-change'))
                if not workflow:
                    name = settings.get('workflow', 'small-change')
                    if name in getattr(getattr(self.orch, 'workflow_defs', None), 'errors', {}):
                        raise ValueError(f'Workflow {name} has problems. Fix it on the Workflows page.')
                    raise ValueError(f'Unknown workflow: {name}')
                settings['workflow'] = workflow.name
                settings['roles'] = {name: copy.deepcopy(temp_profiles[name]) if name in temp_profiles else self.role({'role': name})
                                     for name in workflow.required_roles}
                for name, overrides in workflow.role_overrides.items():
                    role = settings['roles'][name]
                    role.update({key: value for key, value in overrides.items() if key != 'config_overrides'})
                    role['config_overrides'].update(overrides.get('config_overrides', {}))
                if settings.get('role_settings') is not None:
                    from orchestrator.workflows.task_plan import apply_role_settings
                    apply_role_settings(settings['roles'], settings['role_settings'])
                if workflow.name == FEEDBACK_WORKFLOW or settings.get('feedback_safety'):
                    from orchestrator.workflows.feedback import RUNTIME_SAFETY
                    for role in settings['roles'].values():
                        role['system_prompt'] += '\n\n' + RUNTIME_SAFETY
                variables = settings.setdefault('variables', {})
                if (workflow.name == FEEDBACK_WORKFLOW or settings.get('feedback_safety')) and str(variables.get('create_mr', False)).lower() not in {'false', '0', 'no'}:
                    raise ValueError('Feedback successors never publish')
                if workflow.name == 'small-change' and str(variables.get('create_mr', False)).lower() not in {'false', '0', 'no'}:
                    raise ValueError('This local workflow never publishes; select feature for PR/MR publication')
                from orchestrator.design_files import DESIGN_FILE_VARIABLE, NO_DESIGN_FILE, grant_design_access, normalize_design_file
                if workflow.design_stage:
                    # Claude Design writes the folder during the task, so it starts from a prepared brief.
                    from orchestrator.claude_design import normalize_design_brief
                    design_file = normalize_design_brief(variables.get(DESIGN_FILE_VARIABLE))
                else:
                    design_file = normalize_design_file(variables.get(DESIGN_FILE_VARIABLE))
                if design_file != NO_DESIGN_FILE and not workflow.design_input:
                    raise ValueError('This workflow does not read a design folder; select feature or feature-lite')
                if workflow.design_input:
                    variables[DESIGN_FILE_VARIABLE] = design_file
                if design_file != NO_DESIGN_FILE:
                    # Only the roles whose nodes read the folder, and only for this task.
                    for name in workflow.design_roles:
                        if name in settings['roles']:
                            grant_design_access(settings['roles'][name], design_file)
                if workflow.publication_policy == 'optional':
                    variables.setdefault('create_mr', False)
                if workflow.publication_policy == 'required' and str(variables.get('create_mr', True)).lower() in {'false','0','no'}:
                    raise ValueError('This workflow requires PR/MR publication')
                if workflow.name == FEEDBACK_WORKFLOW and (isolation != 'always' or workspace['kind'] != 'main'):
                    raise ValueError('Feedback implementation must start from Orch Main with mandatory isolation')
                isolate = isolation == 'always' or isolation == 'auto' and any(r['sandbox'] != 'read-only' for r in settings['roles'].values())
            else:
                settings['effective_role'] = self.role(settings)
                if settings['effective_role']['sandbox'] != 'read-only':
                    from orchestrator.workflows.ui_tests import CHAT_NOTE, skill_text
                    settings['effective_role']['system_prompt'] += skill_text(self.orch) + CHAT_NOTE
                isolate = isolation == 'always' or isolation == 'auto' and settings['effective_role']['sandbox'] != 'read-only'
            target_workspace_id = workspace_id
            base_branch, checkout = settings.get('base_branch'), settings.get('checkout', 'new')
            if checkout not in {'new', 'existing'}:
                raise ValueError('checkout must be new or existing')
            if base_branch is not None:
                if not isinstance(base_branch, str) or not base_branch.strip():
                    raise ValueError('base_branch must be a branch name')
                await _run(workspace['path'], 'git', 'check-ref-format', '--branch', base_branch)
            if checkout == 'existing':
                if not base_branch:
                    raise ValueError('Continuing on a branch requires base_branch')
                # Reuse the worktree that already has the branch checked out; git
                # refuses a second checkout of the same branch.
                current = await self.store.one(
                    "SELECT * FROM workspaces WHERE repository_id=? AND branch=? AND status='active' ORDER BY kind DESC LIMIT 1",
                    (workspace['repository_id'], base_branch))
                if current:
                    target_workspace_id, isolate = current['workspace_id'], False
                elif workspace['kind'] != 'main':
                    raise ValueError('Start from the main checkout to open a worktree on another branch')
                else:
                    isolate = True
            elif base_branch and (workspace['kind'] != 'main' or not isolate):
                raise ValueError('A base branch applies only to a new isolated worktree from the main checkout')
            settings['isolate'] = isolate
            # Time-prefixed identities give task history a stable pagination cursor.
            tid = now() + '-' + uuid.uuid4().hex[:12]
            copy_groups = []
            if copy_from_task_id:
                if attachment_ids:
                    raise ValueError('Restart copies cannot be combined with new selections')
                copy_groups = await self.orch.attachments.copy_for_restart(
                    copy_from_task_id, workspace_id, omit_unavailable)
                if copy_groups:
                    draft_id, attachment_ids = copy_groups.pop(0)
            if not prompt and not attachment_ids:
                raise ValueError('A prompt or available attachment is required')
            mid = uuid.uuid4().hex
            async with self.store.transaction() as db:
                if idempotency_key:
                    previous = await (await db.execute('SELECT task_id,fingerprint FROM tasks WHERE idempotency_key=?', (idempotency_key,))).fetchone()
                    if previous:
                        if previous['fingerprint'] != fingerprint:
                            raise Conflict('Idempotency key belongs to a different submission')
                        return await self.store.task(previous['task_id'])
                await AttachmentService.active(db, workspace_id)
                await db.execute("INSERT INTO tasks (task_id,workspace_id,submission_workspace_id,title,prompt,kind,settings_json,idempotency_key,fingerprint,created_at,updated_at,owner_pid,owner_started) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (tid, target_workspace_id, workspace_id, (prompt.splitlines() or ['Attached files'])[0][:100], prompt, kind,
                                  json.dumps(settings), idempotency_key, fingerprint, now(), now(), self.owner_pid, self.owner_started))
                await self._insert_message(db, mid, tid, 'initial', prompt, idempotency_key, fingerprint)
                if attachment_ids:
                    await self.orch.attachments.bind(db, tid, mid, workspace_id, draft_id, attachment_ids)
                for copied_draft, copied_ids in copy_groups:
                    copied_mid = uuid.uuid4().hex
                    await self._insert_message(db, copied_mid, tid, 'initial', 'Additional files copied from the previous task.', None, fingerprint)
                    await self.orch.attachments.bind(db, tid, copied_mid, workspace_id, copied_draft, copied_ids)
            self.schedule(tid, self.execute(tid))
            return await self.store.task(tid)

    async def run_legacy(self, agent, message, operation, cwd=None, thread_id=None, supervised=False):
        if not isinstance(message, str) or not message.strip():
            raise ValueError('A message is required')
        if getattr(agent, 'task_id', None):
            raise Conflict('Use task messaging for a task-owned agent')
        if thread_id:
            saved = await self.store.get_thread(thread_id)
            runtime = agent._threads.get(thread_id)
            if saved and saved.agent_id != agent.agent_id:
                raise Conflict('Thread belongs to another agent')
            thread_cwd = saved.cwd if saved else runtime.cwd if runtime else None
            if not thread_cwd:
                raise Conflict('Saved thread has no verifiable workspace')
            if cwd and Path(cwd).resolve() != Path(thread_cwd).resolve():
                raise Conflict('Saved thread belongs to a different directory')
            cwd = thread_cwd
        root = await _run(str(Path(cwd or self.orch.config.effective_project_dir).resolve()),
                          'git', 'rev-parse', '--show-toplevel')
        await self.orch.workspaces.register(root)
        async with self.accept_lock:
            workspace = await self.store.one('SELECT * FROM workspaces WHERE path=?', (root,))
            if not workspace or workspace['status'] != 'active':
                raise Conflict('Workspace is merging, awaiting merge recovery, being archived, or unavailable')
            tid = now() + '-' + uuid.uuid4().hex[:12]
            claimed = await self.store.write(
                "INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,fingerprint,created_at,updated_at,owner_pid,owner_started) SELECT ?,?,?,?,?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM workspaces WHERE workspace_id=? AND status='active')",
                (tid, workspace['workspace_id'], message.splitlines()[0][:100], message, 'agent',
                 json.dumps({'legacy_agent_id': agent.agent_id, 'legacy_thread_id': thread_id,
                             'legacy_supervised': supervised, 'legacy_cwd': cwd or root,
                             'isolate': False, 'effective_role': asdict(agent.role)}),
                 '', now(), now(), self.owner_pid, self.owner_started, workspace['workspace_id']))
            if not claimed:
                raise Conflict('Workspace is reserved for merging, recovery, or archiving')
            await self.store.participate(tid, agent.agent_id)
            job = self.schedule(tid, self._execute_legacy(tid, workspace, agent, operation, cwd or root))
        return await asyncio.shield(job)

    async def _execute_legacy(self, task_id, workspace, agent, operation, cwd):
        async with self.orch.workspaces.lock(workspace['workspace_id']):
            leased = False
            started = False
            try:
                task = await self.store.task(task_id)
                if task['status'] in TERMINAL:
                    raise Conflict('Task was cancelled before execution')
                await self.orch.workspaces.claim_lease(workspace['workspace_id'], task_id, self.owner_pid, self.owner_started)
                leased = True
                if getattr(agent, 'task_id', None):
                    raise Conflict('Agent is already executing another task')
                agent.task_id = task_id
                started = True
                await self.orch.registry.start_agent(agent.agent_id)
                if not await self.store.task_status(task_id, 'active', 'Agent running', expected=('queued',)):
                    raise Conflict('Task changed before execution')
                await self.store.write('UPDATE tasks SET last_turn_json=NULL WHERE task_id=?', (task_id,))
                result = await operation(cwd)
                await self.store.task_status(task_id, 'completed', 'Completed', expected=('active', 'waiting_input'))
                return result
            except asyncio.CancelledError:
                await self.store.task_status(task_id, 'interrupted', 'Execution interrupted', expected=('queued','active','waiting_input'))
                raise
            except Exception as exc:
                await self.store.task_status(task_id, 'failed', str(exc), expected=('queued','active','waiting_input'))
                raise
            finally:
                try:
                    if started:
                        await self.orch.registry.stop_agent(agent.agent_id)
                    if leased:
                        await self.store.write('DELETE FROM workspace_leases WHERE task_id=?', (task_id,))
                finally:
                    if started:
                        agent.task_id = None

    async def execute(self, task_id, message=None, continuation=None, assistance_only=False, recovery_request=None):
        workspace = None
        owned = False
        leased = False
        lock = None
        acquired = False
        team = None
        try:
            task = await self.store.task(task_id)
            if task['archived_at'] or task_id in self.cancelling or (task['status'] in TERMINAL and continuation is None):
                return
            if task['owner_pid'] and task['owner_pid'] != self.owner_pid and owner_alive(task['owner_pid'], task['owner_started']):
                return
            claimed = await self.store.write('UPDATE tasks SET owner_pid=?,owner_started=? WHERE task_id=? AND owner_pid IS ? AND owner_started IS ?',
                                   (self.owner_pid, self.owner_started, task_id, task['owner_pid'], task['owner_started']))
            if not claimed:
                return
            owned = True
            await self.store.task_status(task_id, 'queued', 'Preparing workspace',
                                         expected=(task['status'],) if continuation else ('queued','active','interrupted'))
            settings = task['settings']
            if settings.get('legacy_agent_id'):
                agent = await self.orch.registry.materialize(settings['legacy_agent_id'])
                workspace = await self.store.workspace_record(task['workspace_id'])
                thread_id = settings.get('legacy_thread_id')
                if not thread_id:
                    thread = await self.store.one('SELECT t.* FROM threads t JOIN task_threads p USING(thread_id) WHERE p.task_id=? AND t.agent_id=? ORDER BY t.updated_at DESC LIMIT 1', (task_id, agent.agent_id))
                    thread_id = thread['thread_id'] if thread else None
                else:
                    thread = await self.store.get_thread(thread_id)
                    thread = {'cwd': thread.cwd} if thread else None
                cwd = settings.get('legacy_cwd') or (thread or {}).get('cwd') or workspace['path']
                operation = self.orch._legacy_operation(agent, message if message is not None else task['prompt'], thread_id,
                                                        settings.get('legacy_supervised', False))
                await self._execute_legacy(task_id, workspace, agent, operation, cwd)
                return
            await self.store.write('UPDATE tasks SET last_turn_json=NULL WHERE task_id=?', (task_id,))
            if continuation is None and task['kind'] == 'workflow' and str(settings.get('variables', {}).get('create_mr', True)).lower() not in {'false','0','no'}:
                workflow = self._workflow(settings['workflow'])
                variables = settings.setdefault('variables', {})
                if (workflow.name == FEEDBACK_WORKFLOW or settings.get('feedback_safety')) and str(variables.get('create_mr', False)).lower() not in {'false', '0', 'no'}:
                    raise ValueError('Feedback successors never publish')
                if workflow.publication_policy in {'required', 'optional'}:
                    source = await self.store.workspace_record(task['workspace_id'])
                    if not variables.get('publication_source'):
                        variables['publication_source'] = await resolve_publication_identity(source['path'], variables)
                        await self.store.write('UPDATE tasks SET settings_json=? WHERE task_id=?', (json.dumps(settings), task_id))
            workspace = (await self.store.workspace_record(task['workspace_id']) if continuation else
                         await self.orch.workspaces.ensure_task_workspace(task_id, task['settings']['isolate']))
            lock = self.orch.workspaces.lock(workspace['workspace_id'])
            await lock.acquire()
            acquired = True
            latest = await self.store.workspace_record(workspace['workspace_id'])
            if latest['status'] != 'active':
                raise Conflict('Workspace is merging, awaiting merge recovery, or being archived')
            await self.orch.workspaces.claim_lease(workspace['workspace_id'], task_id, self.owner_pid, self.owner_started)
            leased = True
            await self.store.task_status(task_id, 'active', 'Starting agents', expected=('queued',))
            if assistance_only:
                from orchestrator.workflows.engine import WorkflowContext
                saved = dict(continuation.state.get('checkpoint', {}).get('variables', {}))
                saved.update(task_id=task_id, cwd=workspace['path'])
                ctx = WorkflowContext(continuation.run_id, self.orch.registry, self.store, self.orch.bus, saved)
                ctx._persist_revision = continuation.updated_at
                ctx._persist_generation = continuation.state.get('_operation_generation')
                continuation.state['_operation_generation'] = uuid.uuid4().hex
                if assistance_only in {'recover', 'review'}:
                    from orchestrator.recovery_actions import recover_step
                    from orchestrator.workflows.steps import ReviewStep, StepResult, task_snapshot
                    workflow = self._workflow(continuation.workflow_name)
                    checkpoint = continuation.state['checkpoint']
                    step = workflow.get_step(checkpoint['next_step'])
                    if step is None:
                        raise ValueError('Saved recovery step is unavailable')
                    roles = settings.get('roles') or {name: self.role({'role': name}) for name in workflow.required_roles}
                    from orchestrator.workflows.ux_contract import validate_readonly_roles
                    validate_readonly_roles(workflow, roles)
                    ctx.variables['_ux_policy_version'] = workflow.ux_policy_version
                    ctx.variables['_ux_workflow'] = workflow.name
                    if workflow.ux_policy_version:
                        from orchestrator.workflows.ux_contract import require_ux_ready
                        require_ux_ready(ctx, 'retained recovery repair/review')
                        continuation.status = 'running'
                        continuation.state['phase'] = 'recovering'
                        await ctx.save_owned_run(continuation)
                    team = await self.orch.spawn_team(list(roles), task_id=task_id, configurations=roles)
                    ctx._threads = dict(checkpoint.get('threads', {}))
                    incident = await self.store.one('SELECT * FROM workflow_recoveries WHERE incident_id=?', (recovery_request['incident_id'],)) if recovery_request else (
                        await self.store.one('SELECT * FROM workflow_recoveries WHERE run_id=? ORDER BY created_at DESC LIMIT 1', (continuation.run_id,)))
                    reason = incident['result']['summary'] if incident else continuation.state.get('error') or task['phase']
                    if assistance_only == 'review':
                        commit = incident['result'].get('repair_commit') if incident else None
                        review = next((s for s in workflow.steps if isinstance(s, ReviewStep) and s.role == 'reviewer' and not s.advisory), None)
                        if not commit or not review or await task_snapshot(ctx) != commit:
                            raise ValueError('Retained repair no longer matches the checkout; inspect current changes before continuing')
                        if ctx.variables.get('_requires_plan_approval') and (ctx.variables.get('plan_approval') or {}).get('status') != 'approved':
                            raise ValueError('Developer plan approval is still required')
                        for key in list(ctx.variables):
                            if key.startswith('review_') or key == 'completion_reviewed_sha':
                                ctx.variables.pop(key, None)
                        ctx.variables.update(task_commit=commit, _recovery_review_commit=commit)
                        result = StepResult(True, next_step=review.step_id)
                    else:
                        result = await recover_step(self.orch.recovery, ctx, workflow, step, StepResult(False, error=reason))
                    if result.success:
                        ctx.variables.update(result.output)
                        target = result.next_step or (workflow.steps[workflow.steps.index(step) + 1].step_id if workflow.steps.index(step) + 1 < len(workflow.steps) else '__end__')
                        if target != '__end__' and workflow.get_step(target) is None:
                            raise ValueError('Recovery returned an unavailable step')
                        checkpoint.update(next_step=target, variables=ctx.variables, threads=ctx._threads,
                                          iteration=checkpoint['iteration'] + 1)
                        continuation.status = 'accepted'
                        continuation.state.update(phase='accepted', error=None)
                        await ctx.save_owned_run(continuation)
                    else:
                        continuation.status = 'failed'
                        continuation.state.update(phase='failed', error=result.error or reason)
                        await ctx.save_owned_run(continuation)
                        await self.store.task_status(task_id, 'failed', 'Recovery needs your input; see attempt history', expected=('active',))
                        return
                else:
                    await self.orch.recovery.assess(ctx, continuation.state.get('current_step') or 'preparation',
                        continuation.state.get('error') or task['phase'], {'boundary': 'existing_failure'})
                    await self.store.task_status(task_id, 'failed', 'Assistant diagnosis available; see recovery history', expected=('active',))
                    return
            if task['kind'] == 'workflow':
                settings = task['settings']
                roles = settings.get('roles') or {name: self.role({'role': name}) for name in self._workflow(settings['workflow']).required_roles}
                from orchestrator.workflows.ux_contract import validate_readonly_roles
                validate_readonly_roles(self._workflow(settings['workflow']), roles)
                team = team if team is not None else await self.orch.spawn_team(list(roles), task_id=task_id, configurations=roles)
                variables = {**settings.get('variables', {}), 'task_description': task['prompt'],
                             'cwd': workspace['path'], 'workspace_resolved': True, 'task_id': task_id, 'workspace_kind': workspace['kind']}
                variables.update(brief_variables(task['prompt'], settings.get('github_pr'), workspace['path']))
                if recovery_request:
                    variables['_assistant_retry_request'] = recovery_request['request_id']
                run = continuation or WorkflowRunRecord(run_id=task.get("idempotency_key") or uuid.uuid4().hex, workflow_name=settings['workflow'], status='accepted', config={'variables': variables}, state={'team': team})
                if continuation:
                    run.state['team'] = team
                    run.state['checkpoint']['variables']['task_id'] = task_id
                    await self.store.save_workflow_run(run)
                else:
                    await self.store.reserve_workflow_run(run)
                await self.store.write('UPDATE workflow_runs SET task_id=? WHERE run_id=?', (task_id, run.run_id))
                result = await self.orch.engine.run(self._workflow(settings['workflow']), variables, run.run_id, accepted=True, continuing=continuation is not None)
                saved_run = await self.store.get_workflow_run(run.run_id)
                if saved_run.state.get('phase') == PAUSED_FOR_RESTART:
                    # A drain stopped the run between steps; Continue resumes it.
                    await self.store.task_status(task_id, 'interrupted', 'Paused for a service restart; continue when it is back',
                                                 expected=('active', 'waiting_input'))
                    await self.store.write('UPDATE tasks SET owner_pid=NULL,owner_started=NULL WHERE task_id=?', (task_id,))
                    return
                if saved_run.state.get('phase') == USAGE_LIMIT_PAUSE:
                    # Every usable provider is limited; recovery.resume_limited_runs continues it at resume_at.
                    pause = (saved_run.state.get('final_variables') or {}).get('_usage_pause') or {}
                    await self.store.task_status(task_id, 'interrupted', f"Paused for a usage limit until {resume_label(pause.get('resume_at'))}",
                                                 expected=('active', 'waiting_input'))
                    await self.store.write('UPDATE tasks SET owner_pid=NULL,owner_started=NULL WHERE task_id=?', (task_id,))
                    return
                if saved_run.state.get('phase') in {'waiting_for_plan_approval', 'waiting_for_scope_decision'}:
                    await self.store.task_status(task_id, 'waiting_input', 'Scope decision needed' if saved_run.state.get('phase') == 'waiting_for_scope_decision' else 'Plan approval needed')
                    await self.store.write('UPDATE tasks SET owner_pid=NULL,owner_started=NULL WHERE task_id=?', (task_id,))
                    return
                await self.store.task_status(task_id, 'completed' if result.success else 'failed', 'Completed' if result.success else result.error or 'Workflow failed', expected=('active','waiting_input'))
            else:
                agents = await self.store.rows('SELECT * FROM agents WHERE task_id=? ORDER BY created_at', (task_id,))
                if agents:
                    agent = await self.orch.registry.materialize(agents[0]['agent_id'])
                else:
                    agent = await self.orch.registry.create_agent(RoleConfig(**task['settings']['effective_role']), task_id=task_id)
                await self.orch.registry.start_agent(agent.agent_id)
                threads = await self.store.list_threads(agent.agent_id)
                if threads:
                    thread = await agent.resume_thread(threads[-1].thread_id)
                    thread.cwd = workspace['path']
                else:
                    thread = await agent.start_thread(cwd=workspace['path'])
                await self.store.task_status(task_id, 'active', 'Agent running', expected=('queued','active'))
                result = await agent.send_message(thread.thread_id, message if message is not None else await self.initial_input(task_id, task['prompt']))
                await self.store.record_turn(task_id, result)
                await self.store.task_status(task_id, 'active', 'Ready for your next message' if result.ok else result.error or 'Turn failed; you can retry', expected=('active','waiting_input'))
        except asyncio.CancelledError:
            if owned and task_id not in self.cancelling:
                await self.store.task_status(task_id, 'interrupted', 'Execution interrupted; continue explicitly', expected=('queued','active','waiting_input'))
            raise
        except Exception as exc:
            if owned:
                if task['kind'] == 'workflow' and not assistance_only and task['settings'].get('workflow') != 'feedback-analysis':
                    try:
                        await self.orch.recovery.preparation_failure(task_id, exc, leased=leased)
                    except Exception:
                        import logging
                        logging.getLogger(__name__).exception('Could not record preparation recovery for %s', task_id)
                await self.store.task_status(task_id, 'failed', str(exc), expected=('queued','active','waiting_input'))
        finally:
            try:
                if recovery_request:
                    await self.store.write("UPDATE recovery_retry_requests SET status='finished',updated_at=? WHERE request_id=?", (now(), recovery_request['request_id']))
                if continuation and owned:
                    latest_run = await self.store.get_workflow_run(continuation.run_id)
                    if latest_run and latest_run.status in {'accepted', 'starting', 'running'}:
                        latest_task = await self.store.task(task_id)
                        latest_run.status = latest_task['status']
                        latest_run.state.update(phase=latest_task['status'], error=latest_task['phase'])
                        latest_run.completed_at = now()
                        await self.store.save_workflow_run(latest_run)
                for record in (await self.store.rows('SELECT agent_id FROM agents WHERE task_id=?', (task_id,)) if owned else []):
                    if self.orch.registry.get_agent(record['agent_id']):
                        await self.orch.registry.stop_agent(record['agent_id'])
                if leased:
                    await self.store.write('DELETE FROM workspace_leases WHERE task_id=?', (task_id,))
            finally:
                if acquired:
                    lock.release()

    async def _insert_message(self, db, mid, tid, origin, text, key, fingerprint, request_id=None, response=None):
        await db.execute('INSERT INTO task_messages (message_id,task_id,origin,text,response_json,input_request_id,idempotency_key,fingerprint,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                         (mid, tid, origin, text, json.dumps(response) if response is not None else None,
                          request_id, key, fingerprint, now(), now()))

    async def initial_input(self, task_id, text):
        from orchestrator.agents.base import AgentInput
        message = await self.store.one("SELECT message_id FROM task_messages WHERE task_id=? AND origin='initial'", (task_id,))
        return AgentInput(text, message['message_id']) if message else text

    async def send_message(self, task_id, message, attachment_ids=None, draft_id=None, idempotency_key=None):
        from orchestrator.attachments import AttachmentService, identities
        from orchestrator.agents.base import AgentInput
        ids = identities([] if attachment_ids is None else attachment_ids)
        if not isinstance(message, str) or not (message.strip() or ids):
            raise ValueError('A message or attachment is required')
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 128):
            raise ValueError('Invalid message idempotency key')
        fingerprint = hashlib.sha256(json.dumps([message.strip(), ids]).encode()).hexdigest()
        async with self.accept_lock:
            self.refuse_while_draining()
            if idempotency_key:
                old = await self.store.one('SELECT * FROM task_messages WHERE task_id=? AND idempotency_key=?', (task_id, idempotency_key))
                if old:
                    if old['fingerprint'] != fingerprint or old['origin'] != 'followup':
                        raise Conflict('Message identity belongs to different content')
                    return old['message_id']
            task = await self.store.task(task_id)
            if not task:
                raise LookupError('Task not found')
            workspace = await self.store.workspace_record(task['workspace_id'])
            if task['kind'] != 'agent' or task['status'] in TERMINAL or workspace['status'] != 'active' or task['archived_at']:
                raise Conflict('Task cannot receive messages')
            if task['owner_pid'] and task['owner_pid'] != self.owner_pid and owner_alive(task['owner_pid'], task['owner_started']):
                raise Conflict('Task belongs to another live service')
            if task_id in self.running:
                raise Conflict('A turn is already running')
            mid = uuid.uuid4().hex
            async with self.store.transaction() as db:
                if idempotency_key:
                    previous = await (await db.execute('SELECT message_id,fingerprint FROM task_messages WHERE task_id=? AND idempotency_key=?', (task_id, idempotency_key))).fetchone()
                    if previous:
                        if previous['fingerprint'] != fingerprint:
                            raise Conflict('Message identity belongs to different content')
                        return previous['message_id']
                await AttachmentService.active(db, workspace['workspace_id'], task_id)
                claimed = await db.execute("UPDATE tasks SET status='queued',phase='Waiting for workspace',updated_at=? WHERE task_id=? AND status IN ('active','interrupted')", (now(), task_id))
                if not claimed.rowcount:
                    raise Conflict('Task changed while accepting the message')
                await self._insert_message(db, mid, task_id, 'followup', message.strip(), idempotency_key, fingerprint)
                if ids:
                    await self.orch.attachments.bind(db, task_id, mid, workspace['workspace_id'], draft_id, ids)
            self.schedule(task_id, self.execute(task_id, AgentInput(message.strip(), mid)))
            return mid

    async def set_archived(self, task_id, archived):
        if not await self.store.task(task_id):
            raise LookupError('Task not found')
        if not await self.store.set_task_archived(task_id, archived):
            raise Conflict('Complete or cancel this task before archiving it')
        return await self.store.task(task_id)

    async def complete(self, task_id):
        async with self.accept_lock:
            task = await self.store.task(task_id)
            if not task:
                raise LookupError('Task not found')
            if task['owner_pid'] and task['owner_pid'] != self.owner_pid and owner_alive(task['owner_pid'], task['owner_started']):
                raise Conflict('Task belongs to another live service')
            if task['kind'] != 'agent' or task_id in self.running or task['status'] in {'completed','failed'}:
                raise Conflict('Finish or cancel the active turn before completing the session')
            workspace = await self.store.workspace_record(task['workspace_id'])
            # An archived checkout has nothing running or merging, so a session
            # cancelled by archiving (for example after its work merged) can still close.
            if workspace['status'] not in {'active', 'archived'}:
                raise Conflict('Workspace is merging, awaiting merge recovery, or unavailable')
            await self.store.task_status(task_id, 'completed', 'Manually completed')

    async def cancel(self, task_id):
        async with self.accept_lock:
            task = await self.store.task(task_id)
            if task and task['owner_pid'] and task['owner_pid'] != self.owner_pid and owner_alive(task['owner_pid'], task['owner_started']):
                raise Conflict('Task belongs to another live service; cancel it through that service')
            self.cancelling.add(task_id)
            try:
                await self.store.task_status(task_id, 'cancelled', 'Cancelled')
                job = self.running.get(task_id)
                if job:
                    job.cancel()
                    await asyncio.gather(job, return_exceptions=True)
                handlers = list(self.input_handlers.get(task_id, set()))
                for handler in handlers:
                    handler.cancel()
                await asyncio.gather(*handlers, return_exceptions=True)
                await self.store.write("UPDATE input_requests SET status='expired',updated_at=? WHERE task_id=? AND status='pending'", (now(), task_id))
                await self.store.task_status(task_id, 'cancelled', 'Cancelled')
            finally:
                self.cancelling.discard(task_id)

    async def request_input(self, task_id, prompt, kind='text', agent_id=None, execution_id=None, options=None, timeout=3600, channel=None, phase=None):
        if task_id:
            task = await self.store.task(task_id)
            if task_id in self.cancelling or not task or task['status'] in TERMINAL:
                raise asyncio.CancelledError
        handler = asyncio.current_task()
        self.input_handlers.setdefault(task_id, set()).add(handler)
        rid = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.input_waiters[rid] = future
        if channel is not None:
            channel.request_id = rid
            self.review_channels[rid] = channel
        try:
            await self.store.create_input(rid, task_id, prompt, kind, agent_id, execution_id, options, phase=phase)
            if task_id:
                task = await self.store.task(task_id)
                if task_id in self.cancelling or not task or task['status'] in TERMINAL:
                    raise asyncio.CancelledError
            return await asyncio.wait_for(future, timeout)
        finally:
            self.input_waiters.pop(rid, None)
            self.review_channels.pop(rid, None)
            self.input_handlers.get(task_id, set()).discard(handler)
            await self.store.write("UPDATE input_requests SET status='expired',updated_at=? WHERE request_id=? AND status='pending'", (now(), rid))
            if task_id:
                await self.store.task_status(task_id, 'active', 'Continuing after input', expected=('waiting_input',))

    @staticmethod
    def _review_answers(state, answers):
        if not isinstance(answers, list):
            raise ValueError('answers must be a list')
        known = {q['id'] for q in state['questions']}
        parsed = {}
        for answer in answers:
            if not isinstance(answer, dict) or answer.get('id') not in known or not isinstance(answer.get('answer'), str):
                raise ValueError('Each answer must name an open question and contain text')
            if answer['id'] in parsed:
                raise ValueError('A question can only be answered once')
            parsed[answer['id']] = answer['answer']
        return parsed

    @staticmethod
    def _review_revision(state, data):
        if data.get('approval_id') != state['id']:
            raise Conflict('This approval is no longer active. Your draft is kept.')
        if state['status'] == 'replying':
            raise Conflict(f"{state['author']['role']} is still replying. Your draft is kept.")
        if type(data.get('revision')) is not int:
            raise ValueError('A revision is required')
        if data['revision'] != state['revision']:
            raise Conflict(f"The result changed from revision {data['revision']} to {state['revision']}. Your draft is kept.", details={'revision': state['revision']})

    async def review_action(self, request_id, data):
        if not isinstance(data, dict) or data.get('action') not in {'chat', 'answers'}:
            raise ValueError('A chat or answers action is required')
        key = data.get('idempotency_key')
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError('An idempotency key is required')
        async with self.accept_lock:
            channel = self.review_channels.get(request_id)
            request = await self.store.one('SELECT * FROM input_requests WHERE request_id=?', (request_id,))
            waiter = self.input_waiters.get(request_id)
            if channel is None or not request or request['status'] != 'pending' or waiter is None or waiter.done():
                raise Conflict('This approval is no longer active. Your draft is kept.')
            state = channel.state
            if data.get('approval_id') != state['id']:
                raise Conflict('This approval is no longer active. Your draft is kept.')
            prior = state['actions'].get(key)
            if prior is not None:
                if prior != data:
                    raise Conflict('Action identity already used for different content')
                return
            task = await self.store.task(request['task_id'])
            if not task or task['status'] != 'waiting_input' or task['archived_at']:
                raise Conflict('This approval is no longer active. Your draft is kept.')
            workspace = await self.store.workspace_record(task['workspace_id'])
            if not workspace or workspace['status'] != 'active':
                raise Conflict('Workspace is merging or unavailable')
            self._review_revision(state, data)
            answers = {}
            if data['action'] == 'chat':
                message = data.get('message')
                if not isinstance(message, str) or not message.strip():
                    raise ValueError('A message is required')
            else:
                answers = self._review_answers(state, data.get('answers'))
                if not any(value.strip() for value in answers.values()):
                    raise ValueError('At least one answer is required')
                message = 'Answers to your questions:\n' + '\n'.join(
                    f"{i}. {q['text']}\nAnswer: {answers[q['id']]}" for i, q in enumerate(state['questions'], 1) if answers.get(q['id'], '').strip())
            previous = copy.deepcopy(state)
            state['answers'].update(answers)
            state['messages'].append({'role': 'developer', 'text': message, 'at': now()})
            state.update(status='replying', error=None)
            state['actions'][key] = data
            try:
                await channel.persist()
            except BaseException:
                # Keep the shared object used by the graph loop, checkpoint and
                # input options, but remove every trace of this unqueued action.
                state.clear()
                state.update(previous)
                try:
                    # persist() saves checkpoint then options. Compensate when
                    # only the second write failed, including cancellation.
                    await channel.persist()
                except Exception:
                    # Storage may still be unavailable. The live state is
                    # restored and a retry must not find an accepted identity.
                    pass
                raise
            channel.queue.put_nowait(data)

    async def resolve_input(self, request_id, response, attachment_ids=None, draft_id=None):
        from orchestrator.attachments import AttachmentService, identities
        ids = identities([] if attachment_ids is None else attachment_ids)
        fingerprint = hashlib.sha256(json.dumps([response, ids], sort_keys=True).encode()).hexdigest()
        async with self.accept_lock:
            previous = await self.store.one('SELECT * FROM task_messages WHERE input_request_id=?', (request_id,))
            if previous:
                if previous['fingerprint'] != fingerprint:
                    raise Conflict('Input request was already answered with different content')
                return
            request = await self.store.one('SELECT * FROM input_requests WHERE request_id=?', (request_id,))
            future = self.input_waiters.get(request_id)
            if not request or not future or future.done():
                raise Conflict('Input request is no longer active')
            if request['kind'] == 'backend_input':
                answers = response.get('answers', {}) if isinstance(response, dict) else {}
                if not isinstance(answers, dict):
                    raise ValueError('answers must be an object')
                for question in request['options']:
                    answer = answers.get(question['id'], {})
                    value = answer.get('answers', []) if isinstance(answer, dict) else []
                    if not isinstance(value, list) or not value or not all(isinstance(a, str) and a.strip() for a in value):
                        raise ValueError('Every question requires an answer')
            elif request['kind'] == 'review':
                channel = self.review_channels.get(request_id)
                if isinstance(response, dict):
                    if channel is None:
                        raise Conflict('This approval is no longer active. Your draft is kept.')
                    self._review_revision(channel.state, response)
                    if response.get('decision') not in {'approved', 'changes_requested'} or not isinstance(response.get('message'), str):
                        raise ValueError('An approval decision and message are required')
                    if response['decision'] == 'changes_requested' and not response['message'].strip():
                        raise ValueError('Describe the changes you want')
                    self._review_answers(channel.state, response.get('answers', []))
                elif not isinstance(response, str) or not response.strip():
                    raise ValueError('A response is required')
                elif channel and channel.state['status'] == 'replying':
                    raise Conflict(f"{channel.state['author']['role']} is still replying. Your draft is kept.")
                elif channel and channel.state['revision'] > 1:
                    raise Conflict('The result changed. Approve the latest revision explicitly. Your draft is kept.', details={'revision': channel.state['revision']})
            elif request['kind'] == 'approval':
                if response not in ('approved', 'rejected'):
                    raise ValueError('An approval decision is required')
            elif not isinstance(response, str) or not response.strip():
                raise ValueError('A response is required')
            task = await self.store.task(request['task_id'])
            if not task:
                if ids:
                    raise Conflict('Attachments require a task-owned input request')
                if not await self.store.resolve_input(request_id, response):
                    raise Conflict('Input request was already answered')
                future.set_result(response)
                return
            mid = uuid.uuid4().hex
            async with self.store.transaction() as db:
                previous = await (await db.execute('SELECT fingerprint FROM task_messages WHERE input_request_id=?', (request_id,))).fetchone()
                if previous:
                    if previous['fingerprint'] != fingerprint:
                        raise Conflict('Input request was already answered with different content')
                    return
                text = response if isinstance(response, str) else json.dumps(response)
                if request['kind'] == 'review' and isinstance(response, dict):
                    text = f"Approved revision {response['revision']}" if response['decision'] == 'approved' else response['message']
                await self._insert_message(db, mid, task['task_id'], 'input_response',
                    text, None, fingerprint, request_id, response)
                await AttachmentService.active(db, task['workspace_id'], task['task_id'])
                if ids:
                    await self.orch.attachments.bind(db, task['task_id'], mid, task['workspace_id'], draft_id, ids)
                changed = await db.execute("UPDATE input_requests SET status='resolved',response_json=?,updated_at=? WHERE request_id=? AND status='pending'", (json.dumps(response), now(), request_id))
                if not changed.rowcount:
                    raise Conflict('Input request was already answered')
            # Preserve the backend answer schema. Resources are delivered by its
            # continuation mechanism, not by adding unsupported answer fields.
            future.set_result(response)

    async def shutdown(self):
        jobs = list(self.running.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        handlers = {handler for group in self.input_handlers.values() for handler in group}
        for handler in handlers:
            handler.cancel()
        await asyncio.gather(*handlers, return_exceptions=True)
