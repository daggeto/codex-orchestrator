import { useRef, useState } from 'react';
import { post } from '../api';
import { useResource } from '../useResource';
import { useWorkspaceMerge } from '../useWorkspaceMerge';
import type { MergeOperation } from '../types';
import { Button } from './ui/Button';
import { MergeBlockers } from './MergeBlockers';

export function MergeAndArchive({ workspaceId, disabled }: { workspaceId: string; disabled: boolean }) {
  const merge = useWorkspaceMerge(workspaceId);
  // Merge results are immutable in the hook. Cleanup has its own lifecycle.
  const endpoint = `/api/workspaces/${encodeURIComponent(workspaceId)}`;
  const status = useResource<{ operation: MergeOperation }>(merge.operation
    ? `${endpoint}/merges/${encodeURIComponent(merge.operation.operation_id)}` : null);
  const operation = status.data?.operation ?? merge.operation;
  const check = merge.eligibility.data;
  const [error, setError] = useState('');
  const [retrying, setRetrying] = useState(false);
  const retryLock = useRef(false);
  const cleanup = operation?.archive_after_merge ? operation.cleanup_status : null;
  const succeeded = operation && ['merged', 'already_integrated'].includes(operation.state);
  const cleaning = succeeded && (cleanup === 'pending' || cleanup === 'running');
  const sourceDirty = check?.dirty_checkouts?.some(item => item.path !== check.destination_path);
  const recovery = operation?.recoveries?.[0];
  const attempt = recovery?.attempt_history?.at(-1);
  const progress = cleaning
    ? { label: 'Cleaning up', description: 'The merge is complete; Orchestrator is removing the worktree and archiving its tasks.' }
    : merge.submitting
      ? { label: 'Checking merge', description: 'Orchestrator is checking the worktree and main before starting the merge.' }
      : operation?.state === 'accepted'
        ? { label: 'Preparing merge', description: 'Orchestrator has accepted the merge and is preparing both checkouts.' }
        : operation?.state === 'running'
          ? operation.phase === 'committing'
            ? { label: 'Saving changes', description: 'Orchestrator is committing the selected changes before merging into main.' }
            : recovery?.status === 'working' && attempt?.status === 'working'
              ? { label: 'Resolving conflicts', description: 'An agent is resolving merge conflicts so Orchestrator can finish the merge.' }
              : recovery
                ? { label: 'Completing merge', description: 'Orchestrator is checking the conflict resolution and completing the merge into main.' }
                : { label: 'Merging into main', description: 'Orchestrator is merging the worktree branch into local main.' }
          : null;
  async function retry() {
    if (!operation || retryLock.current) return;
    retryLock.current = true; setRetrying(true); setError('');
    try { await post(`${endpoint}/merges/${encodeURIComponent(operation.operation_id)}/cleanup`, {}); }
    catch (reason) { setError(String(reason)); }
    finally { retryLock.current = false; setRetrying(false); status.refresh(); }
  }
  if (succeeded && cleanup === 'completed') {
    return <section className="workspace-merge" aria-label="Merge and archive">
      <h3>Merged and archived</h3>
      <p role="status">Merged into project main. Worktree removed and tasks archived.</p>
      <p>Destination: <code>{operation.destination_path}</code></p>
      {operation.resulting_sha && <p>Commit: <code>{operation.resulting_sha}</code></p>}
    </section>;
  }
  return <section className="workspace-merge" aria-label="Merge and archive">
    <h3>Merge worktree to main</h3>
    <p>Merges into project main, stops the test instance, saves a recovery archive, removes the worktree, and archives every task in it. Task conversations remain available. Worktree attachments are deleted.</p>
    {check?.destination_path && <p>Destination: <code>{check.destination_path}</code></p>}
    {check?.dirty_checkouts?.map(item => <div key={item.path}>
      <p>Uncommitted changes: <code>{item.path}</code></p>
      <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{item.status}</pre>
    </div>)}
    {check?.can_commit && <p>Commit and merge commits all listed changes, including changes in destination main.</p>}
    {progress ? <div className="merge-progress" role="status" aria-live="polite" aria-atomic="true">
      <span className="merge-progress-spinner" aria-hidden="true" />
      <div><strong>{progress.label}</strong><p>{progress.description}</p></div>
    </div> : <Button disabled={disabled || (!merge.uncertain && (merge.busy || !!merge.eligibility.error || !!sourceDirty || !check?.eligible || cleanup === 'completed'))}
      onClick={() => void merge.merge(false, true)}>
      {merge.uncertain ? 'Check saved merge attempt' : 'Merge to main and archive'}
    </Button>}
    {!progress && check?.can_commit && <Button disabled={disabled || merge.busy || !!merge.eligibility.error}
      onClick={() => void merge.merge(true, true)}>Commit, merge and archive</Button>}
    {!progress && merge.uncertain && <p role="status">The saved merge attempt has no confirmed outcome. Choose Check saved merge attempt to look it up or resume the same request.</p>}
    {succeeded && cleanup === 'failed' && <div role="alert"><p>Merged into main, but cleanup needs attention: {operation.cleanup_error}</p>
      <Button disabled={disabled || retrying} onClick={() => void retry()}>{retrying ? 'Retrying…' : 'Retry cleanup'}</Button>
    </div>}
    {operation && ['failed', 'recovery_required'].includes(operation.state) && <p role="alert">{operation.error_message || 'Merge did not complete. Worktree retained.'}</p>}
    {!progress && !(succeeded && operation.archive_after_merge) && check && <MergeBlockers workspaceId={workspaceId} eligibility={check} disabled={disabled} refresh={merge.eligibility.refresh} />}
    {(error || merge.error || merge.eligibility.error || status.error) && <p role="alert">{error || merge.error || merge.eligibility.error || status.error}</p>}
  </section>;
}
