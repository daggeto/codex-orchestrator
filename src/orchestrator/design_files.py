"""Design folders that UX agents read as design direction.

A design folder lives at ``<checkout>/design/<slug>/``. Claude Desktop writes it
from a brief made by the design interview (see ``design_interview.py``):

    design.json        manifest; discovery looks for this file
    BRIEF.md           the brief the design was made from
    tokens.json        design intent: color, type, spacing and radius roles
    screens/<id>.html  one self-contained static page per screen and state
    assets/            images and icons the screens use (optional)

A workflow accepts a design when any of its node instructions reference
``{{design_file}}``. The task stores the folder's absolute path, or ``none`` when
the UX agent should design the experience itself. When a folder is given, every
role whose node reads it gets the design-mode rules and read access to the folder
for that task only, so saved agent profiles stay unchanged.

The design is direction, not source: agents map it onto the project's own
components, tokens and patterns and never copy its markup or styles.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

DESIGN_FILE_VARIABLE = 'design_file'
DESIGN_FILE_PLACEHOLDER = '{{' + DESIGN_FILE_VARIABLE + '}}'
NO_DESIGN_FILE = 'none'
DESIGN_DIR = 'design'
MANIFEST = 'design.json'
MANIFEST_VERSION = 1
MAX_LISTED = 200
MAX_MANIFEST_BYTES = 256_000

DESIGN_MODE_PROMPT = """Design folder mode (the assignment names a design folder, not "none"):
- The folder holds design.json (manifest), BRIEF.md (the brief it was made from), tokens.json (design intent) and screens/*.html (static mockups, one per screen and state). Read them with your file tools; open the screens as source.
- The design is DIRECTION, not source code. Take from it intent: hierarchy, layout, content and exact copy, states, interactions and the visual character the brief asks for.
- Never copy markup, class names, inline styles, CSS or raw values from the screens. The project's own code patterns win.
- Map every element to an existing project component, layout primitive or pattern, with file and line evidence, or mark it "new" and say which existing pattern it should follow.
- Map every design token to the nearest existing project token. Never introduce raw colors, sizes or new tokens; list a real gap as a decision for the developer.
- List what the design leaves out (loading, empty, error, success and recovery states, responsive behavior, keyboard, focus, labels) and fill each gap with existing patterns, marked as your decision.
- When the design conflicts with project patterns or accessibility rules, follow the project and list the deviation instead of silently changing either.
- Write the design spec in codebase terms (component mapping, token mapping, copy, states), never as HTML or CSS, so the architect and implementer can build without opening the folder.
- When reviewing, rate fidelity to the design's intent and the use of project components and tokens, not pixel parity. Flag copied markup or raw values.
- If the folder cannot be read, return blocked and name the missing file."""


def references_design_file(instructions) -> bool:
    return any(DESIGN_FILE_PLACEHOLDER in (text or '') for text in instructions)


def _inside(folder: Path, relative) -> Path | None:
    if not isinstance(relative, str) or not relative.strip():
        return None
    path = (folder / relative).resolve()
    return path if path.is_relative_to(folder) else None


def read_manifest(folder: Path) -> dict:
    """Return the validated manifest of a design folder, or raise ValueError."""
    folder = folder.resolve()
    path = folder / MANIFEST
    if not path.is_file():
        raise ValueError(f'No {MANIFEST} in {folder}')
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError(f'{MANIFEST} is too large')
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f'{MANIFEST} is not valid JSON: {exc}') from None
    if not isinstance(manifest, dict):
        raise ValueError(f'{MANIFEST} must be a JSON object')
    if manifest.get('version') != MANIFEST_VERSION:
        raise ValueError(f'{MANIFEST} needs "version": {MANIFEST_VERSION}')
    if not isinstance(manifest.get('name'), str) or not manifest['name'].strip():
        raise ValueError(f'{MANIFEST} needs a "name"')
    screens = manifest.get('screens')
    if not isinstance(screens, list) or not screens:
        raise ValueError(f'{MANIFEST} needs a non-empty "screens" list')
    for index, screen in enumerate(screens):
        if not isinstance(screen, dict):
            raise ValueError(f'screens[{index}] must be an object')
        file = _inside(folder, screen.get('file'))
        if file is None:
            raise ValueError(f'screens[{index}].file must be a path inside the design folder')
        if not file.is_file():
            raise ValueError(f'Screen file not found: {screen["file"]}')
    return manifest


def normalize_design_file(value) -> str:
    """Return the absolute path of a valid design folder, or ``none``."""
    if value is None or (isinstance(value, str) and value.strip().lower() in {'', NO_DESIGN_FILE}):
        return NO_DESIGN_FILE
    if not isinstance(value, str):
        raise ValueError('design_file must be a path to a design folder')
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError('design_file must be an absolute path to a design folder')
    path = path.resolve()
    if path.is_file() and path.name == MANIFEST:
        path = path.parent
    if not path.is_dir():
        raise ValueError(f'Design folder not found: {path}')
    read_manifest(path)
    return str(path)


DESIGN_SLUG = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
# A folder that changed this recently may still be mid-export.
SETTLE_SECONDS = 60


def design_status(roots, slug: str) -> dict:
    """Where the named ``design/<slug>/`` folder stands, from a cheap file check.

    ``state`` is ``pending`` (no folder in any checkout), ``incomplete`` (a folder
    exists but its manifest, a screen, BRIEF.md or tokens.json is missing or
    invalid, or it changed in the last minute) or ``ready``. ``problem`` says what
    is missing; a ready status also gives ``folder`` and ``screens``."""
    found = [Path(root) / DESIGN_DIR / slug for root in roots]
    found = [folder.resolve() for folder in found if folder.is_dir()]
    if not found:
        return {'state': 'pending', 'label': f'{DESIGN_DIR}/{slug}'}
    best = None
    for folder in found:
        status = {'state': 'incomplete', 'label': f'{DESIGN_DIR}/{slug}', 'folder': str(folder)}
        try:
            manifest = read_manifest(folder)
            missing = [name for name in ('BRIEF.md', 'tokens.json') if not (folder / name).is_file()]
            if missing:
                raise ValueError('Missing ' + ' and '.join(missing))
            status['screens'] = len(manifest['screens'])
            age = datetime.now(timezone.utc) - datetime.fromisoformat(_updated(folder))
            if age.total_seconds() < SETTLE_SECONDS:
                raise ValueError('Files changed in the last minute; waiting for the export to finish')
            status['state'] = 'ready'
            return status
        except (OSError, ValueError) as exc:
            status['problem'] = str(exc)
        best = best or status
    return best


def _updated(folder: Path) -> str:
    try:
        stamp = max(p.stat().st_mtime for p in folder.rglob('*') if p.is_file())
    except (OSError, ValueError):
        stamp = folder.stat().st_mtime
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def discover_design_files(root: Path) -> list[dict]:
    """List design folders under ``<root>/design``, valid and invalid.

    Reads the filesystem rather than git, so a design Claude Desktop has just
    written shows up before it is committed. Invalid folders come back with an
    ``error`` so the composer can say why they cannot be picked."""
    base = root / DESIGN_DIR
    if not base.is_dir():
        return []
    designs = []
    for manifest in sorted(base.glob(f'*/{MANIFEST}'))[:MAX_LISTED]:
        folder = manifest.parent.resolve()
        item = {'path': str(folder), 'label': f'{DESIGN_DIR}/{folder.name}', 'name': folder.name,
                'screens': 0, 'updated': _updated(folder)}
        try:
            data = read_manifest(folder)
            item.update(name=data['name'].strip(), screens=len(data['screens']))
        except (OSError, ValueError) as exc:
            item['error'] = str(exc)
        designs.append(item)
    return sorted(designs, key=lambda d: d['updated'], reverse=True)


def grant_design_access(role: dict, folder: str) -> None:
    """Give one task role the design-mode rules and read access to the folder.

    Tasks usually run in a worktree while the folder sits in the main checkout and
    may not be committed, so Claude gets the folder as an extra directory. Codex's
    read-only sandbox can already read it. Both are set so a provider-limit
    fallback from Claude to Codex keeps the access."""
    role['system_prompt'] = (role.get('system_prompt') or '').rstrip() + '\n\n' + DESIGN_MODE_PROMPT
    role['claude_flags'] = [*(role.get('claude_flags') or []), '--add-dir', folder]
