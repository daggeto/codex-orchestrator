"""Read-only failure presentation. Saved evidence, never model calls on GET."""
from orchestrator.api.scope import saved_variables
from orchestrator.fallback import USAGE_LIMIT_PAUSE, resume_label


def _committed(step):
    """Graph workflows name steps freely; a recorded commit is what proves code was written."""
    output = step.get('output') if isinstance(step.get('output'), dict) else {}
    inner = output.get('output') if isinstance(output.get('output'), dict) else output
    result = (inner.get('_graph') or {}).get(step['step_id']) or {}
    return bool((result.get('artifacts') or {}).get('commit'))


def presentation(task, run, steps):
    if task['status'] not in {'failed', 'interrupted', 'cancelled'}:
        return None
    state = run.get('state', {}) if run else {}
    variables = saved_variables(run) if run else {}
    current = [s for s in steps if not run or s['run_id'] == run['run_id']]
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
        category, problem, next_step = 'scope', 'This request needs a larger workflow.', 'Review Feature for the full approved request, or prepare a split into smaller tasks.'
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
    implemented = any(s['step_id'] in {'implement', 'revise', 'fix'} or _committed(s) for s in current)
    if task['status'] == 'cancelled':
        category, problem, next_step = 'cancelled', 'The task was cancelled.', 'Review retained work before choosing whether to restart.'
    progress = ('Existing files and saved outputs are retained.' if implemented or task['kind'] == 'agent' else
                'No implementation step was recorded. Saved planning and preparation are retained.')
    return {'run_id': run['run_id'] if run else None, 'category': category, 'problem': problem,
            'next_step': next_step, 'details': str(raw),
            'progress': progress}
