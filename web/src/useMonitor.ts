import { useEffect, useState } from 'react';
import { appendEvent, connectionState, get, parseEvent, snapshot } from './api';
import type { MonitorEvent, Selection, Snapshot } from './types';

const empty: Snapshot = { agents: [], tasks: [], runs: [], workspaces: [] };
export function useMonitor() {
  const [hasSnapshot, setHasSnapshot] = useState(false);
  const [data, setData] = useState(empty);
  const [selection, select] = useState<Selection>(null);
  const [events, setEvents] = useState<MonitorEvent[]>([]);
  const [reachable, setReachable] = useState<boolean | null>(null);
  const [streamOpen, setStreamOpen] = useState(false);
  const [stale, setStale] = useState(true);
  const [error, setError] = useState('');
  const [gap, setGap] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    let busy = false;
    let pending = false;
    let debounce: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const refresh = async () => {
      if (disposed) return;
      if (busy) { pending = true; return; }
      busy = true;
      try {
        await get('/health', controller.signal);
        if (!disposed) setReachable(true);
        const next = await snapshot(controller.signal);
        if (!disposed) {
          setData(next); setHasSnapshot(true); setStale(false); setError(''); setUpdatedAt(new Date().toLocaleTimeString());
        }
      } catch (err) {
        if (!disposed) {
          setStale(true); setError(err instanceof Error ? err.message : 'API request failed');
          // A snapshot endpoint can fail while the instance remains reachable.
          try { await get('/health', controller.signal); if (!disposed) setReachable(true); }
          catch { if (!disposed) setReachable(false); }
        }
      } finally {
        busy = false;
        if (pending && !disposed) { pending = false; void refresh(); }
      }
    };
    const stream = new EventSource('/api/events');
    stream.onopen = () => { setStreamOpen(true); void refresh(); };
    stream.onerror = () => { setStreamOpen(false); setGap(true); setStale(true); void refresh(); };
    stream.onmessage = event => {
      const parsed = parseEvent(event.data);
      if (!parsed || parsed.topic === 'stream.ready') return;
      // Change notifications drive refreshes; they are not activity worth listing.
      if (parsed.topic !== 'data.changed') setEvents(previous => appendEvent(previous, parsed));
      if (/^(agent\.|work\.|workflow\.|data\.changed$)/.test(parsed.topic) && !debounce) {
        debounce = setTimeout(() => { debounce = undefined; void refresh(); }, 250);
      }
    };
    void refresh();
    // Events trigger refreshes; the timer only covers gaps. Hidden tabs skip it.
    const interval = setInterval(() => { if (document.visibilityState !== 'hidden') void refresh(); }, 10_000);
    return () => {
      disposed = true; controller.abort(); stream.close(); clearInterval(interval); clearTimeout(debounce);
    };
  }, []);
  return { data, hasSnapshot, selection, select, events, connection: connectionState(reachable, streamOpen), stale, error, gap, updatedAt };
}
