import { useState } from 'react';
import { post } from '../api';
import { useResource } from '../useResource';
import { Button } from './ui/Button';

interface PushStatus { branch: string | null; remote: boolean; ahead: number; behind: number; new_branch?: boolean; reason?: string }

/** Pushes the main checkout's current branch to origin. Never forces. */
export function PushMain({ workspaceId, disabled }: { workspaceId: string; disabled: boolean }) {
  const url = `/api/workspaces/${encodeURIComponent(workspaceId)}/push`;
  const status = useResource<PushStatus>(url, 10000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const data = status.data;
  async function push() {
    setBusy(true); setError(''); setDone('');
    try {
      const result = await post<PushStatus>(url, {}, 130000);
      setDone(`Pushed ${result.branch} to origin.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); status.refresh(); }
  }
  if (status.error) return <section><h2>Origin</h2><p className="muted">Push status unavailable: {status.error}</p></section>;
  if (!data) return <section><h2>Origin</h2><p className="muted">Checking origin…</p></section>;
  if (!data.remote || !data.branch) return <section><h2>Origin</h2><p className="muted">{data.reason}</p></section>;
  const summary = data.new_branch ? `origin has no ${data.branch} branch yet`
    : data.ahead === 0 && data.behind === 0 ? 'Up to date with origin'
      : [data.ahead && `${data.ahead} to push`, data.behind && `${data.behind} behind origin`].filter(Boolean).join(' · ');
  return <section><h2>Origin</h2>
    <p className="muted">{summary}</p>
    {data.behind > 0 && <p className="muted">Pull from origin first. Git rejects a push that would overwrite newer commits.</p>}
    <Button disabled={disabled || busy || data.ahead === 0 || data.behind > 0} onClick={() => void push()}>
      {busy ? 'Pushing…' : `Push ${data.branch} to origin`}
    </Button>
    <p className="muted">Pushes committed work only. Uncommitted changes stay local.</p>
    {done && <p role="status">{done}</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}
