# GitHub integration

The orchestrator reads pull request state through the GitHub CLI. Install `gh` and run `gh auth login` once. Repositories whose `origin` isn't on github.com show a short "GitHub is not connected" note instead of a list.

## Where PRs show up

- **Repository page:** every open PR, with checks, review state, merge conflicts, labels and Vercel links. If a worktree has the PR's branch checked out, the row links to that worktree and its latest task.
- **Worktree page:** only the PR for that worktree's branch.
- **Task page:** a compact PR line for the task's branch. Tasks started from a brief also say which brief they came from.
- **Sidebar and repository list:** a colored dot next to worktrees with an open PR (green means passing, amber running, red failing or conflicting), plus open PR and brief counts on each repository card.

The server caches PR lists for 30 seconds. The Refresh button skips the cache.

## Vercel links

- **Vercel** opens the deployment page from the PR's Vercel check.
- **Preview** opens the deployed preview URL, taken from the GitHub deployment Vercel creates for the PR head commit.

Preview URLs are looked up in the background, so they can show up one refresh after the PR itself.

## Briefs

To capture an idea quickly, open a PR that adds a markdown file explaining it, then give the PR the `brief` label.

1. On the repository page, the PR shows a **Start planning** button.
2. That opens the task starter with the `feature` workflow, draft publication on, and the PR branch preselected as **Continue on this branch**.
3. The task works on the PR branch itself. If a worktree already has that branch checked out, the task reuses it. Otherwise a new worktree checks it out. Approved commits are pushed to the same PR.
4. The workflow gets the brief appended to its task description under `## Brief`: the markdown files the PR adds or changes. If there are none, it gets the PR description.
5. Once the task is accepted, the `brief` label is removed. The result is recorded as a `github.label_removed` or `github.label_failed` task event.

Git can't check out one branch in two places. If the main checkout has the PR branch checked out, switch it to another branch first.

## Base branch for new tasks

When the task composer starts from the main checkout, it has a **Base branch** selector. You can pick any local branch, origin branch or open PR branch:

- By default, a new `orch/...` worktree branch is cut from the selected branch.
- With **Continue on this branch** checked, the task works on the selected branch directly instead.
