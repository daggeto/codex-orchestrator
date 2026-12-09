import { useRef, useState, type RefObject } from 'react';
import { Link } from 'react-router';
import { Notice } from './ui/Notice';
import { ApiError, get } from '../api';
import { useResource } from '../useResource';
import { useNavigation } from '../navigation';
import type { WorkspaceRecord } from '../types';
import { Button } from './ui/Button';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './ui/primitives/alert-dialog';
interface Removal { state: 'uncertain' | 'accepted'; archiveId?: string; receipts?: string[] }
export function useWorkspaceRemoval(workspace: WorkspaceRecord | undefined, disabled: boolean, workspaceId: string) {
  const storage = `workspace-removal:${workspaceId}`;
  const navigation = useNavigation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [error, setError] = useState('');
  const [durable, setDurable] = useState(true);
  const [removal, setRemoval] = useState<Removal | null>(() => {
    try { const value = JSON.parse(sessionStorage.getItem(storage) || 'null'); return ['uncertain', 'accepted'].includes(value?.state) ? value : null; } catch { return null; }
  });
  const status = useResource<{ archive: { archive_id: string; stage: string; error?: string } }>(removal && workspace ? `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/archive` : null);
  function remember(value: Removal) {
    const next = { ...value, receipts: [...new Set([...(removal?.receipts || []), ...(removal?.archiveId ? [removal.archiveId] : []), ...(value.archiveId ? [value.archiveId] : [])])] };
    setRemoval(next);
    try { sessionStorage.setItem(storage, JSON.stringify(next)); } catch { setDurable(false); }
  }
  const matching = removal?.archiveId && status.data?.archive.archive_id === removal.archiveId;
  const retryable = !!matching && !status.error && status.data?.archive.stage === 'failed';
  async function remove() {
    if (!workspace || lock.current || disabled || removal && !retryable) return;
    lock.current = true; setBusy(true); setError('');
    let sent = false;
    try {
      if (removal) {
        const check = await get<{ archive: { archive_id: string; stage: string } }>(`/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/archive`);
        if (check.archive.archive_id !== removal.archiveId || check.archive.stage !== 'failed') throw new Error('Cleanup changed. Check its status before confirming a new removal.');
      }
      const latest = await get<{ workspaces: WorkspaceRecord[] }>('/api/navigation');
      const current = latest.workspaces.find(item => item.workspace_id === workspace.workspace_id);
      if (!current || current.kind !== 'worktree' || current.path !== workspace.path || ['archived', 'archiving', 'merging', 'merge_recovery_required'].includes(current.status) || current.available === false && !(retryable && current.status === 'archive_failed')) {
        throw new Error('Workspace eligibility changed. Refresh its status before removing it.');
      }
      // This API has no client request identity. Persist uncertainty and send only once.
      remember({ state: 'uncertain' }); sent = true;
      const response = await fetch(`/api/workspaces/${encodeURIComponent(workspace.workspace_id)}`, { method: 'DELETE', signal: AbortSignal.timeout(15000) });
      const result = await response.json();
      if (!response.ok) throw new ApiError(result.error || 'Removal was not confirmed', response.status);
      if (typeof result.archive_id !== 'string') throw new Error('Archive identity was not returned');
      remember({ state: 'accepted', archiveId: result.archive_id }); setOpen(false); status.refresh(); navigation.refresh();
    } catch (reason) {
      setError(`${String(reason)}${sent ? '. Acceptance is unconfirmed. Check workspace status before taking another action.' : ''}`);
      navigation.refresh(); status.refresh();
    } finally { lock.current = false; setBusy(false); }
  }
  return { open, setOpen, busy, error, durable, removal, status, matching, retryable,
    blocked: busy || !!removal && !retryable, remove, refresh: () => { status.refresh(); navigation.refresh(); } };
}
type RemovalResource = ReturnType<typeof useWorkspaceRemoval>;

export function RemoveWorkspaceDialog({ workspace, disabled, removal, dirtyCount, finalFocus }: {
  workspace: WorkspaceRecord; disabled: boolean; removal: RemovalResource; dirtyCount: number; finalFocus: RefObject<HTMLButtonElement | null>;
}) {
  const cancel = useRef<HTMLButtonElement>(null);
  return <AlertDialog open={removal.open} onOpenChange={removal.setOpen}>
    <AlertDialogContent initialFocus={cancel} finalFocus={finalFocus}>
      <AlertDialogHeader><AlertDialogTitle>Remove <code>{workspace.branch}</code>?</AlertDialogTitle>
        <AlertDialogDescription>{dirtyCount > 0 && <>{dirtyCount} uncommitted files will be lost. </>}Remove the checkout at <code>{workspace.path}</code> and cancel unfinished tasks in this workspace. All attachments owned by its tasks, including archived tasks, are permanently deleted. Task history is retained. Restoring history does not restore files or recreate the checkout.</AlertDialogDescription></AlertDialogHeader>
      {removal.error && <p role="alert" className="error">{removal.error}</p>}
      <AlertDialogFooter><AlertDialogCancel ref={cancel} disabled={removal.busy}>Cancel</AlertDialogCancel><Button variant="danger" disabled={disabled || removal.blocked} onClick={() => void removal.remove()}>{removal.busy ? 'Removing…' : 'Remove worktree'}</Button></AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>;
}

export function RemovalStatus({ removal: r, backToMain }: { removal: RemovalResource; backToMain: string }) {
  if (!r.removal && r.durable && !r.error && !r.status.error) return null;
  return <Notice tone={r.status.data?.archive.error || r.error || r.status.error ? 'danger' : r.removal?.state === 'accepted' ? 'running' : 'waiting'} action={<><Button onClick={r.refresh}>Check workspace status</Button><Link to={backToMain}>Back to main</Link></>}>
    {r.removal && <>{r.matching ? `Removal accepted. Cleanup stage: ${r.status.data!.archive.stage}.` : r.removal.state === 'accepted' ? 'Removal accepted. Waiting for its matching cleanup record.' : 'Removal acceptance is unconfirmed. This request will not be sent again automatically.'}
      {r.status.data && !r.matching && <p>Latest workspace archive: {r.status.data.archive.archive_id} · {r.status.data.archive.stage}. This record alone does not confirm your request.</p>}
      {!!r.removal.receipts?.length && <p>Accepted removal receipts: {r.removal.receipts.join(', ')}</p>}
      {r.matching && r.status.data?.archive.error && <p>{r.status.data.archive.error}</p>}</>}
    {!r.durable && <p>Removal recovery is held only in memory. Keep this page open.</p>}
    {r.error && !r.open && <p>{r.error}</p>}
    {r.status.error && <p>Cleanup status unavailable: {r.status.error}</p>}
  </Notice>;
}
