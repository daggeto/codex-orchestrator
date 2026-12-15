"""Questions a workflow step asks the person instead of failing or repeating itself.

``ask`` sends a free-text question; ``choose`` sends one radio question. Both
return None when no person can be asked (no task service, as in some tests) or
the request expires, so callers keep their old stop behavior in that case.

Scope escalations use ``scope_decision``: the task waits with the phase "Needs a
scope decision" and three choices, and is never marked failed for asking.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

STOP_ANSWERS = {'stop', 'cancel', 'end', 'abort'}
RETRY_ANSWERS = {'retry', 'continue', 'yes', 'ok'}

EXPAND, SPLIT, ACCEPT = 'expand', 'split', 'accept'
SCOPE_PHASE = 'Needs a scope decision'
SCOPE_CHOICES = {
    EXPAND: 'Fix it in this task',
    SPLIT: 'Split into a new task',
    ACCEPT: 'Accept and continue',
}


async def ask(ctx, prompt: str, *, phase: str | None = None, timeout: float | None = None) -> str | None:
    service = getattr(getattr(ctx, 'registry', None), 'task_service', None)
    if not service or not ctx.variables.get('task_id'):
        return None
    from orchestrator.workflows.engine import _execution
    try:
        answer = await service.request_input(ctx.variables['task_id'], prompt, execution_id=_execution.get(),
                                              timeout=timeout, **({'phase': phase} if phase else {}))
    except (TimeoutError, asyncio.TimeoutError):
        return None
    return answer if isinstance(answer, str) else None


def is_stop(answer: str | None) -> bool:
    return answer is None or answer.strip().lower().rstrip('.') in STOP_ANSWERS


def guidance(answer: str | None) -> str:
    """The free text in an answer, or '' when it is only a retry word."""
    text = (answer or '').strip()
    return '' if text.lower().rstrip('.') in RETRY_ANSWERS else text


async def choose(ctx, prompt: str, header: str, question: str, options: dict[str, str],
                 descriptions: dict[str, str], *, phase: str | None = None) -> tuple[str, str] | None:
    """Ask one radio question. Returns (option key, extra text) or None when nobody answered.

    A written answer that matches no option label comes back as the first
    option's key only if it starts with that label; otherwise it is returned as
    ('', text) so the caller can treat it as guidance."""
    service = getattr(getattr(ctx, 'registry', None), 'task_service', None)
    if not service or not ctx.variables.get('task_id'):
        return None
    from orchestrator.workflows.engine import _execution
    qid = 'decision'
    payload = [{'id': qid, 'header': header, 'question': question,
                'options': [{'label': options[key], 'description': descriptions.get(key, '')} for key in options]}]
    try:
        response = await service.request_input(ctx.variables['task_id'], prompt, kind='backend_input',
                                                execution_id=_execution.get(), options=payload, timeout=None,
                                                **({'phase': phase} if phase else {}))
    except (TimeoutError, asyncio.TimeoutError):
        return None
    text = _answer_text(response, qid)
    if text is None:
        return None
    for key, label in options.items():
        if text.strip().lower().startswith(label.lower()):
            return key, text.strip()[len(label):].strip(' .:-\n')
    return '', text.strip()


def _answer_text(response: Any, qid: str) -> str | None:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        answer = (response.get('answers') or {}).get(qid)
        values = answer.get('answers') if isinstance(answer, dict) else None
        if isinstance(values, list) and values:
            return '\n'.join(str(v) for v in values)
    return None


def scope_descriptions(during_validation: bool) -> dict[str, str]:
    if during_validation:
        return {
            EXPAND: 'Let the implementer make the larger repair in this task. Review and checks run again.',
            SPLIT: 'Start the larger repair as a separate task. This task finishes with these failures listed as handed off.',
            ACCEPT: 'Keep the scope as it is. This task finishes with these failures listed as accepted.',
        }
    return {
        EXPAND: 'Let the implementer make the larger change in this task. Review and checks still apply.',
        SPLIT: 'Start the work beyond this task as a separate task. This task continues with what fits.',
        ACCEPT: 'Keep the scope as it is. The implementer does what fits and lists what is left out.',
    }


async def scope_decision(ctx, where: str, report: str, *, during_validation: bool = False) -> dict[str, Any] | None:
    """Ask how to handle a scope escalation. Returns the saved decision, or None when nobody answered."""
    excerpt = report.strip()
    if len(excerpt) > 6000:
        excerpt = excerpt[:6000].rstrip() + '\n\n(Report shortened. The full text is in the conversation.)'
    prompt = (f'**Scope decision needed**\n\n{where} found that this work goes beyond the task\'s scope. '
              'The task is waiting for your choice; nothing has failed.\n\n'
              f'What the implementer reported:\n\n{excerpt}')
    picked = await choose(ctx, prompt, 'Scope', 'How should this task continue?', SCOPE_CHOICES,
                          scope_descriptions(during_validation), phase=SCOPE_PHASE)
    if picked is None:
        return None
    choice, note = picked
    if not choice:
        # A written answer that names no option is guidance for keeping the current scope.
        choice, note = ACCEPT, note
    decision = {'choice': choice, 'note': note, 'where': where, 'report': excerpt,
                'id': hashlib.sha256(json.dumps([where, excerpt, choice]).encode()).hexdigest()[:16]}
    ctx.variables['scope_decisions'] = [*(ctx.variables.get('scope_decisions') or []), decision]
    return decision


def scope_note(variables: dict[str, Any]) -> str:
    """Instructions for implementer and reviewer turns, from the person's scope decisions."""
    lines = []
    for decision in variables.get('scope_decisions') or []:
        choice = decision.get('choice')
        if choice == EXPAND:
            line = ('The person approved expanding this task to include the work you escalated. Do it in this '
                    'task and do not escalate the same work again.')
        elif choice == SPLIT:
            line = (f'The person moved the escalated work to a separate task ({decision["task_id"]}).'
                    if decision.get('task_id') else
                    'The person wants the escalated work split into a separate task; it could not be started '
                    'automatically, so name it under known issues.')
            line += ' Do only the part that fits this task, and do not escalate the same work again.'
        else:
            line = ('The person chose to keep the current scope. Do only what fits, using the smallest safe '
                    'alternative, list what is left out under known issues, and do not escalate the same work again.')
        if decision.get('note'):
            line += ' Their note: ' + decision['note']
        lines.append('- ' + line)
    return ('\n\nScope decisions from the person (these override earlier scope limits):\n' + '\n'.join(lines)) if lines else ''


