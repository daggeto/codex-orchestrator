import { useRef, useState } from 'react';
import { post } from '../api';
import type { MergeBlocker, MergeEligibility } from '../types';
import { Button } from './ui/Button';
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from './ui/primitives/alert-dialog';

/** Every merge blocker in plain language, with a confirmed Clean up for leftover Git state. */
export function MergeBlockers({ workspaceId, eligibility, disabled, refresh }: { workspaceId: string; eligibility: MergeEligibility; disabled?: boolean; refresh: () => void }) {
  const details: MergeBlocker[] = eligibility.blocker_details?.length ? eligibility.blocker_details
    : eligibility.blockers.map(message => ({ code: 'other', path: null, message, action: null, cleanup: false }));
  const [confirming, setConfirming] = useState<MergeBlocker | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const cancel = useRef<HTMLButtonElement>(null);
  if (!details.length) return null;
  async function clean(blocker: MergeBlocker) {
    setBusy(true); setError('');
    try {
      await post(`/api/workspaces/${encodeURIComponent(workspaceId)}/git-cleanup`, { path: blocker.path, code: blocker.code });
      setConfirming(null);
      refresh();
    } catch (reason) {
      setError(String(reason instanceof Error ? reason.message : reason));
    } finally { setBusy(false); }
  }
  return <section aria-label="Merge blockers">
    <h3>{details.length === 1 ? 'One thing blocks this merge' : `${details.length} things block this merge`}</h3>
    <ul>{details.map((blocker, index) => <li key={`${blocker.code}:${blocker.path}:${index}`}>
      <p>{blocker.message}</p>
      {blocker.action && <p className="muted">{blocker.action}</p>}
      {blocker.cleanup && blocker.path && <Button disabled={disabled || busy} onClick={() => { setError(''); setConfirming(blocker); }}>Clean up</Button>}
    </li>)}</ul>
    {error && !confirming && <p role="alert" className="error">{error}</p>}
    <AlertDialog open={!!confirming} onOpenChange={open => { if (!open && !busy) setConfirming(null); }}>
      <AlertDialogContent initialFocus={cancel}>
        <AlertDialogHeader><AlertDialogTitle>Clean up Git state?</AlertDialogTitle>
          <AlertDialogDescription>{confirming?.message} {confirming?.action} Checkout: <code>{confirming?.path}</code></AlertDialogDescription></AlertDialogHeader>
        {error && <p role="alert" className="error">{error}</p>}
        <AlertDialogFooter><AlertDialogCancel ref={cancel} disabled={busy}>Cancel</AlertDialogCancel>
          <Button variant="primary" disabled={busy} onClick={() => confirming && void clean(confirming)}>{busy ? 'Cleaning up…' : 'Clean up'}</Button></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </section>;
}
