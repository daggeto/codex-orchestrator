import { useState } from 'react';
import { Link } from 'react-router';
import { ApiError, post } from '../api';
import { Button } from './ui/Button';
import { Input } from './ui/primitives/input';

/** A task planned with a temporary workflow can keep it: this saves the graph (and its new profiles) as a workflow. */
export function SaveTempWorkflow({ taskId, disabled }: { taskId: string; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string[]>([]);
  const [saved, setSaved] = useState('');
  if (saved) return <p>Saved as <Link to={`/workflows/${encodeURIComponent(saved)}`}>{saved}</Link>.</p>;
  if (!open) return <Button size="sm" disabled={disabled} onClick={() => setOpen(true)}>Save as workflow</Button>;
  async function save() {
    setBusy(true); setError([]);
    try {
      const result = await post<{ workflow: string }>(`/api/tasks/${encodeURIComponent(taskId)}/save-workflow`, { name: name.trim() });
      setSaved(result.workflow);
    } catch (reason) {
      const problems = reason instanceof ApiError ? (reason.details as { problems?: { path: string; message: string }[] } | undefined)?.problems : undefined;
      setError(problems?.length ? problems.map(item => `${item.path ? `${item.path}: ` : ''}${item.message}`) : [reason instanceof Error ? reason.message : String(reason)]);
    } finally { setBusy(false); }
  }
  return <form className="save-temp-workflow" onSubmit={event => { event.preventDefault(); if (name.trim()) void save(); }}>
    <label>Workflow name<Input value={name} autoFocus placeholder="lowercase-with-dashes" onChange={event => setName(event.target.value)} /></label>
    <div className="task-plan-actions">
      <Button type="submit" size="sm" variant="primary" disabled={busy || !name.trim()}>{busy ? 'Saving…' : 'Save'}</Button>
      <Button size="sm" disabled={busy} onClick={() => { setOpen(false); setError([]); }}>Cancel</Button>
    </div>
    {!!error.length && <ul role="alert" className="error">{error.map(line => <li key={line}>{line}</li>)}</ul>}
  </form>;
}
