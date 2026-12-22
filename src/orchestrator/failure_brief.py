"""A short, structured account of a stopped step for the task page.

The workflow assistant writes it next to its full assessment. It is presentation
only: a missing or malformed brief never affects the recovery decision, and
nothing here authorizes an action.
"""

MAX_ITEMS = 4
ACTIONS = ('terminal', 'assistant', 'continue')

INSTRUCTIONS = (
    'Also include brief, a short version a person can read in ten seconds: '
    '{headline, causes: [{title, detail}], steps: [{title, detail, action}], restart_from}. '
    'headline says what stopped, in at most 12 words. '
    'causes lists each separate reason, at most 4, most important first. '
    'steps lists what the person should do in order, at most 4, without the final step of continuing the workflow. '
    'Each title is one plain sentence of at most 14 words, and each detail is at most 2 short sentences with '
    'the exact command, file or name needed. Leave detail empty when the title is enough. '
    'action is terminal when the step is done in a shell, assistant when an agent can do it for them, or null. '
    'restart_from is the step id the workflow should continue from, or null for the step that stopped. '
    'Use everyday words in the brief, with no commit hashes, log output or em dashes. '
)


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    text = ' '.join(value.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def _items(value, *, action=False):
    items = []
    for entry in value if isinstance(value, list) else []:
        entry = {'title': entry} if isinstance(entry, str) else entry
        if not isinstance(entry, dict):
            continue
        title = _text(entry.get('title'), 160)
        if not title:
            continue
        item = {'title': title, 'detail': _text(entry.get('detail'), 320)}
        if action:
            item['action'] = entry.get('action') if entry.get('action') in ACTIONS else None
        items.append(item)
    return items[:MAX_ITEMS]


def normalize_brief(value, step_ids=()):
    """Return a bounded brief, or None when there is nothing worth showing."""
    if not isinstance(value, dict):
        return None
    causes, steps = _items(value.get('causes')), _items(value.get('steps'), action=True)
    if not causes:
        return None
    restart = value.get('restart_from')
    return {'headline': _text(value.get('headline'), 120), 'causes': causes, 'steps': steps,
            'restart_from': restart if isinstance(restart, str) and restart in step_ids else None}
