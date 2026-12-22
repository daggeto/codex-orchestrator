"""Recovery actions executed only by the current task owner under its lease."""
from __future__ import annotations

import asyncio
import json
import tempfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from orchestrator.state.models import now
from orchestrator.state.store import ThreadRecord
from orchestrator.roles.loader import RoleConfig
from orchestrator.workflows.merge_request import _run
from orchestrator.workflows.capture import RECAPTURE_LIMIT, capture_upstream, request_recapture
from orchestrator.workflows.graph import GraphNodeStep, blocked_fingerprint
from orchestrator.workflows.steps import AssignStep, ReviewStep, StepResult, task_snapshot


def evidence_blocked(step, ctx) -> bool:
    """True when a graph step after a capture stopped as blocked on that capture's result."""
    own = ((ctx.variables.get('_graph') or {}).get(getattr(step, 'step_id', '')) or {})
    return isinstance(step, GraphNodeStep) and own.get('status') == 'blocked' and bool(capture_upstream(step, ctx.variables))


def playwright_request(request) -> bool:
    text = json.dumps(request or {}).lower()
    return 'playwright' in text or 'chromium' in text


def review_route(workflow):
    """The step that gives repaired or retained source a fresh review, if the workflow has one."""
    for s in workflow.steps:
        if isinstance(s, ReviewStep) and s.role == 'reviewer' and not s.advisory:
            return s
        if isinstance(s, GraphNodeStep) and s.reviews and not s.caller and s.node.get('kind') != 'human':
            return s
    return None


def refresh_review_source(ctx, review, report, commit):
    """Point the review route at the recovered commit and drop its stale verdict.

    ``report`` is the repair report, or None when existing work only needs a fresh review.
    """
    if not isinstance(review, GraphNodeStep):
        if report is not None:
            ctx.variables[review.source_key] = ctx.variables['implementation']
        return
    results = dict(ctx.variables.get('_graph') or {})
    results.pop(review.step_id, None)
    for source in review.reviews:
        if source in results:
            prior = dict(results[source])
            if report is not None:
                prior['summary'] = (prior.get('summary') or '') + '\nWorkflow repair:\n' + report
            prior['artifacts'] = {**(prior.get('artifacts') or {}), 'commit': commit}
            results[source] = prior
    ctx.variables['_graph'] = results


async def source_repair(service, ctx, decision, incident, attempt, expected_snapshot):
    """Give bespoke assistant writes the same evidence-attempt lifecycle as implementers."""
    if not ctx.variables.get('_ux_policy_version'):
        return await _source_repair(service, ctx, decision, incident, attempt, expected_snapshot)
    from orchestrator.workflows.steps import Step
    from orchestrator.workflows.ux_contract import begin_attempt, finish_attempt, protocol, handoff
    class RepairStep(Step):
        role = 'implementer'
        output_key = 'implementation'

        async def execute(self, context):
            artifact = await begin_attempt(context, self, 'implementation_mapping')
            report, commit, stopped = await _source_repair(
                service, context, decision, incident, attempt, expected_snapshot,
                ux_instructions=protocol('implementation_mapping') + handoff(context))
            result = await finish_attempt(context, self, 'implementation_mapping', artifact,
                StepResult(True, {'implementation': report, 'task_commit': commit}))
            result.output['_stopped_repair_agents'] = [a.agent_id for a in stopped]
            return result
    result = await ctx.execute_step(RepairStep('recovery-source-repair'))
    ctx.variables.update({key: value for key, value in result.output.items() if key != '_stopped_repair_agents'})
    if not result.success:
        raise ValueError(result.error)
    stopped = [service.orch.registry.agents[aid] for aid in result.output['_stopped_repair_agents']
               if aid in service.orch.registry.agents]
    return result.output['implementation'], result.output['task_commit'], stopped


