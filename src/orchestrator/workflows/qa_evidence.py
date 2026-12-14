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


# History is exempt only when it explicitly reports a successful retry for a
# command and cwd whose recovery is established by this pass's saved events.
_COMMAND_HISTORY_OUTPUTS = frozenset({'commands', 'permission_retry_evidence'})
_COMMAND_ENTRY = re.compile(r'^[ \t]*(?:[-*] )?(?i:(?:original )?command):[ \t]*([^\n]+)', re.M)


def _reported_field(label: str, value: str) -> str:
    """An entire labelled field, with optional Markdown quoting of its value."""
    return (r'^[ \t]*(?:[-*] )?(?i:' + label + r'):[ \t]*(?:'
            + re.escape(value) + r'|`' + re.escape(value) + r'`)[ \t]*$')


def active_permission_claim(data: dict, evidence: dict) -> bool:
    """Preserve permission claims unless matching events prove reported recovery."""
    recovered_entries = []
    for item in evidence['recovered_commands']:
        if not item['cwd'] or not item.get('original_output'):
            continue
        # A complete entry has an exact command/cwd header, the saved original
        # error, and its own retry outcome. No wildcard may span another claim.
        recovered_entries.append(re.compile(
            r'^[ \t]*(?:[-*] )?' + re.escape(item['command']) + r' \(cwd ' + re.escape(item['cwd'])
            + r'(?:, item ' + re.escape(item['original_item_id']) + r')?\) '
            + r'(?:initially )?failed with ' + re.escape(item['original_output'])
            + r'; (?:sandbox permissionRequest approved \(item '
            + re.escape(item['retry_item_id']) + r'\); )?approved retry (?:passed|succeeded)\.?(?=\s|$)', re.M))

    def remove_reported_recoveries(text):
        # Match complete literal histories before inspecting the remainder.
        # Their saved output can contain newlines and sentence punctuation.
        for pattern in recovered_entries:
            text = pattern.sub('', text)

        # Also accept labelled evidence; fields following the command may vary
        # in order without depending on the surrounding prose.
        # Command headers bound entries; a retry cannot consume a later command.
        headers = list(_COMMAND_ENTRY.finditer(text))
        for index in reversed(range(len(headers))):
            header = headers[index]
            end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
            entry = text[header.start():end]
            for item in evidence['recovered_commands']:
                if not item['cwd'] or not item.get('original_output'):
                    continue
                fields = [('(?:original )?command', item['command']), ('cwd', item['cwd']),
                          ('original item', item['original_item_id']), ('retry item', item['retry_item_id'])]
                if not all(len(re.findall(r'^[ \t]*(?:[-*] )?(?i:' + label + r'):[^\n]*$', entry, re.M)) == 1
                           and re.search(_reported_field(label, value), entry, re.M) for label, value in fields):
                    continue
                # Remove only verified metadata and the saved error itself.
                # Extra claims, even within this entry, remain for classification.
                output = re.escape(item['original_output'])
                output_fields = [
                    r'^[ \t]*(?i:original output):[ \t]*\n```(?:text)?\n' + output + r'\n```[ \t]*(?=\n|$)',
                    r'^[ \t]*(?i:original output):[ \t]*(?:\n)?' + output + r'(?=\n|$)',
                ]
                matches = [match for pattern in output_fields for match in re.finditer(pattern, entry, re.M)]
                if len(matches) == 1:
                    match = matches[0]
                    entry = entry[:match.start()] + entry[match.end():]
                for label, value in fields:
                    entry = re.sub(_reported_field(label, value), '', entry, flags=re.M)
                for value in ('approved', 'approved (item ' + item['retry_item_id'] + ')'):
                    entry = re.sub(_reported_field('permission request', value), '', entry, flags=re.M)
                break
            text = text[:header.start()] + entry + text[end:]
        return text

    def unresolved_history(value):
        if isinstance(value, dict):
            return any(permission_claim(str(key)) or unresolved_history(item)
                       for key, item in value.items())
        if isinstance(value, (list, tuple)):
            return any(unresolved_history(item) for item in value)
        text = value if isinstance(value, str) else repr(value)
        return permission_claim(remove_reported_recoveries(text))

    parts = [str(data.get('summary') or '')]
    for finding in data.get('findings') or []:
        if isinstance(finding, dict):
            text = str(finding.get('text') or '')
            if finding.get('severity') == 'note':
                if unresolved_history(text):
                    return True
            else:
                parts.append(text)
        else:
            parts.append(str(finding))
    for key, value in (data.get('outputs') or {}).items():
        if key in _COMMAND_HISTORY_OUTPUTS:
            if unresolved_history(value):
                return True
        else:
            parts.append(value if isinstance(value, str) else repr(value))
    if unresolved_history(data.get('artifacts') or {}):
        return True
    parts.extend(str(question) for question in data.get('questions') or [])
    return permission_claim('\n'.join(parts))


