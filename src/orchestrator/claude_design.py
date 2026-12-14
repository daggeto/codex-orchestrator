"""Claude Design hand-off: folder preparation and session progress parsing.

The ``feature-designed`` workflow starts an interactive Claude Code session that
runs ``/design`` on a prepared design folder::

    design/<slug>/
      BRIEF.md         the brief from the design interview
      CONTRACT.md      the folder contract the orchestrator validates
      INSTRUCTIONS.md  what the Claude Design session must do

Claude Design publishes a canvas on claude.ai and writes the folder contract
back (``design.json``, ``tokens.json``, ``screens/*.html``), plus
``canvas-url.txt`` and ``DECISIONS.md``. The workflow then waits for a person
to approve the screens. Everything here is filesystem and text work; the
workflow step in ``workflows/claude_design.py`` owns the terminal session.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from orchestrator.design_files import DESIGN_DIR, MANIFEST, MANIFEST_VERSION, read_manifest

BRIEF = 'BRIEF.md'
CONTRACT = 'CONTRACT.md'
INSTRUCTIONS = 'INSTRUCTIONS.md'
DECISIONS = 'DECISIONS.md'
CANVAS_URL = 'canvas-url.txt'
MAX_BRIEF_BYTES = 400_000
MAX_DECISIONS_BYTES = 64_000
# Tools the session may not use. Shell commands would stop on a permission prompt
# in acceptEdits mode, so the instructions ask for file writes only.
DISALLOWED_TOOLS = 'Bash'
EXIT_MARKER = re.compile(r'\[orch\] Claude Design run (\d+) exited \((-?\d+)\)')
ARTIFACT_URL = re.compile(r'https://claude\.ai/artifact/[A-Za-z0-9_-]+')
ARTIFACT_CALL = re.compile(r'Artifact\(')
# "Created ⧉ <url> from Artifact type ⧉ <type url>": the first URL is the canvas.
CANVAS_LINE = re.compile(r'(?:Created|Updated)\W+(https://claude\.ai/artifact/[A-Za-z0-9_-]+)')
WORKING = 'esc to interrupt'
PROMPTS = (
    (re.compile(r'trust this folder|Is this a project you created or one you trust', re.I),
     'Claude Code asks whether to trust this folder. Answer it in the terminal tab.'),
    (re.compile(r'Do you want to (?:proceed|make this edit|create)', re.I),
     'Claude Code is asking for permission. Answer it in the terminal tab.'),
)

CONTRACT_MD = f"""# Design folder contract

The orchestrator reads this folder as design direction. Coding agents map it onto
the project's own components and tokens; they never copy its markup or CSS.

```text
design/<slug>/
  {MANIFEST}       manifest (required; how the orchestrator finds the folder)
  BRIEF.md          the brief, verbatim (already here)
  tokens.json       design intent: color, type, spacing and radius roles with values
  screens/          one self-contained .html file per screen and state
  assets/           images and icons the screens use (optional)
  canvas-url.txt    the claude.ai canvas URL, one line
  DECISIONS.md      decisions for the developer to confirm
```

`{MANIFEST}` must have `"version": {MANIFEST_VERSION}`, a `name`, and a non-empty `screens`
list. Each `file` must point to a file inside the folder:

```json
{{"version": {MANIFEST_VERSION}, "name": "Home dashboard", "slug": "home-dashboard", "brief": "BRIEF.md", "tokens": "tokens.json",
 "screens": [{{"id": "home-empty", "title": "Home, empty", "file": "screens/home-empty.html",
              "route": "/", "state": "empty", "viewport": 1440}}]}}
```

Screen rules:
- One self-contained static HTML file per screen and state, named `<screen-id>-<state>.html`.
- Inline the CSS. No scripts, no CDN links, no remote fonts or images; put assets in `assets/`.
- Real content and copy from the brief, never lorem ipsum. Semantic HTML.
- `tokens.json` names roles, not just values, and reuses the project's token names.
"""


def instructions_markdown(name: str, slug: str, design_system: str | None) -> str:
    folder = f'{DESIGN_DIR}/{slug}'
    system = (f'Use the claude.ai design system named "{design_system}" (the one this repository keeps in '
              '`design-system/`). If your account has no design system with that name, use none and say so in '
              'DECISIONS.md.' if design_system else
              'Use no claude.ai design system: this repository has none. Follow the visual direction in the brief.')
    return f"""# Claude Design instructions: {name}

You are designing `{folder}/` for a coding workflow that is waiting on you. Nobody is
watching this session, so never stop to ask a question. When something is unclear,
decide, and record the assumption in DECISIONS.md.