async def _source_repair(service, ctx, decision, incident, attempt, expected_snapshot, *, ux_instructions=''):
    from orchestrator.workflows.ux_contract import require_ux_ready
    if ctx.variables.get('_ux_policy_version'):
        require_ux_ready(ctx, 'workflow assistant source repair')
    root = Path(ctx.variables['task_worktree']).resolve()
    task = await ctx.store.task(ctx.variables['task_id'])
    workspace = await ctx.store.workspace_record(task['workspace_id'])
    lease = await ctx.store.one('SELECT * FROM workspace_leases WHERE workspace_id=? AND task_id=?', (workspace['workspace_id'], task['task_id']))
    if (root != Path(workspace['path']).resolve() or root != Path(ctx.variables['cwd']).resolve() or not lease
        or lease['owner_pid'] != service.orch.tasks.owner_pid or lease['owner_started'] != service.orch.tasks.owner_started):
        raise ValueError('Source repair requires ownership of the selected task checkout')
    stopped = []
    for member in list(service.orch.registry.agents.values()):
        if member.task_id == task['task_id'] and member.role.sandbox != 'read-only' and member.status.value != 'stopped':
            await service.orch.registry.stop_agent(member.agent_id)
            stopped.append(member)
    if await task_snapshot(ctx, require_clean=False) != expected_snapshot:
        raise ValueError('Checkout changed while stopping the previous writer; reassess retained work')
    paths = decision.get('repair_paths')
    if not isinstance(paths, list) or not 0 < len(paths) <= 64:
        raise ValueError('Source repair requires an explicit list of at most 64 files')
    for path in paths:
        if not isinstance(path, str) or Path(path).is_absolute() or not Path(path).parts:
            raise ValueError('Repair path is outside the selected checkout or is Git metadata')
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root) or (root / path).is_symlink():
            raise ValueError('Repair path is outside the selected checkout or is Git metadata')
        if '.git' in resolved.relative_to(root).parts:
            raise ValueError('Repair path is outside the selected checkout or is Git metadata')
    before = await task_snapshot(ctx)
    before_tree = await service.orch.merges.change_tree(str(root))
    staged_paths = set(filter(None, (await _run(str(root), 'git', 'diff', '--cached', '--name-only', '-z')).split('\0')))
    if not before:
        raise ValueError('A selected task checkout is required for source repair')
    role = deepcopy(service.orch.roles.get('workflow-assistant') or service.orch.roles['implementer'])
    role.name, role.sandbox, role.max_turn_seconds, role.approval_policy = 'workflow-assistant', 'workspace-write', 180, 'never'
    role.system_prompt = (
        'Repair the assigned development blocker within the existing request and saved plan. '
        'Edit only the explicitly allowed paths in the selected checkout. Preserve all user changes. '
        'Do not change task scope or behavior, run tests/checks, install dependencies, modify Git metadata, '
        'stage, commit, switch branches, create worktrees, reset, stash, fetch, push, or publish. '
        'Use relevant installed skills. Service code will verify and commit the edits and require fresh source review. '
        'If intent is ambiguous, report the required decision without calling user-input tools. Return a report of edits, evidence and blockers.')
    from orchestrator.fallback import usable_role
    agent = await service.orch.registry.create_agent(usable_role(role), task_id=ctx.variables['task_id'])
    try:
        async with asyncio.timeout(180):
            await service.orch.registry.start_agent(agent.agent_id)
            thread = await agent.start_thread(cwd=str(root))
            await ctx.store.save_thread(ThreadRecord(thread_id=thread.thread_id, agent_id=agent.agent_id, cwd=str(root), model=role.model))
            await ctx.store.write('UPDATE threads SET task_id=? WHERE thread_id=?', (ctx.variables['task_id'], thread.thread_id))
            await ctx.store.write('UPDATE recovery_attempts SET agent_id=?,thread_id=? WHERE incident_id=? AND attempt=?',
                (agent.agent_id, thread.thread_id, incident, attempt))
            result = await agent.send_message(thread.thread_id, json.dumps({
                'request': ctx.variables['task_description'], 'plan': ctx.variables.get('approved_plan') or ctx.variables.get('plan'),
                'ux_plan': ctx.variables.get('ux_assessment'), 'allowed_paths': paths,
                'blocker': decision['summary'], 'instructions': decision['next_action'],
            }) + service.skill_instructions(role.name, {'cwd': str(root), 'bug_description': decision['summary']}) + ux_instructions)
    finally:
        await service.orch.registry.stop_agent(agent.agent_id)
    for path in paths:
        if (root / path).is_symlink() or not (root / path).resolve().is_relative_to(root):
            raise ValueError('Repair introduced a symlink or changed path ownership; edits retained')
    if await _run(str(root), 'git', 'rev-parse', 'HEAD') != before or await _run(str(root), 'git', 'branch', '--show-current') != ctx.variables['task_branch']:
        raise ValueError('Checkout identity changed during repair; edits retained for inspection')
    tree = await service.orch.merges.change_tree(str(root))
    changed = set(filter(None, (await _run(str(root), 'git', 'diff', '--name-only', '-z', before_tree, tree)).split('\0')))
    if not result.ok or not changed or changed - set(paths):
        raise ValueError('Repair was incomplete, made no progress, or edited unassigned files. Edits retained. ' + (result.error or result.full_text)[-4000:])
    # Commit only the repair delta through a temporary index. Existing staged,
    # unstaged and untracked changes remain outside the repair commit.
    repaired_snapshot = await task_snapshot(ctx, require_clean=False)
    with tempfile.TemporaryDirectory(prefix='orch-repair-') as directory:
        index_file = str(Path(directory) / 'index')
        patch_file = Path(directory) / 'repair.patch'
        await _run(str(root), 'git', 'diff', '--binary', '--full-index',
                   '--output=' + str(patch_file), before_tree, tree)
        async def indexed(*args):
            return await _run(str(root), 'env', 'GIT_INDEX_FILE=' + index_file, 'git', *args)
        await indexed('read-tree', before)
        await indexed('apply', '--cached', str(patch_file))
        repair_tree = await indexed('write-tree')
        if (await task_snapshot(ctx, require_clean=False) != repaired_snapshot
            or await service.orch.merges.change_tree(str(root)) != tree):
            raise ValueError('Checkout changed before the repair commit; edits retained')
        commit = await _run(str(root), 'git', '-c', 'commit.gpgSign=false', 'commit-tree', repair_tree,
                            '-p', before, '-m', 'Repair workflow blocker')
        await _run(str(root), 'git', 'update-ref', 'HEAD', commit, before)
        # Update previously unstaged repair paths; retain existing staged entries.
        unstaged_paths = changed - staged_paths
        if unstaged_paths:
            await _run(str(root), 'git', '--literal-pathspecs', 'reset', '--quiet', commit, '--', *sorted(unstaged_paths))
    commit = await task_snapshot(ctx)
    return result.full_text, commit, stopped


