"""Skip a second approval when the person already approved the brief it would ask about.

Approving a Claude Design result records the run variable ``approved_brief``: the
design folder's path and a hash of its files. A later human node marked
``skippable_if: approved_brief`` approves itself, and records why, when that
saved approval still holds. Like ``feedback.FeedbackIsolationGuard``, the saved
evidence is checked again instead of trusted: the folder must still hash the
same, and no upstream result may report a change to the design spec.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APPROVED_BRIEF = 'approved_brief'
SKIP_CONDITIONS = {APPROVED_BRIEF}
DESIGN_CHANGES_KEY = 'design_changes'
NO_CHANGES = {'', 'none', 'no', 'n/a', 'na', 'no changes', 'none.', 'no changes.'}
PLAN_DESIGN_CHANGES = (
    '\n\nIn design_changes, list each way this plan changes the approved design spec (screens, '
    'elements, copy, states or behavior), or write none. Plan approval is skipped only when it is none.'
)
# Seeded graphs whose plan approval may pass on an approved design: (author node, approval node).
SKIPPABLE_APPROVALS = {'feature-designed': ('plan', 'plan-approval')}


def folder_hash(path: str | None) -> str | None:
    """Hash of every file under the folder, by relative path and content. None when unreadable."""
    if not path:
        return None
    root = Path(path)
    if not root.is_dir():
        return None
    digest = hashlib.sha256()
    try:
        for file in sorted(p for p in root.rglob('*') if p.is_file()):
            digest.update(str(file.relative_to(root)).encode() + b'\0')
            digest.update(file.read_bytes() + b'\0')
    except OSError:
        return None
    return digest.hexdigest()


def record(folder: str, step_id: str) -> dict[str, Any] | None:
    content = folder_hash(folder)
    if not content:
        return None
    return {'path': folder, 'hash': content, 'approved_at': step_id,
            'recorded': datetime.now(timezone.utc).isoformat()}


def _changes(value) -> bool:
    text = ' '.join(str(value or '').split()).strip().lower()
    return text not in NO_CHANGES


def skip_reason(variables: dict[str, Any], upstream: list[str], results: dict[str, Any]) -> str | None:
    """Why this approval can pass on its own, or None when the person must be asked."""
    brief = variables.get(APPROVED_BRIEF)
    if not isinstance(brief, dict) or not brief.get('path') or not brief.get('hash'):
        return None
    if folder_hash(brief['path']) != brief['hash']:
        return None
    reported = False
    for nid in upstream:
        outputs = (results.get(nid) or {}).get('outputs') or {}
        if DESIGN_CHANGES_KEY in outputs:
            reported = True
            if _changes(outputs[DESIGN_CHANGES_KEY]):
                return None
    if not reported:
        # Nothing upstream says whether the design spec changed, so it is not safe to assume.
        return None
    return (f'Approved automatically: the design approved at {brief["approved_at"]} is unchanged '
            f'({brief["path"]}) and the plan reports no changes to the design spec.')


def adopt(name: str, data: dict[str, Any]) -> bool:
    """Mark a stored graph's plan approval as skippable. Returns whether it changed."""
    point = SKIPPABLE_APPROVALS.get(name)
    if not point:
        return False
    nodes = {node.get('id'): node for node in data.get('nodes', [])}
    author, approval = (nodes.get(nid) for nid in point)
    if not author or not approval or approval.get('kind') != 'human' or approval.get('skippable_if'):
        return False
    approval['skippable_if'] = APPROVED_BRIEF
    outputs = author.setdefault('outputs', [])
    if DESIGN_CHANGES_KEY not in outputs:
        outputs.append(DESIGN_CHANGES_KEY)
    if PLAN_DESIGN_CHANGES.strip() not in (author.get('instructions') or ''):
        author['instructions'] = (author.get('instructions') or '') + PLAN_DESIGN_CHANGES
    return True
