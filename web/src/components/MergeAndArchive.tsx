import { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { post } from '../api';
import { useResource } from '../useResource';
import { useWorkspaceMerge } from '../useWorkspaceMerge';
import type { MergeEligibility, MergeOperation, WorkspaceRecord } from '../types';
import { Button } from './ui/Button';
import { Disclosure } from './ui/Disclosure';
import { MergeBlockers } from './MergeBlockers';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './ui/primitives/alert-dialog';

const fileCount = (status: string) => status.split('\n').filter(line => line.trim()).length;

/** Last commit and files that are not committed, read from the same check that guards the merge. */
export function WorktreeFacts({ workspace, check }: { workspace: WorkspaceRecord; check?: MergeEligibility }) {
  if (!check) return null;
  const changed = check.dirty_checkouts?.filter(item => item.path !== check.destination_path) || [];
  const main = check.dirty_checkouts?.filter(item => item.path === check.destination_path) || [];
  const files = changed.reduce((n, item) => n + fileCount(item.status), 0);
  const list = [...changed, ...main];
  return <div className="worktree-facts">
    <dl>
      <dt>Branch</dt><dd><code title={workspace.path}>{check.source_branch || workspace.branch}</code></dd>
      {check.source_sha && <><dt>Last commit</dt><dd><code>{check.source_sha.slice(0, 10)}</code></dd></>}
      <dt>Not committed</dt><dd>{files ? `${files} ${files === 1 ? 'file' : 'files'}` : 'Nothing'}</dd>
    </dl>
    {list.length > 0 && <Disclosure title={main.length ? 'Show changed files, including main' : 'Show changed files'}>
      {list.map(item => <div key={item.path}><p><code>{item.path}</code></p><pre>{item.status}</pre></div>)}
    </Disclosure>}
  </div>;
}

/**
 * One merge button that says what it will do, confirmed before anything runs.
 * `actionSlot` moves the button (for the phone action bar) and `factsSlot` moves the checkout facts.
 */
export function MergeAndArchive({ workspace, disabled, primary = false, note, factsSlot, actionSlot }: {
  workspace: WorkspaceRecord; disabled: boolean; primary?: boolean; note?: string;
  factsSlot?: HTMLElement | null; actionSlot?: HTMLElement | null;
}) {
  const workspaceId = workspace.workspace_id;
  const merge = useWorkspaceMerge(workspaceId);
  // Merge results are immutable in the hook. Cleanup has its own lifecycle.
  const endpoint = `/api/workspaces/${encodeURIComponent(workspaceId)}`;
  const status = useResource<{ operation: MergeOperation }>(merge.operation
    ? `${endpoint}/merges/${encodeURIComponent(merge.operation.operation_id)}` : null);
  const operation = status.data?.operation ?? merge.operation;
  const check = merge.eligibility.data;
  const [error, setError] = useState('');
  const [retrying, setRetrying] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const retryLock = useRef(false);
  const cleanup = operation?.archive_after_merge ? operation.cleanup_status : null;
  const succeeded = operation && ['merged', 'already_integrated'].includes(operation.state);
  const cleaning = succeeded && (cleanup === 'pending' || cleanup === 'running');
  const dirty = check?.dirty_checkouts || [];
  const sourceDirty = dirty.some(item => item.path !== check?.destination_path);
  const recovery = operation?.recoveries?.[0];
  const attempt = recovery?.attempt_history?.at(-1);
  const progress = cleaning
    ? { label: 'Cleaning up', description: 'The merge is complete. Orchestrator is removing the worktree and archiving its tasks.' }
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
    return <section className="merge-flow" aria-label="Merge and archive">
      <p role="status"><strong>Merged and archived.</strong> The work is in main, the worktree is removed and its tasks are archived.</p>
      {operation.resulting_sha && <p>Commit: <code>{operation.resulting_sha.slice(0, 10)}</code> in <code>{operation.destination_path}</code></p>}
    </section>;
  }
  const committing = !!check?.can_commit;
  // Only main has edits: the branch can also be merged without touching them.
  const plainToo = committing && !sourceDirty && !!check?.eligible;
  const ready = merge.uncertain || !merge.busy && !merge.eligibility.error && cleanup !== 'completed' && (committing || !!check?.eligible && !sourceDirty);
  const label = merge.uncertain ? 'Check saved merge attempt' : committing ? 'Commit, merge and archive' : 'Merge and archive';
  const run = (commit: boolean) => { setConfirming(false); void merge.merge(commit, true); };
  const button = <Button variant={primary ? 'primary' : 'secondary'} disabled={disabled || !ready}
    onClick={() => merge.uncertain ? void merge.merge(false, true) : setConfirming(true)}>{label}</Button>;
  const facts = <WorktreeFacts workspace={workspace} check={check} />;
  const problem = error || merge.error || merge.eligibility.error || status.error;
  return <section className="merge-flow" aria-label="Merge and archive">
    {factsSlot === undefined ? facts : factsSlot && createPortal(facts, factsSlot)}
    {primary && !progress && !succeeded && ready && !merge.uncertain && <div className="state-block"><h3>What merging will do</h3>
      <p>{committing ? 'Commit the changed files, merge' : 'Merge'} this branch into main, then remove the worktree and archive its tasks. You confirm before anything runs.</p></div>}
    {progress && <div className="merge-progress" role="status" aria-live="polite" aria-atomic="true">
      <span className="merge-progress-spinner" aria-hidden="true" />
      <div><strong>{progress.label}</strong><p>{progress.description}</p></div>
    </div>}
    {!progress && merge.uncertain && <p role="status">The saved merge attempt has no confirmed outcome. Check it to look it up or resume the same request.</p>}
    {succeeded && cleanup === 'failed' && <div role="alert"><p>Merged into main, but cleanup needs attention: {operation.cleanup_error}</p>
      <Button disabled={disabled || retrying} onClick={() => void retry()}>{retrying ? 'Retrying…' : 'Retry cleanup'}</Button>
    </div>}
    {operation && ['failed', 'recovery_required'].includes(operation.state) && <p role="alert">{operation.error_message || 'The merge did not complete. The worktree is kept.'}</p>}
    {!progress && !(succeeded && operation.archive_after_merge) && check && <MergeBlockers workspaceId={workspaceId} eligibility={check} disabled={disabled} refresh={merge.eligibility.refresh} />}
    {problem && <p role="alert" className="error">{problem}</p>}
    {!progress && note && <p className="muted">{note}</p>}
    {!progress && (actionSlot ? createPortal(button, actionSlot) : <div className="merge-flow-action">{button}</div>)}
    <AlertDialog open={confirming && !progress} onOpenChange={setConfirming}>
      <AlertDialogContent initialFocus={cancel} className="merge-confirm">
        <AlertDialogHeader><AlertDialogTitle>{committing ? 'Commit, merge and archive?' : 'Merge and archive?'}</AlertDialogTitle>
          <AlertDialogDescription>This merges <code>{check?.source_branch}</code> into main at <code>{check?.destination_path}</code>.</AlertDialogDescription></AlertDialogHeader>
        <ul>
          {committing && dirty.map(item => <li key={item.path}>Commits {fileCount(item.status)} changed {fileCount(item.status) === 1 ? 'file' : 'files'} in {item.path === check?.destination_path ? 'main' : 'this worktree'} first</li>)}
          <li>Stops the test instance and removes this worktree, after saving a recovery archive</li>
          <li>Archives every task in this worktree and deletes its attached files. Conversations stay available</li>
        </ul>
        <AlertDialogFooter><AlertDialogCancel ref={cancel}>Cancel</AlertDialogCancel>
          {plainToo && <Button onClick={() => run(false)}>Merge without committing main</Button>}
          <Button variant="primary" disabled={disabled || !ready} onClick={() => run(committing)}>{label}</Button></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </section>;
}