async def start_split_task(ctx, decision: dict[str, Any], suggestions: list[dict[str, Any]] | None) -> str | None:
    """Start the escalated work as a separate task from repository Main. Returns its task id, or None."""
    service = getattr(getattr(ctx, 'registry', None), 'task_service', None)
    task_id = ctx.variables.get('task_id')
    if not service or not task_id:
        return None
    from orchestrator.workflows.scope import proposal_key
    store = service.store
    source = await store.task(task_id)
    if not source:
        return None
    destination = await store.one(
        "SELECT w.* FROM workspaces w JOIN workspaces source ON source.repository_id=w.repository_id "
        "WHERE source.workspace_id=? AND w.kind='main' AND w.status='active'", (source['workspace_id'],))
    if not destination:
        return None
    separate = [s for s in suggestions or [] if s.get('disposition') == 'separate']
    workflow = separate[0]['workflow'] if separate else 'feature'
    if separate:
        body = '\n\n'.join(f'## {s["title"]}\n\n{s["prompt"]}\n\nContext: {s["context"]}'
                           + (('\n\nSettle these first:\n' + '\n'.join('- ' + q for q in s['required_inputs']))
                              if s.get('required_inputs') else '') for s in separate)
    else:
        body = decision['report']
    prompt = ('This task holds work split out of another task because it went beyond that task\'s scope.\n\n'
              + body + '\n\nOriginal request of the source task:\n' + source['prompt']
              + '\n\nSource task: ' + task_id + '\nSource commit: ' + str(ctx.variables.get('task_commit') or ctx.variables.get('task_baseline') or 'unknown')
              + '\nThe source task continues with the part that fits it. Source changes are not copied here; '
                'inspect its commits if needed. Follow the repository validation policy. Do not push, publish, or merge.')
    key = proposal_key(task_id, ctx.run_id, 'split-' + decision['id'])
    previous = await store.one('SELECT task_id FROM tasks WHERE idempotency_key=?', (key,))
    if previous:
        return previous['task_id']
    settings = source.get('settings') or {}
    task = await service.submit(
        destination['workspace_id'], prompt, 'workflow',
        {'workflow': workflow, 'feedback_safety': settings.get('feedback_safety', False),
         'variables': {'create_mr': False}, 'scope_origin': {'task_id': task_id, 'run_id': ctx.run_id, 'suggestion_id': decision['id']}},
        isolation='always', idempotency_key=key, copy_from_task_id=task_id)
    return task['task_id']