1. Read `{folder}/{BRIEF}` and `{folder}/{CONTRACT}`.
2. {system}
3. Design EVERY screen and state that the brief's screens and states table lists, on one
   Claude Design canvas. Do not stop at a sample or a subset.
4. After each canvas publish, write the folder contract into `{folder}/` with your file
   Write tool only. Never run shell commands; they are disabled in this session.
   - `{folder}/{CANVAS_URL}`: the canvas URL on one line.
   - `{folder}/{MANIFEST}`: the manifest from CONTRACT.md, listing every screen file.
   - `{folder}/tokens.json`: the design's token roles.
   - `{folder}/screens/<screen-id>-<state>.html`: one static page per artboard and state,
     with the same content and copy as the canvas.
5. Finish with `{folder}/{DECISIONS}`: a short "Decisions to confirm" list with the
   choices and assumptions a developer should check. Then stop and wait.

When the developer asks for changes later in this session, update the canvas, then
rewrite the affected files and DECISIONS.md the same way.
"""


def prepare_folder(checkout: str | Path, slug: str, name: str, brief_markdown: str,
                   design_system: str | None) -> dict:
    """Write BRIEF.md, CONTRACT.md and INSTRUCTIONS.md into ``<checkout>/design/<slug>/``.

    Design output already in the folder is left alone, so a brief can be
    prepared again after a rename or an edit."""
    if not isinstance(brief_markdown, str) or not brief_markdown.strip():
        raise ValueError('The brief is empty')
    if len(brief_markdown.encode('utf-8')) > MAX_BRIEF_BYTES:
        raise ValueError('The brief is too large')
    root = Path(checkout).resolve()
    if not root.is_dir():
        raise ValueError(f'The checkout is not available: {root}')
    folder = (root / DESIGN_DIR / slug).resolve()
    if not folder.is_relative_to(root / DESIGN_DIR):
        raise ValueError('The design folder must be inside design/')
    folder.mkdir(parents=True, exist_ok=True)
    files = {BRIEF: brief_markdown.rstrip() + '\n', CONTRACT: CONTRACT_MD,
             INSTRUCTIONS: instructions_markdown(name, slug, design_system)}
    for filename, text in files.items():
        (folder / filename).write_text(text, encoding='utf-8')
    return {'folder': str(folder), 'files': sorted(files), 'designed': (folder / MANIFEST).is_file()}


def normalize_design_brief(value) -> str:
    """Return the absolute path of a folder prepared for Claude Design, or raise ValueError."""
    if not isinstance(value, str) or not value.strip() or value.strip().lower() == 'none':
        raise ValueError('This workflow needs a design folder prepared from a design brief')
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError('design_file must be an absolute path to a design folder')
    path = path.resolve()
    if path.is_file():
        path = path.parent
    if not (path / INSTRUCTIONS).is_file() or not (path / BRIEF).is_file():
        raise ValueError(f'{path} is not prepared for Claude Design. Use "Prepare for Claude Design" on the design brief page.')
    if path.parent.name != DESIGN_DIR:
        raise ValueError('The design folder must be design/<slug>/ in a checkout')
    return str(path)


def discover_design_briefs(root: Path) -> list[dict]:
    """Folders under ``<root>/design`` prepared for Claude Design."""
    base = root / DESIGN_DIR
    if not base.is_dir():
        return []
    found = []
    for instructions in sorted(base.glob(f'*/{INSTRUCTIONS}'))[:200]:
        folder = instructions.parent.resolve()
        title = folder.name
        try:
            first = (folder / BRIEF).read_text(encoding='utf-8', errors='replace').splitlines()[0]
            title = first.removeprefix('# Design brief:').strip() or title
        except (OSError, IndexError):
            pass
        found.append({'path': str(folder), 'label': f'{DESIGN_DIR}/{folder.name}', 'name': title,
                      'designed': (folder / MANIFEST).is_file(), 'stage': 'brief',
                      'updated': instructions.stat().st_mtime})
    return sorted(found, key=lambda item: item['updated'], reverse=True)


def checkout_of(folder: str | Path) -> Path:
    """The checkout that holds ``design/<slug>/``."""
    return Path(folder).resolve().parent.parent


def relative_folder(folder: str | Path) -> str:
    return f'{DESIGN_DIR}/{Path(folder).name}'


def launch_prompt(folder: str | Path, instructions: str | None = None) -> str:
    text = (instructions or '').strip() or f'Read {relative_folder(folder)}/{INSTRUCTIONS} and follow it.'
    return text if text.startswith('/design') else '/design ' + text


def claude_command(prompt: str, *, continue_session: bool = False, binary: str = 'claude') -> list[str]:
    """argv for an interactive session. The prompt goes first: --disallowedTools takes a list."""
    argv = [binary, prompt]
    if continue_session:
        argv.append('--continue')
    return argv + ['--permission-mode', 'acceptEdits', '--disallowedTools', DISALLOWED_TOOLS]


def shell_script(argv: list[str], run: int) -> str:
    """Run Claude, print an exit marker the step can read, then keep a shell open."""
    return (shlex.join(argv) + f"; printf '\\n[orch] Claude Design run {run} exited (%s)\\n' \"$?\"")


def feedback_prompt(feedback: str) -> str:
    return ('The developer reviewed the design in the orchestrator and asked for changes:\n\n'
            + feedback.strip() + '\n\nUpdate the canvas, then rewrite the affected screens, design.json, '
            'tokens.json, canvas-url.txt and DECISIONS.md with the Write tool, as INSTRUCTIONS.md says. '
            'Do not ask questions; record assumptions in DECISIONS.md.')


def desktop_url(prompt: str, checkout: str | Path) -> str:
    """Deep link that opens a new Claude Desktop Code session on the checkout."""
    return f'claude://code/new?q={quote(prompt, safe="")}&folder={quote(str(checkout), safe="")}'


def folder_updated(folder: Path) -> float:
    try:
        return max((p.stat().st_mtime for p in folder.rglob('*') if p.is_file()), default=0.0)
    except OSError:
        return 0.0


def design_ready(folder: str | Path) -> tuple[dict | None, str | None]:
    """(manifest, None) when the folder contract is complete, else (None, what is missing)."""
    folder = Path(folder)
    if not (folder / CANVAS_URL).is_file():
        return None, f'waiting for {CANVAS_URL}'
    try:
        return read_manifest(folder), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def canvas_url(folder: str | Path) -> str | None:
    try:
        text = (Path(folder) / CANVAS_URL).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    match = ARTIFACT_URL.search(text) or re.search(r'https://\S+', text)
    return match.group(0) if match else None


def read_decisions(folder: str | Path) -> str:
    path = Path(folder) / DECISIONS
    try:
        with path.open('rb') as handle:
            return handle.read(MAX_DECISIONS_BYTES).decode('utf-8', 'replace')
    except OSError:
        return ''


def review_option(folder: str | Path, state: dict) -> dict:
    """The design approval panel's data: screens from design.json, canvas and decisions."""
    folder = Path(folder)
    try:
        manifest = read_manifest(folder)
        screens = [{'id': str(s.get('id') or s['file']), 'title': str(s.get('title') or s.get('id') or s['file']),
                    'file': s['file'], 'state': s.get('state'), 'viewport': s.get('viewport')}
                   for s in manifest['screens']]
        name, error = manifest['name'], None
    except (OSError, ValueError) as exc:
        screens, name, error = [], folder.name, str(exc)
    return {'type': 'design_review', 'name': name, 'folder': str(folder), 'slug': folder.name,
            'screens': screens, 'error': error, 'canvas_url': canvas_url(folder) or state.get('canvas_url'),
            'decisions': read_decisions(folder), 'session_id': state.get('session_id'),
            'workspace_id': state.get('workspace_id'), 'desktop_url': state.get('desktop_url')}


