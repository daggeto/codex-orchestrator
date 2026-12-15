import { useResource } from '../useResource';
import type { MergeOperation, WorkspaceRecord } from '../types';
import type { useWorkspaceMerge } from '../useWorkspaceMerge';
import { MergeBlockers } from './MergeBlockers';
import { RecoveryHistory } from './RecoveryHistory';

export function GitDetails({ workspace, merge, stale }: { workspace: WorkspaceRecord; merge: ReturnType<typeof useWorkspaceMerge>; stale: boolean }) {
  const id = workspace.workspace_id;
  const operation = merge.operation;
  // Incident reports can arrive after the immutable merge outcome.
  const recoveryHistory = useResource<{ operation: MergeOperation }>(operation && ['merged', 'already_integrated', 'failed', 'recovery_required'].includes(operation.state)
    ? `/api/workspaces/${encodeURIComponent(id)}/merges/${encodeURIComponent(operation.operation_id)}` : null);
  const eligibility = merge.eligibility.data;
  return <>
    <p>Source: <code>{eligibility?.source_branch || workspace.branch}</code> <code>{eligibility?.source_sha}</code></p>
    <p>Destination: local <code>main</code> <code>{eligibility?.destination_sha}</code><br /><code>{eligibility?.destination_path || 'No verified main checkout'}</code></p>
    {eligibility && eligibility.can_commit === undefined && <p className="muted">Restart the orchestrator service to load Commit and merge. Eligibility updates automatically.</p>}
    {eligibility && <MergeBlockers workspaceId={id} eligibility={eligibility} disabled={stale} refresh={merge.eligibility.refresh} />}
    {!!eligibility?.dirty_checkouts?.length && <>
      <p>Merge to main preserves local changes and merges committed work. Git will stop if local changes would be overwritten. Commit and merge explicitly commits all listed changes first.</p>
      {eligibility.dirty_checkouts.map(checkout => <div key={checkout.path}><p>Changes in {checkout.path === eligibility.destination_path ? 'destination main' : 'source worktree'}: <code>{checkout.path}</code></p>
        <pre className="code-block">{checkout.status}</pre>
        <p><code>M</code> = modified, <code>A</code> = added, <code>D</code> = deleted, <code>??</code> = untracked. The first column shows staged changes; the second shows unstaged changes.</p>
      </div>)}
    </>}
    {merge.error && <p>{merge.error}</p>}
    <RecoveryHistory key={operation?.operation_id} incidents={recoveryHistory.data?.operation.recoveries ?? operation?.recoveries}
      workspace historyUrl={operation ? `/api/workspaces/${encodeURIComponent(id)}/merges/${encodeURIComponent(operation.operation_id)}` : undefined}
      retryBase={!stale && operation?.source_workspace_id === id && operation?.state === 'failed' ? `/api/workspaces/${encodeURIComponent(id)}/recoveries` : undefined}
      refresh={() => { recoveryHistory.refresh(); merge.eligibility.refresh(); }} />
    {operation && <>
      <p>{operation.state === 'merged' ? `Merged into local main at ${operation.destination_path}. Commit: ${operation.resulting_sha}.` : operation.state === 'already_integrated' ? `Already integrated into local main at ${operation.destination_path}. Commit: ${operation.resulting_sha}.` : operation.error_message || operation.state}</p>
      <p>Attempt source: <code>{operation.source_branch}</code> at <code>{operation.source_sha}</code></p>
      {operation.commits?.map(commit => <p key={commit.sha}>Committed <code>{commit.sha}</code>: {commit.message}<br /><code>{commit.path}</code></p>)}
      {!!operation.conflict_paths.length && <p>Conflicts: {operation.conflict_paths.join(', ')}</p>}
      {operation.diagnostics && <pre className="code-block">{operation.diagnostics}</pre>}
    </>}
    {workspace.archive && <p>Archive: {workspace.archive.stage} {workspace.archive.path} {workspace.archive.error}</p>}
  </>;
}
