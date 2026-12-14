"""Read-only workflow progress and historical execution attempts."""

from orchestrator.workflows.graph import WAITING_FOR_HUMAN, WAITING_FOR_HUMAN_PHASE, SUCCESS


async def presentation(orch, task, workflow, agents, executions):
    if task['kind'] != 'workflow':
        return None
    definition = orch.workflows.get(workflow['workflow_name'] if workflow else task['settings'].get('workflow'))
    state = workflow['state'] if workflow else {}
    team = state.get('team', {})
    run_steps = [row for row in executions if workflow and row['run_id'] == workflow['run_id']]
    latest = {row['step_id']: row for row in run_steps if not row['parent_id']}
    current = state.get('current_step')
    run_status = workflow['status'] if workflow else None
    # A stopped run can retain its old wait marker. An actual pending approval
    # still counts while paused, as required by the built-in plan approval step.
    waiting = (run_status not in {'failed', 'interrupted', 'cancelled'}
               and (task['status'] == 'waiting_input'
                    or (run_status != 'paused'
                        and (state.get('phase') in {'waiting_for_plan_approval', WAITING_FOR_HUMAN_PHASE}
                             or bool(state.get(WAITING_FOR_HUMAN))))))
    # Executions belong to the run, even if its workflow name has been deleted
    # and recreated. Never let a replacement catalog entry erase that evidence.
    historical = {}
    if latest:
        name = workflow['workflow_name']
        revisions = await orch.store.rows(
            'SELECT definition_json,created_at FROM workflow_def_revisions WHERE name=? ORDER BY version', (name,))
        prior = [r for r in revisions if r['created_at'] <= workflow.get('created_at', '')]
        # Pre-migration runs predate their first stored template revision.
        template = next((r for r in revisions if r['definition'].get('settings', {}).get('template') == name), None)
        if template and workflow.get('created_at', '') < template['created_at']:
            revision = template  # Older shadow graphs were never used by Python runs.
        else:
            revision = prior[-1] if prior else revisions[0] if revisions else None
        if revision:
            historical = {n['id']: n for n in revision['definition'].get('nodes', [])}

    saved_next = state.get('checkpoint', {}).get('next_step', current)
    compatible = definition is not None and (not latest or saved_next == '__end__'
                                             or definition.get_step(saved_next) is not None)
    # First-seen execution order preserves loops without duplicating step rows.
    order = list(latest)
    if compatible and saved_next != '__end__':
        order += [step.step_id for step in definition.steps if step.step_id not in latest]
    progress = []
    for step_id in order:
        execution = latest.get(step_id)
        step = definition.get_step(step_id) if definition else None
        old = historical.get(step_id, {}) if execution else {}
        role = old.get('profile') if old else getattr(step, 'role', None)
        status = execution['status'] if execution else 'pending'
        if step_id == current:
            if waiting:
                status = 'waiting_input'
            elif run_status in {'failed', 'interrupted', 'cancelled', 'paused'}:
                status = run_status
        progress.append({'step_id': step_id,
                         'label': (old.get('label') or step_id) if old else (step.name if step else step_id), 'role': role,
                         'agent_id': execution.get('agent_id') if execution else team.get(role),
                         'status': status, 'current': step_id == current and run_status != 'completed'})
        if compatible and step and hasattr(step, 'node') and isinstance(getattr(step, 'table', None), dict):
            def label(target):
                resolved = definition.get_step(target) if target else None
                return (resolved.name if resolved else target) or None
            progress[-1]['routes'] = {status: label(step.table.get(status)) for status in step.allowed
                                      if status in step.table or status in SUCCESS}


    # A continuation keeps its run ID but starts a new team. Task status events
    # preserve attempt boundaries and stop reasons even after run state changes.
    events = await orch.store.rows("SELECT id,payload_json,created_at FROM task_events WHERE task_id=? AND kind='task/status' ORDER BY id", (task['task_id'],))
    attempts = []
    for event in events:
        payload = event['payload']
        if payload.get('phase') == 'Starting agents':
            attempts.append({'id': str(event['id']), 'started_at': event['created_at'],
                             'stopped_at': None, 'status': None, 'reason': None})
        elif attempts and payload.get('status') in {'failed', 'interrupted', 'cancelled', 'completed', 'waiting_input'}:
            attempts[-1].update(stopped_at=event['created_at'], status=payload['status'], reason=payload.get('phase'))
    history = []
    for index, attempt in enumerate(attempts[:-1]):
        end = attempts[index + 1]['started_at']
        evidence = [row for row in executions if attempt['started_at'] <= row['created_at'] < end]
        ids = {row['agent_id'] for row in evidence if row['agent_id']}
        ids.update(agent['agent_id'] for agent in agents
                   if agent['role'] in team and attempt['started_at'] <= agent['created_at'] < end)
        history.append({**attempt, 'agent_ids': sorted(ids),
                        'reason': attempt['reason'] or 'No stop reason was recorded.'})
    current_ids = set(team.values())
    recorded_ids = {aid for attempt in history for aid in attempt['agent_ids']}
    other = [agent['agent_id'] for agent in agents if agent['agent_id'] not in current_ids | recorded_ids]
    return {'steps': progress, 'agent_ids': sorted(current_ids), 'history': list(reversed(history)),
            'other_agent_ids': other}