@dataclass
class Progress:
    """What the terminal output says about the session."""
    artifact_calls: int = 0
    urls: list[str] = field(default_factory=list)
    canvas_url: str | None = None
    working: bool = False
    prompt: str | None = None
    exits: dict[int, int] = field(default_factory=dict)
    last_line: str = ''


def parse_output(text: str) -> Progress:
    """Read recent plain-text terminal output (rendered screen or line buffer)."""
    progress = Progress()
    progress.artifact_calls = len(ARTIFACT_CALL.findall(text))
    for url in ARTIFACT_URL.findall(text):
        if url not in progress.urls:
            progress.urls.append(url)
    canvases = CANVAS_LINE.findall(text)
    progress.canvas_url = canvases[-1] if canvases else None
    tail = '\n'.join(text.splitlines()[-25:])
    progress.working = WORKING in tail
    for pattern, message in PROMPTS:
        if pattern.search(tail):
            progress.prompt = message
            break
    for match in EXIT_MARKER.finditer(text):
        progress.exits[int(match.group(1))] = int(match.group(2))
    lines = [line.strip() for line in text.splitlines()
             if line.strip().startswith('⏺') and len(line.strip()) > 2]
    progress.last_line = lines[-1].lstrip('⏺ ').strip()[:240] if lines else ''
    return progress