async def failure_signature(ctx, step_id, error):
    """Same step, same error, same committed source: the identity of a failure worth comparing."""
    try:
        head = await task_snapshot(ctx, committed_only=True) if ctx.variables.get('task_worktree') else None
    except (OSError, RuntimeError, ValueError):
        head = None
    return blocked_fingerprint(step_id, error or '', head)


async def repeats_last_failure(ctx, step_id, signature):
    if not ctx.variables.get('task_id'):
        return False
    row = await ctx.store.one('SELECT evidence_json FROM workflow_recoveries WHERE task_id=? AND step_id=? '
                              'ORDER BY created_at DESC LIMIT 1', (ctx.variables['task_id'], step_id))
    return bool(row and isinstance(row.get('evidence'), dict) and row['evidence'].get('signature') == signature)


async def ask_unchanged(ctx, step, failure):
    """The step failed exactly as last time. Ask the person instead of retrying the same thing."""
    from orchestrator.workflows.decisions import ask, guidance, is_stop
    if not getattr(getattr(ctx, 'registry', None), 'task_service', None):
        return failure
    label = getattr(step, 'name', None) or step.step_id
    answer = await ask(ctx, (
        f'**{label} failed the same way again**\n\n'
        'It failed with the same error on the same commit as the last attempt. Nothing changed, '
        'so it was not retried automatically.\n\n'
        f'What is blocking it:\n\n{(failure.error or "No error was recorded.")[:3000]}\n\n'
        'Fix the cause and reply retry, or write guidance for the next attempt. '
        'Reply stop to end the run here.'))
    if is_stop(answer):
        return StepResult(False, output={**failure.output, '_developer_stopped': True}, error=failure.error)
    note = guidance(answer)
    if note:
        key = '_graph_guidance' if isinstance(step, GraphNodeStep) else '_retry_guidance'
        ctx.variables[key] = {**(ctx.variables.get(key) or {}), step.step_id: note}
    await ctx.persist()
    return await ctx.execute_step(step)


