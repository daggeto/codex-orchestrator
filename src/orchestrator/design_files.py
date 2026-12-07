"""Pencil (.pen) design files that UX agents read as the design source of truth.

A workflow accepts a design file when any of its node instructions reference
``{{design_file}}``. The task stores an absolute path, or ``none`` when the UX
agent should design the experience itself. When a file is given, every role whose
node reads it gets read-only Pencil access and the design-mode rules for that task
only, so saved agent profiles stay unchanged. The Pencil MCP server needs the Pen
app running; the file does not need to be open.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

DESIGN_FILE_VARIABLE = 'design_file'
DESIGN_FILE_PLACEHOLDER = '{{' + DESIGN_FILE_VARIABLE + '}}'
NO_DESIGN_FILE = 'none'
MAX_LISTED = 200

PENCIL_SERVER = 'orch-pencil'
PENCIL_COMMAND = '/Applications/Pen.app/Contents/Resources/app.asar.unpacked/out/mcp-server-darwin-x64'
PENCIL_ARGS = ['--app', 'desktop', '--agent', 'codex-orchestrator', '--disable_save_tool']
PENCIL_TOOLS = ['get_app_state', 'execute', 'read_skill']
# Claude tools a read-only design role may use without asking in dontAsk mode.
SOURCE_READING_TOOLS = ['Read', 'Grep', 'Glob', 'LS',
                        'Bash(git diff:*)', 'Bash(git log:*)', 'Bash(git show:*)',
                        'Bash(git status:*)', 'Bash(git ls-files:*)']

DESIGN_MODE_PROMPT = f"""Design file mode (the assignment names a .pen design file, not "none"):
- The design is the source of truth. Do not redesign it.
- Read it only through the {PENCIL_SERVER} MCP tools with uri file://<absolute path>. Call read_skill with path execute.md first.
- Use only reading calls in execute: Pages, Get with depth limits or visitors, GetVariables, Print and TakeScreenshot. Never Insert, Update, Replace, Move, Delete, Copy, SetVariables, Generate, Export, WriteAsset or EditAsset.
- Write a design spec the architect can build from without the file: frame names and ids, layout and hierarchy, components and variants, tokens (colors, type, spacing, radii) with values, exact copy, and the existing codebase component or style each element maps to, or "new".
- List what the design does not cover (loading, empty, error, success and recovery states, responsive behavior, keyboard, focus, labels) and fill each gap with existing patterns, marked as your decision.
- Flag conflicts with the codebase or accessibility rules instead of silently changing the design.
- When reviewing, also rate fidelity to the frames in the design spec.
- If the {PENCIL_SERVER} tools are unavailable or the file cannot be read, return blocked and ask the developer to start the Pen app."""


def references_design_file(instructions) -> bool:
    return any(DESIGN_FILE_PLACEHOLDER in (text or '') for text in instructions)


def normalize_design_file(value) -> str:
    """Return an absolute path to an existing .pen file, or ``none``."""
    if value is None or (isinstance(value, str) and value.strip().lower() in {'', NO_DESIGN_FILE}):
        return NO_DESIGN_FILE
    if not isinstance(value, str):
        raise ValueError('design_file must be a path to a .pen file')
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError('design_file must be an absolute path to a .pen file')
    path = path.resolve()
    if path.suffix.lower() != '.pen':
        raise ValueError('design_file must be a .pen file')
    if not path.is_file():
        raise ValueError(f'Design file not found: {path}')
    return str(path)


async def discover_design_files(root: Path) -> list[dict[str, str]]:
    """List tracked and untracked, non-ignored .pen files in a checkout."""
    try:
        proc = await asyncio.create_subprocess_exec(
            'git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z', '--', '*.pen',
            cwd=root, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
    except (OSError, asyncio.TimeoutError):
        return []
    if proc.returncode != 0:
        return []
    names = sorted({name for name in out.decode(errors='replace').split('\0') if name})[:MAX_LISTED]
    return [{'path': str((root / name).resolve()), 'label': name} for name in names if (root / name).is_file()]


def grant_design_access(role: dict) -> None:
    """Give one task role read-only Pencil access and the design-mode rules.

    Both provider configurations are set so a provider-limit fallback from Claude
    to Codex keeps the access (Claude ignores Codex config overrides)."""
    if not Path(PENCIL_COMMAND).is_file():
        raise ValueError(f'Design files need the Pen app; its MCP server was not found at {PENCIL_COMMAND}')
    role['system_prompt'] = (role.get('system_prompt') or '').rstrip() + '\n\n' + DESIGN_MODE_PROMPT
    # Codex: a dedicated server limited to reading tools, approved without prompting.
    prefix = f'mcp_servers.{PENCIL_SERVER}.'
    role.setdefault('config_overrides', {}).update({
        prefix + 'command': json.dumps(PENCIL_COMMAND),
        prefix + 'args': json.dumps(PENCIL_ARGS),
        prefix + 'enabled_tools': json.dumps(PENCIL_TOOLS),
        prefix + 'default_tools_approval_mode': json.dumps('approve'),
    })
    # Claude: read-only roles normally run in plan mode, which blocks MCP calls.
    # dontAsk denies every tool that is not pre-approved, so edits and shell stay
    # blocked while reading tools and the named Pencil tools run.
    flags = list(role.get('claude_flags') or [])
    flags += ['--mcp-config', json.dumps({'mcpServers': {PENCIL_SERVER: {
        'type': 'stdio', 'command': PENCIL_COMMAND, 'args': PENCIL_ARGS}}})]
    allowed = [f'mcp__{PENCIL_SERVER}__{tool}' for tool in PENCIL_TOOLS]
    if role.get('sandbox') == 'read-only' and not any(f.startswith(('--permission-mode', '--dangerously-skip-permissions')) for f in flags):
        flags += ['--permission-mode', 'dontAsk']
        # dontAsk only runs pre-approved tools, so approve source reading and the
        # read-only git commands the brief and review use to inspect changes.
        allowed += SOURCE_READING_TOOLS
    flags += ['--allowedTools', ','.join(allowed)]
    role['claude_flags'] = flags
