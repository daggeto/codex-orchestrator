import { useEffect, useRef, useState } from 'react';

export type BackendState = 'running' | 'starting' | 'stopped';
export type BackendAction = 'start' | 'stop' | 'restart';

/** Polls the dev-server backend supervisor and exposes start, stop and restart. */
export function useBackend() {
  const [state, setState] = useState<BackendState | null>(null);
  const [busy, setBusy] = useState<BackendAction | null>(null);
  const [error, setError] = useState('');
  // Set when a stop or restart timed out waiting for agent turns; Force interrupts them.
  const [forceable, setForceable] = useState<BackendAction | null>(null);
  const [connectionError, setConnectionError] = useState('');
  const pending = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      if (pending.current) return;
      try {
        const response = await fetch('/__backend', { signal: controller.signal });
        if (response.status === 409) return;
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Backend controls unavailable.');
        if (!['running', 'starting', 'stopped'].includes(result.state)) throw new Error('Backend controls require make dev or make preview.');
        if (!controller.signal.aborted && !pending.current) { setState(result.state); setConnectionError(''); }
      } catch (cause) {
        if (!controller.signal.aborted && !pending.current) {
          setState(null);
          setConnectionError(cause instanceof Error ? cause.message : 'Backend controls unavailable.');
        }
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);
  async function act(action: BackendAction, force = false) {
    if (pending.current) return;
    pending.current = true;
    setBusy(action); setError(''); setForceable(null);
    try {
      const headers: Record<string, string> = { 'X-Backend-Action': action };
      if (force) headers['X-Backend-Force'] = '1';
      const response = await fetch('/__backend', { method: 'POST', headers });
      const result = await response.json();
      if (!response.ok) {
        if (result.canForce && action !== 'start') setForceable(action);
        throw new Error(result.error || 'Backend action failed.');
      }
      setState(result.state);
      setConnectionError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Backend action failed.');
    } finally { pending.current = false; setBusy(null); }
  }
  const label = busy ? `${busy === 'start' ? 'starting' : busy === 'stop' ? 'stopping' : 'restarting'}…` : state || 'unavailable';
  return { state, busy, label, error, connectionError, forceable, act };
}