def permission_retry_evidence(events: list[dict], cwd: str | None) -> dict:
    """Require separate completed invocations and a command-scoped approval.

    Started/completed notifications for one item are never counted twice. Agent
    prose, hook summaries without command identity, and unrelated approvals are
    not evidence. Successful scoped retries resolve the original restriction for
    blocker classification. Unknown tool formats fail closed to a protocol stop.
    """
    commands, approvals, command_outputs = {}, [], {}
    for event in events:
        payload = event.get('payload') or {}
        item = payload.get('item') or {}
        kind = event['kind']
        if kind == 'item/completed' and item.get('type') == 'commandExecution':
            item_id = item.get('id')
            command = item.get('command')
            if not item_id or not isinstance(command, str) or not command.strip():
                continue
            command_outputs.setdefault(item_id, item.get('aggregatedOutput') or '')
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

    invocations = sorted(commands.values(), key=lambda command: command['event_id'])

    def scoped_approval(original, retry):
        if (retry['event_id'] <= original['event_id']
                or (retry['command'], retry['cwd']) != (original['command'], original['cwd'])):
            return None
        return next((approval for approval in approvals
            if original['event_id'] < approval['event_id'] < retry['event_id']
            and approval['cwd'] == retry['cwd']
            and (approval['item_id'] == retry['item_id']
                 or (not approval['item_id'] and approval['command'] == retry['command']))
            and approval['command'] in (None, retry['command'])), None)

    restricted = [command for command in invocations
                  if command['restricted'] and (command['exit_code'] not in (None, 0)
                                               or command['status'] in {'failed', 'declined'})]
    recovered, outstanding = [], []
    for original in restricted:
        retry = next((command for command in invocations
            if command['event_id'] > original['event_id']
            and (command['command'], command['cwd']) == (original['command'], original['cwd'])), None)
        approval = scoped_approval(original, retry) if retry else None
        if (approval and retry['exit_code'] == 0 and retry['status'] not in {'failed', 'declined'}):
            recovered.append({'command': original['command'], 'cwd': original['cwd'],
                              'original': original['event_id'], 'approval': approval['event_id'],
                              'retry': retry['event_id'], 'exit_code': 0,
                              'original_item_id': original['item_id'], 'retry_item_id': retry['item_id'],
                              'original_output': command_outputs[original['item_id']]})
        else:
            outstanding.append(original)
    pairs = []
    covered = set()
    for original in outstanding:
        if original['item_id'] in covered:
            continue
        for retry in outstanding:
            approval = scoped_approval(original, retry)
            if approval:
                pairs.append({'command': original['command'], 'cwd': original['cwd'],
                              'original': original['event_id'], 'approval': approval['event_id'],
                              'retry': retry['event_id'], 'exit_code': retry['exit_code']})
                covered.update((original['item_id'], retry['item_id']))
                break
    verified = bool(outstanding) and all(command['item_id'] in covered for command in outstanding)
    return {'verified': verified, 'commands': pairs, 'observed_commands': invocations,
            'recovered_commands': recovered, 'outstanding_commands': outstanding}


async def saved_permission_retry(ctx, after: int, threads: list[str]) -> dict:
    if not ctx.variables.get('task_id'):
        return permission_retry_evidence([], ctx.variables.get('cwd'))
    rows = await ctx.store.rows(
        'SELECT * FROM task_events WHERE task_id=? AND id>? AND thread_id IN ('
        + ','.join('?' for _ in threads) + ') ORDER BY id',
        (ctx.variables['task_id'], after, *threads))
    return permission_retry_evidence(rows, ctx.variables.get('cwd'))
