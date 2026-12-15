# Orch fixes from the workflow quality review

## Context

The Workflow quality review (https://claude.ai/artifact/N9xXoKgQ7aB8qnGK87sfFs) found that about a third of Artur's chats went to rescuing workflow runs, and about 30 more went to fixing work Orch had already marked complete. The causes fall into six groups:

1. Orch bugs found only during live runs.
2. Features marked complete that couldn't be run.
3. UI defects found only after delivery.
4. Checks blocked by the environment and then rerun.
5. Scope gates and review loops that misfire.
6. Usage limits treated as failures.

This plan fixes each group at its source, most expensive first. Decisions already made:
- A restart runs a lint check and a fake-agent smoke run, and a failure blocks the restart.
- UI workflows take screenshots and a UX reviewer compares them against `design-system/`.

Each phase ships as its own change. Update `scripts/commands.py` in the same change whenever a command changes (AGENTS.md rule).

---

## Phase 1: Catch Orch bugs before they reach live runs

**Current scope: implement Phase 1 only (1.1 to 1.8).** Phases 2 to 5 wait for a separate go-ahead. Per AGENTS.md, I won't run test loops. After implementing, I'll list the verification steps for Artur to run, or run `make lint-python` and `make smoke` once if he asks.

**1.1 Python lint target**
- Add `pyflakes` as a dev dependency in `pyproject.toml`.
- Add a `lint-python` entry to `scripts/commands.py` that runs `python -m pyflakes src scripts`.
- This catches undefined names like the `normalise_questions` crash on Dec 13.

**1.2 Fake agent backend**
- Add `src/orchestrator/agents/fake.py` implementing the same interface as `agents/claude.py` and `agents/codex.py`.
- It replies to each node from a scripted map: node id to an `orchestrator-result` envelope, built with the format in `protocol/envelope.py` (`render_inbound` / `parse_envelope`).
- It can also script errors: a usage-limit error string, `blocked` and `changes_requested`.
- Register it only for tests and the smoke target, never for user profiles.

**1.3 Graph smoke run**
- Add `tests/test_graph_smoke.py`. Reuse the temp-SQLite `WorkflowEngine` + `TaskService` setup from `tests/test_workflow_continuation.py:35-75`.
- Use a temporary git repo; the real-git helpers are in `tests/test_merges.py`.
- For each seeded graph (`workflow_defs.py:56-74`: feedback, feature, feature-lite, feature-designed, design-system), run the full graph with the fake backend, auto-answering human nodes.
- Scenarios:
  - Happy path.
  - Empty repo with no `HEAD`.
  - One `changes_requested` loop.
  - A restart while waiting on a person (the `_mark_waiting` path in `graph.py:742`).
- Add `make smoke` to the catalog.

**1.4 Restart gate**
- `scripts/backend_control.py`: before stopping the old process, `prepare_launch()` runs `lint-python` and then `smoke`.
- On failure it aborts and returns the output. `web/backendControl.ts` shows that output in the restart error.
- `make start` runs the same gate.
- Add an AGENTS.md exception: the restart gate is allowed to run checks, but agents still don't run test loops.

**1.5 Drain on restart**
- `backend_control.stop()` calls `POST /api/service/drain` before SIGINT, the same way `scripts/stop_services.py:57-144` does.
- Use a shorter timeout, then a Force option in the UI.
- Today the UI Restart interrupts running turns, and the drain path has never been used.

**1.6 Empty repo, everywhere**
- Move `ensure_initial_commit` from `workflows/merge_request.py:85` into `src/orchestrator/workspace.py`.
- Call it at the top of `create_worktree` (:53) and `_checkout_existing` (:142). `prepare_worktree` imports it from there.
- This closes the Dec 12 regression.

**1.7 Land the PYTHONPATH fix**
- Commit `agent_environment()` (`agents/base.py`) and its use in `claude.py`/`codex.py` to main. It currently sits uncommitted in the `migrate-every-workflow-…` worktree.
- Take only those hunks, not the rest of that worktree's changes.

**1.8 Clean stale runs**
- At startup, `recovery.py` `_recover_existing` marks runs still `running` with a dead owner as interrupted.
- 4 runs are stuck in that state now.

---

## Phase 2: "How to run and test it" handoff

**2.1 Required implementer output**
- Add a required `how_to_run` output to the implement nodes of `feature_graph.py` (:92), `feature_lite.py` (:88) and `feedback.py`. It covers start command, URL/route, test data or env vars, and what to click.
- Reuse the shape of the saved `prototype` graph, which already has it.

**2.2 Show it at the end**
- Render `how_to_run` first in the `acceptance` / `human-review` templates.

**2.3 Implementer prompt**
- Add one paragraph to `roles/implementer.toml` covering local run steps, required secrets or sandbox setup, and deploy/preview notes. This is the Enable Banking gap.

**2.4 Preview URL in pr-completion**
- `MonitorCompletionStep` (`workflows/pr_completion.py:275`) records the preview URL using `github._preview_url()` (`github.py:65-100`).
- Green requires that URL to respond.

---

## Phase 3: Screenshot check with UX review

**3.1 Capture as a graph node kind**
- Wrap `UXCaptureStep` (`workflows/ux_evidence.py:72-163`) as a `capture` node kind in `graph.py`.
- Viewports: 400px and 1280px, in light and dark.
- Prefer a running Docker test instance URL (`api/instances.py` / `docker_runner.py` `status()`). Otherwise keep the current behavior where the agent starts the app.

**3.2 Wire it into the workflows**
- feature: before `ux-review`.
- feature-lite: before `acceptance`.
- feedback: before `review`.
- Images reach the reviewing node the way `UXReportStep` (:207) attaches them.
- Skip the node when the diff touches no `web/` or UI files.

**3.3 Design-system awareness**
- Add the `design-system/` rules paragraph (copy from `roles/feature-ux-designer.toml:32-37`) to:
  - `feature-reviewer`
  - `feedback-ux-advisor`
  - `feedback-reviewer`
  - `implementer`
- The UX reviewer checks screenshots for overlap, clipping, horizontal scroll at 400px, theme contrast and token use.

**3.4 Show screenshots at acceptance**
- The acceptance UI shows the screenshots. There is no viewer for this today; add one to the task page.

**3.5 Missing Playwright**
- If Playwright is missing, the capture node returns `blocked` once with setup instructions. It doesn't loop.

---

## Phase 4: Pause instead of fail

**4.1 Usage limits pause the run**
- When primary and fallback are both limited, or fallback is off, the step returns `pause_reason` with a `resume_at`. Use the existing pause path at `engine.py:571-574`.
- Get `resume_at` from `fallback.limit_reset_seconds()` or `api/usage.py` `resets_at`.
- A small scheduler in the service resumes paused runs at that time.
- Persist the cooldown in the DB instead of in memory (`fallback.py:75-89`).

**4.2 Fallback for built-in steps**
- Extract the graph fallback block (`graph.py:592-665`) into a helper in `fallback.py`.
- Use it in `AssignStep` / `ReviewStep` (`steps.py:250, 389`) and in the recovery assistant.

**4.3 No recovery turn for limit errors**
- Skip `recover_step` for limit errors.
- Add a `limit` category to `api/failure_recovery.py` with text like "Paused until 1:20 PM".

**4.4 Repeated blocked results**
- In `graph.py`, fingerprint each `blocked` result as (node, normalized summary, HEAD sha) in run state, using the same approach as the `validation.py:340-352` signatures.
- When the fingerprint repeats, pause with a question to the user instead of failing or rerunning.

**4.5 Environment blockers in checks**
- For the `checks` node, a first environment-type `blocked` routes once to an implementer environment-prep turn (like `MAX_ENVIRONMENT_REPAIRS=1`). After that it asks the user.

---

## Phase 5: Routing and review weight

**5.1 UX gate bug**
- Fix the ordering bug at `ux_contract.py:471-474`: catch `extract_proposals` errors so the real "Material UX impact" message is kept and `scope_suggestions_error` is set.
- This is the "no structured task split" failure.

**5.2 Scope UI always shows**
- Also treat `ux_gate_failure` as scope in `api/failure_recovery.py:20-25`.
- "Continue in feature" (`api/scope.py` `accept`) passes the original prompt, the analysis and the worktree's commits to the new task.

**5.3 Review loop cap for graphs**
- Add an optional `max_rounds` on review edges (default 3) in `graph.py` (:240).
- When it's reached, or the reviewer repeats the same blocking findings twice, pause with a question to the user.
- Generalize the `REVISION_CHURN` check from `small_change.py:53-61`.

**5.4 Review weight**
- Skip `ux-review` and `capture` when no UI files changed.
- Raise feature-lite's step budget only through the existing "Allow 20 more steps".

**5.5 Skip approval for an approved brief**
- Add a run variable `approved_brief` (path + content hash). A human node marked `skippable_if: approved_brief` auto-approves and records why, using the `FeedbackIsolationGuard` approach (`feedback.py:204-246`).
- In `feature-designed`, an approved `design-approval` lets `plan-approval` pass unless the plan changes the design spec.

---

## Order and size

Phase 1 is first and the largest; it prevents the most chats. Phases 2 and 5.1 are small and can follow right after. Phases 3 and 4 are medium. Phase 5.2–5.5 is last.

## Verification

- **Phase 1:**
  - `make lint-python` and `make smoke` pass on main.
  - Re-adding a call to an undefined name makes `lint-python` fail.
  - Restarting from the UI with that change shows the error and keeps the old backend running.
  - The smoke empty-repo scenario passes.
  - Restarting while a task waits at plan approval re-asks the question instead of failing.
- **Phase 4:**
  - Fake-backend smoke scenarios cover a limit error (the run pauses with `resume_at`, then resumes) and a repeated `blocked` (the run pauses with a question after the second identical result).
- **Phases 2 and 3:** manual check, run by Artur:
  - Submit a small UI feedback item.
  - Confirm the acceptance screen shows "How to run" first, plus 400px and 1280px screenshots in both themes.
  - Confirm UX review findings reference `design-system/` tokens.
- **Phase 5:**
  - Smoke scenario: a reviewer that returns the same findings 3 times pauses at round 3.
  - Manual: submit an over-scoped `small-change` and confirm "Continue in feature" appears and carries the context.
