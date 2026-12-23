"""Skip the agent review of a small, low-risk change.

The rule looks only at the committed diff since the task baseline, never at what an
agent says about it. A review is skipped when all of these hold:

- at most ``MAX_FILES`` files and ``MAX_LINES`` added plus removed lines changed;
- no file was deleted and no binary file changed;
- no changed path and no changed line looks sensitive (``RISKY_PATH``, ``RISKY_LINE``).

When any of it cannot be told, the review runs. A step skips at most once per run:
work that comes back from checks or from a person is reviewed normally. Graph nodes
opt out with ``always_review``. Publication (pr-completion) never uses this rule.
"""
from __future__ import annotations

import re
from typing import Any

MAX_FILES = 3
MAX_LINES = 50
SKIPPED = "_skipped_reviews"

RISKY_PATH = re.compile(
    r"auth|login|session|permission|polic(y|ies)|secur|secret|credential|token(?!s\.(json|css))|crypt|password"
    r"|payment|billing|invoice|bank|migrat|schema|\.sql$|deploy|infra|terraform|docker|\.github/|(^|/)ci/|\.env"
    r"|(^|/)(makefile|procfile|package(-lock)?\.json|pyproject\.toml|requirements[^/]*\.txt|setup\.(py|cfg)"
    r"|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|cargo\.(toml|lock)|go\.(mod|sum)|gemfile(\.lock)?)$",
    re.I)
RISKY_LINE = re.compile(
    r"password|passwd|secret|credential|api[_-]?key|private[_-]?key|access[_-]?token|authoriz|authenticat|permission"
    r"|\b(delete\s+from|drop\s+(table|column|index)|alter\s+table|truncate)\b"
    r"|\beval\(|\bexec\(|subprocess|os\.system|child_process|shell\s*=\s*true|rm\s+-rf|rmtree|unlink|sudo\b|chmod"
    r"|dangerouslySetInnerHTML|innerHTML|pickle\.load|verify\s*=\s*false",
    re.I)


def judge(numstat: str, name_status: str, patch: str) -> str | None:
    """Why this diff needs no review, or None when it needs one."""
    files, lines = [], 0
    for row in numstat.splitlines():
        parts = row.split("\t", 2)
        if len(parts) != 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            return None  # Binary, or not readable.
        lines += int(parts[0]) + int(parts[1])
        files.append(parts[2])
    if not files or len(files) > MAX_FILES or lines > MAX_LINES:
        return None
    if any(row[:1] not in ("A", "M") for row in name_status.splitlines() if row.strip()):
        return None
    if any(RISKY_PATH.search(name) for name in files):
        return None
    changed = [line[1:] for line in patch.splitlines()
               if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    if any(RISKY_LINE.search(line) for line in changed):
        return None
    return (f"small, low-risk change ({len(files)} file{'s' if len(files) != 1 else ''}, {lines} changed "
            f"line{'s' if lines != 1 else ''}, nothing sensitive touched)")


async def skip_reason(variables: dict[str, Any], step_id: str) -> str | None:
    """Why ``step_id`` can skip its review of the task's committed diff, or None when it must run."""
    from orchestrator.workflows import ui_tests
    from orchestrator.workflows.merge_request import _run
    root, baseline = variables.get("task_worktree") or variables.get("cwd"), variables.get("task_baseline")
    if not root or not baseline or step_id in (variables.get(SKIPPED) or []):
        return None
    # Failing UI tests always need a reviewer, however small the change is.
    if (variables.get(ui_tests.RECORD) or {}).get("status") == "failed":
        return None
    span = f"{baseline}..HEAD"
    try:
        return judge(await _run(root, "git", "diff", "--no-renames", "--numstat", span),
                     await _run(root, "git", "diff", "--no-renames", "--name-status", span),
                     await _run(root, "git", "diff", "--no-renames", "--no-ext-diff", "--unified=0", span))
    except (OSError, RuntimeError, ValueError):
        return None


def mark(variables: dict[str, Any], step_id: str) -> dict[str, Any]:
    return {SKIPPED: [*(variables.get(SKIPPED) or []), step_id]}
