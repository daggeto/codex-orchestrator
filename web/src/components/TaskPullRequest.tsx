import { ExternalLink } from 'lucide-react';
import { useResource } from '../useResource';
import type { PullRequestList, TaskRecord, WorkspaceRecord } from '../types';
import { PullRequestBadges, PullRequestIcon } from './PullRequestState';
import { pullRequestPath } from './PullRequestList';

/** Compact live PR state for a task's branch, plus the brief it started from. */
export function TaskPullRequest({ task, workspace }: { task: TaskRecord; workspace?: WorkspaceRecord }) {
  const branch = workspace?.kind === 'worktree' ? workspace.branch : '';
  const resource = useResource<PullRequestList>(workspace && branch ? pullRequestPath(workspace.repository_id, branch) : null, 30000);
  const source = task.settings?.github_pr as { number?: number; url?: string; brief?: boolean } | undefined;
  const pull = resource.data?.pull_requests[0];
  if (!pull && !source?.url) return null;
  return <div className="task-pull-request">
    {pull && <>
      <a className="task-pull-request-link" href={pull.url} target="_blank" rel="noreferrer" title={`#${pull.number} ${pull.title}`}><PullRequestIcon pull={pull} />PR #{pull.number}</a>
      <PullRequestBadges pull={pull} counts={false} />
      {pull.vercel?.preview_url && <a href={pull.vercel.preview_url} target="_blank" rel="noreferrer"><ExternalLink aria-hidden="true" />Preview</a>}
    </>}
    {source?.brief && source.url && <a className="task-pull-request-source" href={source.url} target="_blank" rel="noreferrer">Started from brief #{source.number}</a>}
  </div>;
}
