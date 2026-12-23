# UI tests

Orch uses Playwright tests as the visual check in every repository it works on.
The rule has two halves, because agents choose whether to follow a skill:

- **The `playwright-tests` skill** (`src/orchestrator/skills.py`) is added to every
  workflow step that may edit the task checkout. It says to cover each UI change
  with a test on fake data, with screenshots at 400px and 1280px in light and dark.
  A `skills/playwright-tests.toml` file replaces the built-in text.
- **Orch runs the tests itself** (`src/orchestrator/workflows/ui_tests.py`) when
  such a step finishes and the task has changed UI files. Agents never run them:
  Chromium cannot start inside the Codex macOS sandbox.

## What happens after a UI change

1. Orch finds the nearest `playwright.config.*` and runs its tests, for at most 10 minutes.
2. If a screenshot is missing, Orch takes it, commits it and runs the tests again.
3. Failures go back to the agent that made the change, at most twice. A run that
   cannot start and a visual change without a test are each raised once.
4. The reviewer gets the result and the new, changed or failing screenshots. The
   person sees the same screenshots when they are asked to accept the work.

Nothing here blocks or fails a task. When tests cannot run, the reviewer is told why
and reviews the source. Single-agent tasks get the skill, but Orch does not run the
tests for them, and the agent is told to say so.

## Setting up a repository

The first agent that changes the UI adds Playwright if the repository has none. The
config must start the app on `ORCH_UI_PORT`, with `reuseExistingServer: false`, so a
test never opens another checkout's server. `web/playwright.config.ts` is an example.
To accept an intended change in looks, delete the old PNG file; Orch takes a new one.

Screenshots depend on the operating system. Take and compare them on the Mac that
runs Orch. A Linux CI job would need its own set.

## Safety

Agents write the test code, so Orch runs it with `sandbox-exec`: it can write only to
the task checkout and temporary folders, and can connect only to this machine, not to
Orch's own API port. Without `sandbox-exec` (any system but macOS) the tests are
reported as not run. The matching Chromium is installed once per Playwright version by
a clean copy in the data folder, `tools/playwright-<version>`.
