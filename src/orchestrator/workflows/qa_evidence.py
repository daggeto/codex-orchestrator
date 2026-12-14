"""Verify QA permission retries from this pass's persisted tool events."""
from __future__ import annotations

import re


_RESTRICTION = re.compile(
    r'sandbox|\bpermissions?\b|permissionerror|operation not permitted|'
    r'\beperm\b|\beacces\b|approval (?:denied|unavailable)', re.I)
_COMMAND_RESTRICTION = re.compile(
    r'PermissionError|permission denied|operation not permitted|\beperm\b|\beacces\b|'
    r'(?:insufficient|missing|denied|lack(?:s|ing)?).{0,80}\bpermissions?\b|'
    r'\bpermissions?\b.{0,80}(?:denied|insufficient|restrict|block)|'
    r'sandbox.{0,80}(?:denied|restrict|block)|(?:denied|restrict|block).{0,80}sandbox', re.I)


def permission_claim(text: str) -> bool:
    return bool(_RESTRICTION.search(text))


def permission_retry_evidence(events: list[dict], cwd: str | None) -> dict:
    """Require separate completed invocations and a command-scoped approval.

    Started/completed notifications for one item are never counted twice. Agent
    prose, hook summaries without command identity, and unrelated approvals are
    not evidence. Unknown tool formats fail closed to a protocol stop.
    """
    commands, approvals = {}, []
    for event in events:
        payload = event.get('payload') or {}
        item = payload.get('item') or {}
        kind = event['kind']
        if kind == 'item/completed' and item.get('type') == 'commandExecution':
            item_id = item.get('id')
            command = item.get('command')
            if not item_id or not isinstance(command, str) or not command.strip():
                continue
            commands.setdefault(item_id, {
                'item_id': item_id, 'event_id': event['id'], 'command': command,
                'cwd': item.get('cwd') or cwd, 'exit_code': item.get('exitCode'),
                'status': item.get('status'),
                'restricted': bool(_COMMAND_RESTRICTION.search(item.get('aggregatedOutput') or '')),
            })
        elif kind == 'item/commandExecution/requestApproval':
            # A request itself proves the scoped retry was attempted, including
            # a refused request. A second restricted invocation is still needed.
            approvals.append({'event_id': event['id'], 'item_id': payload.get('itemId'),
                              'command': payload.get('command'), 'cwd': payload.get('cwd') or cwd})
        elif kind == 'item/autoApprovalReview/completed':
            action = payload.get('action') or {}
            if action.get('type') != 'command':
                continue
            approvals.append({'event_id': event['id'], 'item_id': payload.get('targetItemId'),
                              'command': action.get('command'), 'cwd': action.get('cwd') or cwd})

    restricted = [command for command in commands.values()
                  if command['restricted'] and (command['exit_code'] not in (None, 0)
                                               or command['status'] in {'failed', 'declined'})]
    pairs = []
    covered = set()
    for original in restricted:
        if original['item_id'] in covered:
            continue
        for retry in restricted:
            if (retry['event_id'] <= original['event_id']
                    or (retry['command'], retry['cwd']) != (original['command'], original['cwd'])):
                continue
            approval = next((approval for approval in approvals
                if original['event_id'] < approval['event_id'] < retry['event_id']
                and approval['cwd'] == retry['cwd']
                and (approval['item_id'] == retry['item_id']
                     or (not approval['item_id'] and approval['command'] == retry['command']))
                and approval['command'] in (None, retry['command'])), None)
            if approval:
                pairs.append({'command': original['command'], 'cwd': original['cwd'],
                              'original': original['event_id'], 'approval': approval['event_id'],
                              'retry': retry['event_id'], 'exit_code': retry['exit_code']})
                covered.update((original['item_id'], retry['item_id']))
                break
    verified = bool(restricted) and all(command['item_id'] in covered for command in restricted)
    return {'verified': verified, 'commands': pairs, 'observed_commands': list(commands.values())}


async def saved_permission_retry(ctx, after: int, threads: list[str]) -> dict:
    if not ctx.variables.get('task_id'):
        return permission_retry_evidence([], ctx.variables.get('cwd'))
    rows = await ctx.store.rows(
        'SELECT * FROM task_events WHERE task_id=? AND id>? AND thread_id IN ('
        + ','.join('?' for _ in threads) + ') ORDER BY id',
        (ctx.variables['task_id'], after, *threads))
    return permission_retry_evidence(rows, ctx.variables.get('cwd'))
