"""Read-only failure presentation. Saved evidence, never model calls on GET."""
from orchestrator.api.scope import saved_variables
from orchestrator.fallback import USAGE_LIMIT_PAUSE, resume_label


def _committed(step):
    """Graph workflows name steps freely; a recorded commit is what proves code was written."""
    output = step.get('output') if isinstance(step.get('output'), dict) else {}
    inner = output.get('output') if isinstance(output.get('output'), dict) else output
    result = (inner.get('_graph') or {}).get(step['step_id']) or {}
    return bool((result.get('artifacts') or {}).get('commit'))


def _requires_planning(record):
    applicability = record.get('applicability')
    applicability = applicability if isinstance(applicability, dict) else {}
    question = record.get('material_question')
    return (record.get('impact') in ('material', 'unresolved')
            or applicability.get('impact') in ('material', 'unresolved')
            or isinstance(question, str) and bool(question.strip()))


def _gate_record(variables):
    gate = variables.get('ux_gate_failure')
    gate = gate if isinstance(gate, dict) else {}
    contract = variables.get('ux_contract')
    contract = contract if isinstance(contract, dict) else {}
    artifacts = contract.get('artifacts')
    if not gate.get('owning_step') or not isinstance(artifacts, list):
        return {}
    # The latest owning attempt is authoritative, even if its record is missing.
    matched = next((artifact for artifact in reversed(artifacts) if isinstance(artifact, dict)
                    and artifact.get('step_id') == gate['owning_step']), {})
    record = matched.get('record')
    return record if isinstance(record, dict) and _requires_planning(record) else {}


def _planning_stop(variables):
    gate = variables.get('ux_gate_failure')
    return isinstance(gate, dict) and (bool(gate.get('requires_planning'))
                                      or _requires_planning(_gate_record(variables)))


def _recorded_reason(variables):
    if not _planning_stop(variables):
        return ''
    record = _gate_record(variables)
    applicability = record.get('applicability')
    applicability = applicability if isinstance(applicability, dict) else {}
    contract = variables.get('ux_contract')
    contract = contract if isinstance(contract, dict) else {}
    fallback = contract.get('applicability')
    fallback = fallback if isinstance(fallback, dict) and fallback.get('impact') in ('material', 'unresolved') else {}
    for value in (record.get('material_question'), record.get('rationale'),
                  applicability.get('rationale'), fallback.get('rationale')):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


def _workflow_label(name):
    return name.replace('-', ' ').capitalize()


def presentation(task, run, steps):
    if task['status'] not in {'failed', 'interrupted', 'cancelled'}:
        return None
    state = run.get('state', {}) if run else {}
    variables = saved_variables(run) if run else {}
    current = [s for s in steps if not run or s['run_id'] == run['run_id']]
    implemented = any(s['step_id'] in {'implement', 'revise', 'fix'} or _committed(s) for s in current)
    label = _workflow_label(run['workflow_name'] if run else 'selected')
    failed = 'the saved step'
    raw = state.get('error') or task.get('phase') or 'No failure cause was recorded.'
    scope = bool(variables.get('scope_suggestions') or variables.get('scope_suggestions_error')
                 or variables.get('ux_gate_failure')
                 or 'scope' in str(variables.get('checkpoint_reason', '')).lower()
                 or 'SCOPE_ESCALATION' in str(variables.get('feedback_plan', '')))
    category, problem, next_step = 'unknown', 'The task stopped before finishing.', 'Review the saved details and choose an available recovery action.'
    if state.get('phase') == USAGE_LIMIT_PAUSE:
        pause = variables.get('_usage_pause') or {}
        until = resume_label(pause.get('resume_at'))
        category, problem = 'limit', f'Paused until {until}.'
        next_step = (f'Every available provider hit its usage limit. The task continues on its own at {until} '
                     'from the paused step. Choose Continue from saved step to retry sooner.')
        raw = pause.get('reason') or raw
    elif scope:
        ux = _planning_stop(variables)
        problem = (f"Stopped {'during' if implemented else 'before'} implementation: this request includes UI changes that the {label} workflow can't plan."
                   if ux else f"This request is bigger than the {label} workflow can handle.")
        category, next_step = 'scope', 'Review Feature for the full approved request, or prepare a split into smaller tasks.'
    elif variables.get('validation_stop'):
        category, problem, next_step = 'validation', 'Validation could not finish successfully.', 'Review failed checks and environment blockers before continuing validation.'
    elif 'iteration' in str(raw).lower() or 'step budget' in str(raw).lower():
        category, problem, next_step = 'budget', 'The workflow used its step allowance.', 'Review the saved checkpoint and the allowance needed to continue.'
    elif task['status'] == 'interrupted':
        category, problem, next_step = 'interrupted', 'Execution was interrupted.', 'Review the saved checkpoint before continuing.'
    elif task['kind'] == 'workflow' and (not current or str(state.get('current_step', '')).startswith('prepare')):
        category, problem, next_step = 'preparation', 'The task could not start its next stage.', 'Review the recorded blocker and available recovery options.'
    elif any(s.get('agent_id') and s['status'] == 'failed' for s in current):
        failed = next(s['step_id'] for s in reversed(current) if s.get('agent_id') and s['status'] == 'failed')
        category, problem = 'agent', 'An agent could not complete its assigned step.'
        next_step = (f'Choose Continue from saved step to retry {failed}. Completed steps and their outputs are kept. '
                     'Start over only if you want a new task that runs every step again.')
    if task['status'] == 'cancelled':
        category, problem, next_step = 'cancelled', 'The task was cancelled.', 'Review retained work before choosing whether to restart.'
    progress = ('Existing files and saved outputs are retained.' if implemented or task['kind'] == 'agent' else
                'No implementation step was recorded. Saved planning and preparation are retained.')
    reasons = {
        'scope': f"The {label} workflow can't plan this request as written.",
        'validation': "One or more checks failed or couldn't run here.",
        'budget': 'The workflow reached the maximum number of steps it can run.',
        'interrupted': 'The run stopped before this step finished, for example after a service restart.',
        'agent': f'The agent working on {failed} stopped with an error.',
        'limit': 'Every available AI provider reached its usage limit.',
        'preparation': "Orch couldn't set up the next stage.",
        'cancelled': 'The run was cancelled.',
        'unknown': 'No specific reason was recorded.',
    }
    recorded = _recorded_reason(variables) if category == 'scope' else ''
    return {'run_id': run['run_id'] if run else None, 'category': category, 'problem': problem,
            'next_step': next_step, 'details': str(raw),
            'progress': progress, 'implemented': implemented,
            'reason': recorded or reasons[category], 'reason_source': 'recorded' if recorded else 'category'}
