import { Link } from 'react-router';
import type { WorkspaceRecord } from '../types';
import type { useWorkspaceMerge } from '../useWorkspaceMerge';
import { mergeNoticeState } from '../workspaceHub';
import { Button } from './ui/Button';
import { buttonVariants } from './ui/primitives/button';
import { Notice } from './ui/Notice';

export function MergeNotice({ workspace, merge, stale, showDetails, backToMain, testUrl }: {
  workspace: WorkspaceRecord; merge: ReturnType<typeof useWorkspaceMerge>; stale: boolean; showDetails: () => void; backToMain: string; testUrl?: string;
}) {
  const state = mergeNoticeState(workspace, merge);
  const disabled = !!merge.eligibility.error || stale || merge.submitting || (!merge.uncertain && (merge.busy || !(merge.eligibility.data?.eligible || merge.eligibility.data?.can_commit)));
  const commitDisabled = !!merge.eligibility.error || stale || merge.submitting;
  if (state === 'hidden') return null;
  if (state === 'error') return <Notice tone="danger" title="Couldn't check merge status." action={<Button onClick={merge.eligibility.refresh}>Retry</Button>}>{merge.eligibility.error}</Notice>;
  if (state === 'uncertain') return <Notice tone="waiting" title="Checking the saved merge attempt." action={<Button disabled={disabled} onClick={() => void merge.merge()}>Check saved merge attempt</Button>}>{merge.error || 'Reconcile it before retrying or archiving.'}</Notice>;
  if (state === 'busy') return <Notice tone="running" title={merge.operation?.phase === 'committing' ? 'Committing changes…' : 'Merging…'} />;
  if (state === 'merged') return <Notice tone="done" title={<>Merged into <code>main</code>.</>} action={<Link to={backToMain}>Back to main</Link>} />;
  if (state === 'blocked') {
    const details = merge.eligibility.data?.blocker_details ?? [];
    const first = details[0]?.message ?? merge.eligibility.data?.blockers[0];
    const more = Math.max(details.length, merge.eligibility.data?.blockers.length ?? 0) - 1;
    const cleanable = details.some(blocker => blocker.cleanup);
    return <Notice tone="info" title={first} action={<Button onClick={showDetails}>{cleanable ? 'Show details and clean up' : 'Show git details'}</Button>}>
      {more > 0 && <p>{more === 1 ? 'One more thing also blocks this merge.' : `${more} more things also block this merge.`}</p>}
    </Notice>;
  }
  return <Notice tone={state === 'failed' ? 'danger' : 'info'} title={state === 'failed' ? merge.operation?.error_message || merge.error || 'Merge failed.' : <>All tasks finished. Test it, then merge <code>{workspace.branch}</code> into <code>main</code>.</>}
    action={<><Button variant="primary" disabled={disabled} onClick={() => void merge.merge()}>{state === 'failed' ? 'Retry merge' : 'Merge into main'}</Button>
      {merge.eligibility.data?.can_commit && !merge.busy && !merge.uncertain && <Button disabled={commitDisabled} onClick={() => void merge.merge(true)}>Commit and merge</Button>}
      {state === 'failed' && <Button onClick={showDetails}>Show git details</Button>}
      {testUrl && <a className={buttonVariants({ variant: 'outline' })} href={testUrl} target="_blank" rel="noreferrer">Open test instance</a>}</>}>
    {!!merge.operation?.conflict_paths.length && <p>Conflicts: {merge.operation.conflict_paths.join(', ')}</p>}
  </Notice>;
}
