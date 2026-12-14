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
    progress = []
    if definition is None:
        name = workflow['workflow_name'] if workflow else task['settings'].get('workflow')
        revisions = await orch.store.rows('SELECT definition_json FROM workflow_def_revisions WHERE name=? ORDER BY version', (name,))
        labels = {}
        for revision in revisions:
            labels.update({n['id']: n.get('label') or n['id'] for n in revision['definition'].get('nodes', [])})
        for step_id, execution in latest.items():
            progress.append({'step_id': step_id, 'label': labels.get(step_id, step_id),
                             'role': None, 'agent_id': execution.get('agent_id'),
                             'status': execution['status'], 'current': step_id == current and run_status != 'completed'})
    for step in definition.steps if definition else []:
        execution = latest.get(step.step_id)
        status = execution['status'] if execution else 'pending'
        if step.step_id == current:
            if waiting:
                status = 'waiting_input'
            elif workflow['status'] in {'failed', 'interrupted', 'cancelled', 'paused'}:
                status = workflow['status']
        progress.append({'step_id': step.step_id, 'label': step.name, 'role': getattr(step, 'role', None),
                         'agent_id': team.get(getattr(step, 'role', None)), 'status': status,
                         'current': step.step_id == current and workflow['status'] != 'completed'})
        if hasattr(step, 'node') and isinstance(getattr(step, 'table', None), dict):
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
