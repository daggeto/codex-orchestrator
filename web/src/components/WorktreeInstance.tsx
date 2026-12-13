import { useState } from 'react';
import { get, post, send } from '../api';
import { useResource } from '../useResource';
import { Button } from './ui/Button';
import { ResourceState } from './ui/ResourceState';

import type { InstanceStatus as Instance } from '../types';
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
      ? "Stopping the test instance didn't finish within 60 seconds. Check the status below before trying again."
      : "The test instance didn't respond within 60 seconds. Check the status and log below before trying again.";
  }
  if (reason instanceof Error && reason.message) return reason.message;
  return stop ? "Couldn't stop the test instance." : "Couldn't start the test instance.";
}

export function WorktreeInstance({ workspaceId, disabled, resource: supplied, onOpenSetup }: { workspaceId: string; disabled: boolean; resource?: ReturnType<typeof useWorktreeInstance>; onOpenSetup?: (view: 'chat' | 'files', options?: {includeLog?: boolean}) => void }) {
  const path = `/api/workspaces/${encodeURIComponent(workspaceId)}/instance`;
  const fallback = useWorktreeInstance(workspaceId, !supplied);
  const resource = supplied || fallback;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [localSetup, setLocalSetup] = useState<{view: 'chat' | 'files'; includeLog?: boolean; checkout: string} | null>(null);
  function openSetup(view: 'chat' | 'files', options?: {includeLog?: boolean}) {
    if (onOpenSetup) { onOpenSetup(view, options); return; }
    // The completed-task page also embeds these controls.
    void get<{workspace: {path: string}}>(`/api/workspaces/${encodeURIComponent(workspaceId)}`)
      .then(result => setLocalSetup({view, ...options, checkout: result.workspace.path}))
      .catch(reason => setError(String(reason)));
  }
  const setupPanel = localSetup && <DevSetupSheet workspaceId={workspaceId} checkout={localSetup.checkout} initialView={localSetup.view} includeLog={localSetup.includeLog} running={resource.data?.state === 'running'} onClose={() => setLocalSetup(null)} onSaved={resource.refresh} />;
  async function act(stop: boolean) {
    setBusy(true);
    setError('');
    try {
      if (stop) {
        await send<Instance>('DELETE', path, undefined, resource.data?.runner === 'docker' ? 150000 : 60000);
      } else {
        await post<Instance>(path, {}, resource.data?.runner === 'docker' ? 30000 : 60000);
      }
    } catch (reason) {
      const timed = ['TimeoutError', 'AbortError'].includes((reason as Error)?.name);
      setError(resource.data?.runner === 'docker' && timed ? (stop ? 'Removing containers is taking longer than expected. Check the log and status before trying again.' : 'Docker did not respond in time. Check the status before trying again.') : errorText(reason, stop));
    }
    finally { setBusy(false); resource.refresh(); }
  }
  const view = instanceView(resource.data, resource);
  if (resource.data?.runner === 'docker' || !resource.data) {
    const status = resource.data;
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
      </Notice> : <p>{view.copy}</p>}
      {view.state === 'invalid' && <pre>{status?.setup?.reason}</pre>}
      {view.state === 'unavailable' && <Button disabled={busy} onClick={() => void checkAgain()}>{busy ? 'Checking…' : 'Check again'}</Button>}
      {['missing', 'invalid'].includes(view.state) && <Button disabled={disabled} onClick={() => openSetup('chat')}>Set up Docker</Button>}
      {view.state === 'running' && status?.url && <p><a href={status.url} target="_blank" rel="noreferrer">Open test app ↗</a></p>}
      {(view.state === 'ready' || failed && status?.failure?.kind !== 'cleanup') && <Button disabled={busy || disabled || !!resource.error} onClick={() => void act(false)}>Start test instance</Button>}
      {(active || failed && status?.failure?.kind === 'cleanup') && <Button disabled={busy} onClick={() => void act(true)}>{busy ? 'Please wait…' : status?.failure?.kind === 'cleanup' ? 'Remove containers' : 'Stop test instance'}</Button>}
      {view.state === 'running' && <ul className="instance-services">{status?.services?.map(service => <li key={`${service.name}:${service.port}`}><a href={service.url} target="_blank" rel="noreferrer">{service.name} 127.0.0.1:{service.port}</a>{service.primary ? ' (primary)' : ''}</li>)}</ul>}
      {failed && <>
        <p>Log: <code>{status?.log_path}</code></p>
        <Disclosure title="Show last log lines"><pre>{status?.failure?.log_tail}</pre></Disclosure>
        <Button disabled={disabled} onClick={() => openSetup('chat', {includeLog: true})}>Ask the agent to fix</Button>
      </>}
      {view.state !== 'loading' && <Button variant="ghost" disabled={disabled} onClick={() => openSetup('files')}>Edit Docker setup</Button>}
    </div>;
  }
  const running = resource.data?.state === 'running';
  const starting = resource.data?.state === 'starting';
  const retained = running || resource.data?.state === 'failed';
  return <div className="workspace-merge">
    {setupPanel}
    <h3>Test this worktree</h3>
    <p className="muted">Runs this worktree’s frontend and API on separate local ports with a fresh database. Live tasks and history are not copied. Stopping retains the temporary data and logs; starting again creates a fresh instance.</p>
    {running && resource.data?.url && <p><a href={resource.data.url} target="_blank" rel="noreferrer">Open test app ↗</a></p>}
    <Button disabled={busy || starting || (!running && disabled) || !resource.data || !!resource.error} onClick={() => void act(running)}>
      {busy || starting ? 'Please wait…' : running ? 'Stop test instance' : 'Start test instance'}
    </Button>
    {retained && !running && <Button disabled={busy} onClick={() => void act(true)}>Stop remaining processes</Button>}
    {resource.data?.state === 'failed' && <ResourceState error>The test instance exited. Check the log before restarting.</ResourceState>}
    {resource.data?.log_path && <p className="muted">Log: <code>{resource.data.log_path}</code><br />Data: <code>{resource.data.data_dir}</code></p>}
    <Button variant="ghost" disabled={disabled} onClick={() => openSetup('files')}>Docker setup</Button>
    {(error || resource.error) && <ResourceState error>{error || (resource.httpStatus === 404 ? 'Restart the orchestrator backend to enable test instances.' : resource.error)}</ResourceState>}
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
