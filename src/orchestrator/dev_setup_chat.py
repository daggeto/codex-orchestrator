"""Read-only infrastructure chat with explicit, validated file proposals."""
from __future__ import annotations

import asyncio
from pathlib import Path
import re
import tempfile

from orchestrator.builder_assistant import AssistantError, TIMEOUT_SECONDS, _clean_messages, _command, _reply_text, _run
from orchestrator.dev_setup import COMPOSE, active_worktree, compose_config, list_files, read_file, resolve_in, services_from_config, validate_files
from orchestrator.docker_runner import log_tail

ROLE = 'dev-environment'
FENCE = 'dev-setup'
CLAUDE_TOOLS = 'Read,Grep,Glob'
_OPEN = re.compile(r'^(`{3,}|~{3,})[ \t]*dev-setup[ \t]*$', re.MULTILINE)


def split_setup(text):
    opening = _OPEN.search(text)
    if not opening:
        return text.strip(), None, None
    rest = text[opening.end():]
    closes = list(re.finditer(r'^' + re.escape(opening.group(1)) + r'[ \t]*$', rest, re.MULTILINE))
    if not closes:
        return text.strip(), None, 'The dev-setup block is missing its closing fence.'
    close = closes[-1]
    inner = rest[:close.start()].strip('\n')
    sections = list(re.finditer(r'^=== (.+?) ===[ \t]*$', inner, re.MULTILINE))
    visible = (text[:opening.start()] + rest[close.end():]).strip()
    if not sections or inner[:sections[0].start()].strip():
        return visible, None, 'Expected file sections headed by === path ===.'
    files = [{'path': section.group(1), 'content': inner[section.end():sections[i + 1].start() if i + 1 < len(sections) else len(inner)].strip('\n') + '\n'}
             for i, section in enumerate(sections)]
    return visible, files, None


async def check_files(checkout, files):
    problems, warnings = [], []
    try:
        validate_files(checkout, files)
    except (ValueError, OSError) as exc:
        return [], [{'path': '', 'message': str(exc)}], []
    checked = []
    for row in files:
        exists = resolve_in(checkout, row['path']).exists()
        checked.append({**row, 'exists': exists, 'changed': exists and read_file(checkout, row['path']) != row['content']})
    compose = next((row['content'] for row in files if row['path'] == COMPOSE), None)
    if compose is None and not resolve_in(checkout, COMPOSE).is_file():
        problems.append({'path': COMPOSE, 'message': 'The proposal has no compose.yaml and none exists.'})
    else:
        result = await compose_config(checkout, text=compose if compose is not None else read_file(checkout, COMPOSE))
        if result['unavailable']:
            warnings.append('Docker is unavailable; validate the setup before starting. ' + result['errors'])
        elif not result['ok']:
            problems.append({'path': COMPOSE, 'message': result['errors']})
        elif result.get('config') is not None:
            try:
                if not services_from_config(result['config']):
                    raise ValueError('No service publishes a TCP port.')
            except ValueError as exc:
                problems.append({'path': COMPOSE, 'message': str(exc)})
    return checked, problems, warnings


async def chat(orch, instances, wid, body):
    checkout = await active_worktree(orch, wid)
    role = orch.roles.get(ROLE)
    if role is None:
        raise AssistantError(f"The '{ROLE}' agent profile is missing; restore it on the Agents page")
    if role.backend != 'claude':
        raise AssistantError('The Docker setup agent requires the Claude backend for read-only checkout tools.')
    messages = _clean_messages(body.get('messages'))
    context = f'Working directory: {checkout}\nRepository: {checkout.name}\n\n## Current .orch/dev files\n'
    budget = 40000
    rows = list_files(checkout)
    if not rows:
        context += 'No .orch/dev folder yet.\n'
    for row in rows:
        content = read_file(checkout, row['path'])
        fragment = f"=== {row['path']} ===\n```\n{content}\n```\n"
        context += fragment[:budget]
        budget -= len(fragment)
        if budget <= 0:
            context += '\n[Setup context truncated at 40 KB.]\n'
            break
    include_log = body.get('include_log') is True and wid in instances.items
    if include_log:
        item = instances.items[wid]
        context += f"\n## Last test instance log (tail)\n{item.get('failure') or ''}\n{log_tail(item, 6000)}\n"
    transcript = '\n\n'.join(('Developer: ' if m['role'] == 'user' else 'Agent: ') + m['content'] for m in messages)
    prompt = context + '\n## Conversation\n' + transcript + '\n\nAgent:'
    with tempfile.TemporaryDirectory(prefix='orch-dev-chat-') as scratch:
        out = Path(scratch) / 'reply.md'
        command = _command(role.backend, role.model, role.effort, role.system_prompt, prompt, out, tools=CLAUDE_TOOLS)
        try:
            code, stdout, stderr = await _run(command, str(checkout))
        except FileNotFoundError:
            raise AssistantError('The Claude CLI is not installed or not on PATH') from None
        except asyncio.TimeoutError:
            raise AssistantError(f'The setup agent did not answer within {TIMEOUT_SECONDS} seconds') from None
        text = _reply_text(role.backend, code, stdout, stderr, out)
    visible, files, parse_error = split_setup(text)
    checked, problems, warnings = await check_files(checkout, files) if files else (None, [], [])
    if parse_error:
        problems.append({'path': '', 'message': parse_error})
    return {'reply': visible or 'Here is the proposed Docker setup.', 'files': checked,
            'problems': problems, 'warnings': warnings, 'log_included': include_log}