async def recover_step(service, ctx, workflow, step, failure):
    """Never replay an arbitrary step or grant a missing developer approval."""
    from orchestrator.fallback import is_limit_error
    if is_limit_error(failure.error or '') or failure.output.get('_developer_stopped'):
        # A usage limit is not a blocker an assistant can fix, and its turn would hit the same limit.
        # A person who chose to stop a blocked node has already decided.
        return failure
    if failure.output.get('_setup_stop'):
        # A failed environment check (screenshot capture can't run here) states its own fix.
        # An assessment turn can't install or reconfigure anything, so the person gets it directly.
        return failure
    if failure.output.get('ux_gate_failure') or ctx.variables.get('ux_gate_failure'):
        # This is an explicit planning/protocol boundary, never a repairable source defect.
        return failure
    qa_stop = failure.output.get('qa_permission_stop') or ctx.variables.get('qa_permission_stop')
    if (isinstance(qa_stop, dict) and qa_stop.get('step') == step.step_id
            and isinstance(step, GraphNodeStep) and step.role == 'qa'):
        # The graph already checked persisted tool events. Do not let a generic
        # assessment turn an unverified QA claim into an infrastructure diagnosis,
        # including recovery that reconstructs a failure without its output.
        failure.output['qa_permission_stop'] = qa_stop
        failure.error = qa_stop['reason'] + ' ' + qa_stop['action']
        await service.assess(ctx, step.step_id, failure.error or 'QA stopped',
            {'boundary': 'graph_checks', 'executor': 'src/orchestrator/workflows/graph.py',
             'qa_permission_stop': qa_stop})
        return failure
    if ctx.variables.get('validation_stop'):
        # Final QA owns its own bounded repair policy and explicit continuation.
        await service.assess(ctx, step.step_id, failure.error or 'Validation stopped', {'boundary': 'validation_stop'})
        return failure
    signature = await failure_signature(ctx, step.step_id, failure.error)
    if await repeats_last_failure(ctx, step.step_id, signature):
        # No identical retries: the same failure on the same commit needs a person, not another attempt.
        return await ask_unchanged(ctx, step, failure)
    snapshot = await task_snapshot(ctx, require_clean=False)
    execution = ({'executor': 'src/orchestrator/workflows/graph.py', 'node': step.node}
                 if isinstance(step, GraphNodeStep) else {})
    decision = await service.assess(ctx, step.step_id, failure.error or 'Step failed',
        {'boundary': 'step_failure', 'snapshot': snapshot, 'signature': signature, **execution}, allow_repair=True)
    incident = decision['incident_id']
    row = await ctx.store.one('SELECT * FROM workflow_recoveries WHERE incident_id=?', (incident,))
    if row['attempts'] > 1 or row['status'] in {'recovered', 'replanning', 'awaiting_approval', 'superseded'}:
        return failure  # A saved repair is evidence, never permission to replay it.
    started = datetime.fromisoformat(row['created_at'])
    remaining = 600 - (datetime.now(timezone.utc) - started).total_seconds()
    review = review_route(workflow)
    role_name = getattr(step, 'role', None)
    current_agent = ctx.get_agent_for_role(role_name) if role_name else None
    task = await ctx.store.task(ctx.variables['task_id']) if ctx.variables.get('task_id') else None
    configured = (task['settings'].get('roles') or {}).get(role_name) if task and role_name else None
    role_config = current_agent.role if current_agent else RoleConfig(**configured) if configured else service.orch.roles.get(role_name)
    safe_retry = ((isinstance(step, (AssignStep, ReviewStep)) or (isinstance(step, GraphNodeStep) and not step.sub_steps))
                  and role_name != 'implementer'
                  and role_config is not None and role_config.sandbox == 'read-only') or (
                      getattr(step, 'recovery_retry_safe', False) and ctx.variables.get('workspace_resolved') and ctx.variables.get('task_id'))
    result = failure
    try:
        async with asyncio.timeout(max(0, remaining)):
            current_snapshot = await task_snapshot(ctx, require_clean=False)
            reassessed = current_snapshot != snapshot
            if reassessed:
                # A late write invalidates the diagnosis, not the retained work.
                # Refresh once within the original incident's time/action budget.
                previous_incident = incident
                await ctx.store.write("UPDATE workflow_recoveries SET status='superseded',updated_at=? WHERE incident_id=?",
                    (now(), previous_incident))
                snapshot = current_snapshot
                decision = await service.assess(ctx, step.step_id, failure.error or 'Step failed',
                    {'boundary': 'step_failure', 'snapshot': snapshot, 'signature': signature, **execution,
                     'supersedes': previous_incident}, allow_repair=True)
                incident = decision['incident_id']
                row = await ctx.store.one('SELECT * FROM workflow_recoveries WHERE incident_id=?', (incident,))
                if row['attempts'] > 1 or row['status'] in {'recovered', 'replanning', 'awaiting_approval', 'superseded'}:
                    raise ValueError('Recovery was already attempted; inspect the saved result before continuing')
            # A refreshed diagnosis consumes one of the three allowed actions.
            for attempt in range(2, 3 if reassessed else 4):
                if await task_snapshot(ctx, require_clean=False) != snapshot:
                    raise ValueError('Checkout is still changing after recovery assessment; stop other writers before retrying recovery')
                kind = decision['decision']
                if kind not in {'repair', 'review', 'retry', 'install', 'replan', 'recapture'}:
                    break
                if kind in {'retry', 'review'} and evidence_blocked(step, ctx):
                    # The step already judged this capture and blocked on it; judging the same
                    # screenshots again cannot change the answer. Retake them instead.
                    kind = decision['decision'] = 'recapture'
                if kind == 'replan':
                    gate = next((s for s in workflow.steps if s.__class__.__name__ == 'PlanApprovalStep'), None)
                    if not gate or 'plan' not in gate.targets:
                        raise ValueError('This workflow has no developer-approved technical replanning route')
                    plan = ctx.variables.get('plan_approval')
                    if not plan:
                        raise ValueError('No saved plan is available to refresh')
                    plan.update(status='rerouting', error=None)
                    ctx.variables.update(approved_plan='', planning_feedback=decision['summary'] + '\n' + decision['next_action']
                        + '\nCurrent developer draft:\n' + plan['markdown'], planning_targets=list(gate.targets))
                    result = StepResult(True, next_step='plan')
                    break
                if kind == 'retry' and not safe_retry:
                    raise ValueError('The failed operation may have side effects; inspect its effects before an explicit Continue')
                if kind in {'repair', 'review'}:
                    if workflow.ux_policy_version:
                        from orchestrator.workflows.ux_contract import require_ux_ready
                        require_ux_ready(ctx, 'workflow recovery source repair/review')
                    if review is None or not ctx.variables.get('task_worktree'):
                        raise ValueError('Source repair requires a selected checkout and a reviewer route')
                    if (ctx.variables.get('_requires_plan_approval') or any(s.__class__.__name__ == 'PlanApprovalStep' for s in workflow.steps)) and (ctx.variables.get('plan_approval') or {}).get('status') != 'approved':
                        raise ValueError('Developer approval is required before any source repair')
                await ctx.store.write('INSERT INTO recovery_attempts (incident_id,attempt,status,action,started_at) VALUES (?,?,?,?,?)',
                    (incident, attempt, 'working', kind, now()))
                await ctx.store.write("UPDATE workflow_recoveries SET attempts=?,status='working',updated_at=? WHERE incident_id=?", (attempt, now(), incident))
                report = ''
                try:
                    if kind == 'install' and playwright_request(decision.get('install_request')):
                        # The service owns the shared Playwright; an isolated agent install can't reach it.
                        from orchestrator.workflows import playwright_tools
                        from orchestrator.workflows.ux_evidence import data_dir
                        module, reason = await playwright_tools.prepare(data_dir(ctx))
                        if module is None:
                            raise ValueError(reason)
                        report = 'Shared Playwright is ready at ' + str(module)
                        decision['decision'] = 'recapture' if capture_upstream(step, ctx.variables) else 'retry'
                    elif kind == 'install':
                        ready, report = await service.install_capability(incident, decision.get('install_request'), attempt)
                        if not ready:
                            raise ValueError(report)
                        ctx.variables['_recovery_capabilities'] = report
                        service.activate_capabilities(report)
                        decision['decision'] = 'retry'
                    elif kind == 'recapture':
                        captures = capture_upstream(step, ctx.variables)
                        if not captures:
                            raise ValueError('This step has no capture step before it to run again')
                        named = (((ctx.variables.get('_graph') or {}).get(step.step_id) or {}).get('next') or '').strip()
                        target, capture = next(((nid, c) for nid, c in captures if nid == named), captures[0])
                        update = request_recapture(ctx.variables, step.step_id, target,
                                                   decision['summary'] + '\n' + decision['next_action'],
                                                   capture.get('commit'), extra=1)
                        if update is None:
                            raise ValueError(f'Capture already ran {RECAPTURE_LIMIT + 1} times on this commit without '
                                             'usable screenshots. Check the capture problems in its result, take the '
                                             'missing screenshots yourself or fix the capture setup, then Continue.')
                        report = f'Capture {target} runs again on the same commit'
                        result = StepResult(True, output=update, next_step=target)
                    elif kind == 'repair':
                        report, commit, stopped = await source_repair(service, ctx, decision, incident, attempt, snapshot)
                        decision['repair_commit'] = commit
                        ctx.variables.setdefault('_recovery_prior_evidence', []).append({key: value for key, value in ctx.variables.items() if key.startswith(('review_', 'validation_'))})
                        for key in list(ctx.variables):
                            if key.startswith(('review_', 'validation_')) or key == 'completion_reviewed_sha':
                                ctx.variables.pop(key, None)
                        ctx.variables.update(implementation=ctx.variables.get('implementation', '') + '\nWorkflow repair:\n' + report,
                                             _recovery_review_commit=commit, task_commit=commit)
                        refresh_review_source(ctx, review, report, commit)
                        if ctx.variables.get('_recovery_pre_failure_mr_status') == 'prepared':
                            ctx.variables['mr_status'] = 'prepared'
                        result = StepResult(True, next_step=review.step_id)
                        for member in stopped:
                            ctx._attached = {key for key in ctx._attached if not key.startswith(member.role.name + ':')}
                            await service.orch.registry.start_agent(member.agent_id)
                    elif kind == 'review':
                        commit = await task_snapshot(ctx)
                        if not commit:
                            raise ValueError('Fresh review requires a selected checkout')
                        for key in list(ctx.variables):
                            if key.startswith('review_') or key == 'completion_reviewed_sha':
                                ctx.variables.pop(key, None)
                        ctx.variables.update(task_commit=commit, _recovery_review_commit=commit)
                        refresh_review_source(ctx, review, None, commit)
                        decision['repair_commit'] = commit
                        report = 'Existing commit retained; fresh source review requested at ' + commit
                        if ctx.variables.get('_recovery_pre_failure_mr_status') == 'prepared':
                            ctx.variables['mr_status'] = 'prepared'
                        result = StepResult(True, next_step=review.step_id)
                    else:
                        if role_name and not ctx.get_agent_for_role(role_name):
                            if role_config is None or role_config.sandbox != 'read-only':
                                raise ValueError('A missing writable agent requires the normal implementation path')
                            members = service.orch.registry.get_agents_by_role(role_name, ctx.variables.get('task_id'))
                            agent = members[0] if members else await service.orch.registry.create_agent(deepcopy(role_config), task_id=ctx.variables.get('task_id'))
                            await service.orch.registry.start_agent(agent.agent_id)
                            ctx._attached = {key for key in ctx._attached if not key.startswith(role_name + ':')}
                        before = await task_snapshot(ctx, require_clean=False)
                        result = await ctx.execute_step(step)
                        if result.success and result.next_step and result.next_step != '__end__' and workflow.get_step(result.next_step) is None:
                            result = StepResult(False, output=result.output, error='Retry returned an unknown branch target: ' + result.next_step)
                        report = json.dumps({'success': result.success, 'error': result.error, 'output': result.output})
                        if await task_snapshot(ctx, require_clean=False) != before:
                            raise ValueError('Read-only retry changed the checkout; inspect retained changes')
                    await ctx.store.write('UPDATE recovery_attempts SET status=?,report=?,finished_at=? WHERE incident_id=? AND attempt=?',
                        ('completed' if kind == 'install' or result.success else 'failed', report, now(), incident, attempt))
                except BaseException as exc:
                    await ctx.store.write('UPDATE recovery_attempts SET status=?,report=?,finished_at=? WHERE incident_id=? AND attempt=?',
                        ('interrupted' if isinstance(exc, asyncio.CancelledError) else 'failed', str(exc), now(), incident, attempt))
                    raise
                if result.success or kind != 'install':
                    break  # No repeated identical retries or repair loops.
    except asyncio.CancelledError:
        decision.update(decision='input', summary='Recovery interrupted; inspect retained work before continuing.')
        raise
    except (ValueError, OSError, RuntimeError, TimeoutError, KeyError, TypeError) as exc:
        result = failure
        # The brief described the first diagnosis. The attempt that followed failed for its own reason.
        decision.pop('brief', None)
        decision.update(decision='input', summary=str(exc), next_action='Inspect the saved attempts and retained checkout changes, then retry recovery or Continue.')
    finally:
        decision.update(incident_id=incident)
        status = ('repair_applied' if decision.get('repair_commit') else 'replanning' if decision['decision'] == 'replan' else 'recovered') if result.success else 'needs_input'
        if result.success:
            decision['next_action'] = 'Continue from ' + str(result.next_step or step.step_id) + '; required approval and validation gates still apply.'
        await ctx.store.write('UPDATE workflow_recoveries SET status=?,result_json=?,updated_at=? WHERE incident_id=?',
            (status, json.dumps(decision), now(), incident))
        await ctx.persist()
    return result
