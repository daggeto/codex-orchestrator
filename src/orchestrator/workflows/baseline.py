"""Compare failing checks with the task's base commit before blaming the task.

Final validation fails a task only on failures the task introduced. When QA
reports failures, ``FinalValidationStep`` asks QA to run the same failing
checks in a disposable detached checkout of ``task_baseline``. Failures that
also fail there are reported as pre-existing and do not block. Anything QA
could not compare counts as new, so an unclear result still blocks.

Graph workflows run checks in one agent node; ``CHECKS_BASELINE`` adds the same
comparison to that node's instructions, and ``adopt`` applies it once to stored
copies of the seeded graphs.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

PRE_EXISTING = 'fails_on_base'
INTRODUCED = 'passes_on_base'
UNKNOWN = 'unknown'

BASELINE_QA = (
    'Some final checks failed for commit {validation_expected_commit}. Find out which failures already '
    'exist on the task\'s base commit {task_baseline}, so the task is not blamed for them.\n'
    'A disposable detached checkout of the base commit is ready at {validation_baseline_cwd}. Run exactly the '
    'failing checks listed below there, once each, narrowed to the failing tests or files when the command '
    'allows it. Use the prepared tool paths from the environment handoff, but make every import and path '
    'resolve to the base checkout (run from it, and for Python set PYTHONPATH to its source directory). '
    'Do not install dependencies. A symlink from the base checkout to the task checkout\'s dependency '
    'directory is allowed only when the dependency manifests and lockfiles are identical at both commits. '
    'Do not edit files in either checkout and do not run anything else.\n'
    'Environment handoff: {validation_qa_environment}\n'
    'Failing checks (JSON): {validation_baseline_failures}\n'
    'Return ONLY JSON with baseline_commit equal to {task_baseline} and results: an array with one entry per '
    'failing check, each with fingerprint (copied exactly), status and evidence. Use status fails_on_base only '
    'when every failure in that entry also fails on the base commit with the same error, passes_on_base when '
    'any of them passes there or fails differently, and unknown when you could not run it (say why in evidence).'
)

CHECKS_BASELINE = (
    '\n\nBefore returning changes_requested, compare each failure with the task\'s base commit '
    '{{task_baseline}}: create a disposable detached checkout (git worktree add --detach <temp dir> '
    '{{task_baseline}}), run the same failing tests or files there once with imports resolving to that '
    'checkout, then remove it with git worktree remove --force. A failure that fails the same way on the '
    'base commit is pre-existing: list it in pre_existing and do not block on it. Only failures the task '
    'introduced, or ones you could not compare, go in new_failures and count as failing. Return done when '
    'new_failures is empty (write none), even if pre_existing is not.'
)
CHECK_OUTPUTS = ('new_failures', 'pre_existing')
ACCEPTANCE_LINE = 'New failures: {{checks.outputs.new_failures}}\nPre-existing failures (also fail on the base commit): {{checks.outputs.pre_existing}}\n'
# Seeded graphs with a QA checks node, and the human node that shows its result.
CHECK_NODES = {'feature': ('checks', 'acceptance'), 'feature-designed': ('checks', 'acceptance')}


@asynccontextmanager
async def base_checkout(root: str, commit: str):
    """A disposable detached checkout of ``commit``, removed afterwards."""
    from orchestrator.workflows.merge_request import _run
    scratch = Path(tempfile.mkdtemp(prefix='orch-baseline-'))
    checkout = scratch / 'checkout'
    try:
        await _run(root, 'git', 'worktree', 'add', '--detach', str(checkout), commit)
        yield str(checkout)
    finally:
        try:
            await _run(root, 'git', 'worktree', 'remove', '--force', str(checkout))
        except (OSError, RuntimeError):
            pass
        shutil.rmtree(scratch, ignore_errors=True)


def baseline_report(text: str, base: str, fingerprints: list[str]) -> dict[str, dict[str, str]]:
    """Per fingerprint, the base commit result. Raises ValueError on a malformed report."""
    from orchestrator.workflows.validation import _final_report
    report = _final_report(text, 'results')
    if report.get('baseline_commit') != base:
        raise ValueError('Baseline report does not name the task base commit')
    results = report.get('results')
    if not isinstance(results, list):
        raise ValueError('Baseline report results must be a list')
    found = {}
    for item in results:
        if not isinstance(item, dict) or item.get('fingerprint') not in fingerprints:
            continue
        status = item.get('status') if item.get('status') in {PRE_EXISTING, INTRODUCED, UNKNOWN} else UNKNOWN
        found[item['fingerprint']] = {'status': status, 'evidence': str(item.get('evidence') or '')[:4000]}
    return {fp: found.get(fp, {'status': UNKNOWN, 'evidence': 'Not reported by the baseline run.'}) for fp in fingerprints}


def split_failures(failures: list[dict[str, Any]], known: dict[str, dict[str, str]]):
    """(new, pre_existing) failed checks, using saved base commit results by fingerprint."""
    new, old = [], []
    for check in failures:
        result = known.get(check['fingerprint']) or {}
        if result.get('status') == PRE_EXISTING:
            old.append({**check, 'baseline_evidence': result.get('evidence', '')})
        else:
            new.append(check)
    return new, old


def summary(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> dict[str, Any]:
    def brief(check):
        return {'command': check.get('command'), 'fingerprint': check.get('fingerprint'), 'reason': check.get('reason')}
    return {'new_failures': [brief(c) for c in new], 'pre_existing_failures': [brief(c) for c in old]}


def failures_json(failures: list[dict[str, Any]]) -> str:
    return json.dumps([{k: c.get(k) for k in ('category', 'command', 'fingerprint', 'reason')} for c in failures])


def adopt(name: str, data: dict[str, Any]) -> bool:
    """Add the base commit comparison to a stored graph's checks node. Returns whether it changed."""
    point = CHECK_NODES.get(name)
    if not point:
        return False
    nodes = {node.get('id'): node for node in data.get('nodes', [])}
    checks, acceptance = (nodes.get(nid) for nid in point)
    if not checks or checks.get('kind') != 'agent' or CHECKS_BASELINE.strip() in (checks.get('instructions') or ''):
        return False
    checks['instructions'] = (checks.get('instructions') or '') + CHECKS_BASELINE
    outputs = list(checks.get('outputs') or [])
    checks['outputs'] = outputs + [key for key in CHECK_OUTPUTS if key not in outputs]
    if acceptance and acceptance.get('kind') == 'human' and '{{checks.outputs.pre_existing}}' not in (acceptance.get('instructions') or ''):
        text = acceptance.get('instructions') or ''
        anchor = 'Not run: {{checks.outputs.not_run}}\n'
        acceptance['instructions'] = text.replace(anchor, anchor + ACCEPTANCE_LINE, 1) if anchor in text else text + '\n\n' + ACCEPTANCE_LINE
    return True
