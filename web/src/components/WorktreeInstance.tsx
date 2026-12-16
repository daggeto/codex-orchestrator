import { useDevSetupMode } from '../assistant/useDevSetupMode';
import { useState } from 'react';
import { get, post, send } from '../api';
import { useResource } from '../useResource';
import { Button } from './ui/Button';

import type { InstanceStatus as Instance, WorkspaceRecord } from '../types';
import { Notice } from './ui/Notice';
import { DevSetupSheet } from './DevSetupSheet';
import { Disclosure } from './ui/Disclosure';

export function useWorktreeInstance(workspaceId: string, enabled = true) {
  return useResource<Instance>(enabled ? `/api/workspaces/${encodeURIComponent(workspaceId)}/instance` : null);
}

function errorText(reason: unknown, stop: boolean): string {
  const name = (reason as { name?: string })?.name;
  if (name === 'TimeoutError' || name === 'AbortError') {
    return stop
      ? 'Removing containers is taking longer than expected. Check the log and status before trying again.'
      : 'Docker did not respond in time. Check the status before trying again.';
  }
  if (reason instanceof Error && reason.message) return reason.message;
  return stop ? "Couldn't stop the test instance." : "Couldn't start the test instance.";
}

export function WorktreeInstance({ workspace, disabled, resource: supplied, onOpenEditor }: { workspace: WorkspaceRecord; disabled: boolean; resource?: ReturnType<typeof useWorktreeInstance>; onOpenEditor?: () => void }) {
  const workspaceId = workspace.workspace_id;
  const path = `/api/workspaces/${encodeURIComponent(workspaceId)}/instance`;
  const fallback = useWorktreeInstance(workspaceId, !supplied);
  const resource = supplied || fallback;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [localSetup, setLocalSetup] = useState(false);
  const openEditor = onOpenEditor || (() => setLocalSetup(true));
  const setupPanel = localSetup && <DevSetupSheet workspaceId={workspaceId} checkout={workspace.path} running={resource.data?.state === 'running'} onClose={() => setLocalSetup(false)} onSaved={resource.refresh} />;
  async function act(stop: boolean) {
    setBusy(true);
    setError('');
    try {
      if (stop) await send<Instance>('DELETE', path, undefined, 150000);
      else await post<Instance>(path, {}, 30000);
    } catch (reason) {
      setError(errorText(reason, stop));
    }
    finally { setBusy(false); resource.refresh(); }
  }
  const view = instanceView(resource.data, resource);
  const status = resource.data;
  useDevSetupMode({ workspace, state: view.state, logPath: status?.log_path, disabled, onApplied: resource.refresh, openEditor });
  async function checkAgain() {
    setBusy(true); setError('');
    try { await get(path + '?refresh=1'); } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); resource.refresh(); }
  }
  const failed = view.state === 'failed';
  const active = ['building', 'starting', 'running'].includes(view.state);
  return <div className="workspace-merge instance-docker">
    {setupPanel}
    <h3>Test this worktree</h3>
    <p className="muted">Each start builds fresh containers and volumes. Stopping removes them.</p>
    {(error || resource.error || view.notice) ? <Notice key={`${view.state}:${status?.failure?.kind || ''}`} tone="danger" title={error || resource.error || view.notice}>
      {view.state === 'unavailable' && <p>Start Docker Desktop, OrbStack or Colima, then check again. {status?.docker?.reason}</p>}
    </Notice> : <p>{view.state === 'missing' ? 'No Docker setup. Ask the Assistant (⌘J) to prepare one, or create .orch/dev/compose.yaml in the editor.' : view.copy}</p>}
    {view.state === 'invalid' && <pre>{status?.setup?.reason}</pre>}
    {view.state === 'unavailable' && <Button disabled={busy} onClick={() => void checkAgain()}>{busy ? 'Checking…' : 'Check again'}</Button>}
    {view.state === 'running' && status?.url && <p><a href={status.url} target="_blank" rel="noreferrer">Open test app ↗</a></p>}
    {(view.state === 'ready' || failed && status?.failure?.kind !== 'cleanup') && <Button disabled={busy || disabled || !!resource.error} onClick={() => void act(false)}>Start test instance</Button>}
    {(active || failed && status?.failure?.kind === 'cleanup') && <Button disabled={busy} onClick={() => void act(true)}>{busy ? 'Please wait…' : status?.failure?.kind === 'cleanup' ? 'Remove containers' : 'Stop test instance'}</Button>}
    {view.state === 'running' && <ul className="instance-services">{status?.services?.map(service => <li key={`${service.name}:${service.port}`}><a href={service.url} target="_blank" rel="noreferrer">{service.name} 127.0.0.1:{service.port}</a>{service.primary ? ' (primary)' : ''}</li>)}</ul>}
    {failed && <>
      <p>Log: <code>{status?.log_path}</code></p>
      <Disclosure title="Show last log lines"><pre>{status?.failure?.log_tail}</pre></Disclosure>
    </>}
    {view.state !== 'loading' && <Button variant="ghost" disabled={disabled} onClick={openEditor}>Edit Docker setup</Button>}
  </div>;
}

/** State selection is separate from effects so polling cannot change action priority. */
export function instanceView(status: Instance | undefined, resource: { error?: string }) {
  if (!status) return {state: 'loading', copy: 'Checking Docker setup…', notice: resource.error};
  if (['building', 'starting', 'running', 'failed'].includes(status.state)) {
    const copy = status.state === 'building' ? 'Building images. The first build can take several minutes.'
      : status.state === 'starting' ? `Containers are up. Waiting for ${status.health?.service || 'the app'} to respond on ${status.health?.path || '/'}.`
      : status.state === 'running' ? 'Test instance is running.' : '';
    const kind = status.failure?.kind;
    const notice = status.state === 'failed' ? (kind === 'build' ? 'Image build failed.' : kind === 'readiness' ? 'Readiness timed out. ' + status.failure?.message : kind === 'cleanup' ? status.failure?.message : status.failure?.message || 'Containers failed during start.') : undefined;
    return {state: status.state, copy, notice};
  }
  // Missing setup remains actionable even when Docker has not been installed yet.
  if (status.setup?.state === 'missing') return {state: 'missing', copy: 'No Docker setup. Ask the agent to prepare one, or create .orch/dev/compose.yaml in the editor.'};
  if (status.docker?.state === 'unavailable') return {state: 'unavailable', copy: '', notice: 'Docker is unavailable.'};
  if (status.setup?.state === 'invalid') return {state: 'invalid', copy: '', notice: "The Docker setup has errors, so the test instance can't start."};
  if (status.setup?.state === 'ready' && status.docker?.state === 'available') return {state: 'ready', copy: 'Docker setup is ready.'};
  return {state: 'loading', copy: 'Checking Docker setup…'};
}
