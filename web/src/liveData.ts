import { QueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useSyncExternalStore } from 'react';

/**
 * Live data: one shared cache plus server change events.
 *
 * The server publishes `data.changed` with the tasks, workspaces, agents and
 * tables that were written. Queries declare the topics they depend on and are
 * refetched only when one of them changes. Until the stream says the change
 * feed is live (older server, connection down), queries keep their polling.
 */
export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: true, refetchIntervalInBackground: false } },
});

/** Fallback refresh for topic-backed queries while the change feed is live. */
export const LIVE_FALLBACK_MS = 30_000;

export interface ChangeEvent { tables: string[]; tasks: string[]; workspaces: string[]; agents: string[] }

function segments(path: string) {
  return path.split('?')[0].split('/').filter(Boolean).map(part => { try { return decodeURIComponent(part); } catch { return part; } });
}

/** Topics a GET path depends on, or null when it reads state outside the database (git, files, GitHub). */
export function topicsFor(path: string): string[] | null {
  const [api, root, id, child] = segments(path);
  if (api !== 'api') return null;
  if (root === 'navigation') return ['table:tasks', 'table:workspaces', 'table:repositories', 'table:archives'];
  if (root === 'tasks' && !id) return ['table:tasks'];
  if (root === 'tasks' && id && !child) return [`task:${id}`];
  if (root === 'workspaces' && id === 'archived') return ['table:workspaces', 'table:archives'];
  if (root === 'workspaces' && id && (!child || ['tasks', 'archive', 'merges', 'interview'].includes(child))) return [`workspace:${id}`];
  if (root === 'agents' && id && child === 'events') return [`agent:${id}`];
  if (root === 'feedback') return ['table:feedback', 'table:tasks'];
  if (root === 'interview-workflows') return ['table:tasks'];
  if (root === 'missions') return ['table:missions', 'table:tasks'];
  if (root === 'repositories' && id && child === 'missions') return ['table:missions', 'table:tasks'];
  return null;
}

export function changedTopics(change: ChangeEvent): Set<string> {
  return new Set([
    ...change.tables.map(name => `table:${name}`), ...change.tasks.map(id => `task:${id}`),
    ...change.workspaces.map(id => `workspace:${id}`), ...change.agents.map(id => `agent:${id}`),
  ]);
}

let live = false;
const liveListeners = new Set<() => void>();
const topicListeners = new Set<(topics: Set<string>) => void>();
function setLive(value: boolean) { if (live !== value) { live = value; liveListeners.forEach(listener => listener()); } }

// Coalesce bursts (an agent streaming output) into at most one refetch per window.
const BATCH_MS = 500;
let pending: Set<string> | null = null;
function deliver(topics: Set<string>) {
  if (pending) { topics.forEach(topic => pending!.add(topic)); return; }
  pending = new Set(topics);
  setTimeout(() => {
    const batch = pending!; pending = null;
    void queryClient.invalidateQueries({ predicate: query => (query.meta?.topics as string[] | undefined)?.some(topic => batch.has(topic)) ?? false });
    topicListeners.forEach(listener => listener(batch));
  }, BATCH_MS);
}

function refreshEverything() {
  void queryClient.invalidateQueries({ predicate: query => !!query.meta?.topics });
  topicListeners.forEach(listener => listener(new Set(['*'])));
}

let stream: EventSource | null = null;
function connect() {
  if (stream || typeof EventSource === 'undefined') return;
  stream = new EventSource('/api/events?pattern=data.changed');
  stream.onmessage = message => {
    let event: { topic?: string; payload?: Partial<ChangeEvent> };
    try { event = JSON.parse(message.data); } catch { return; }
    if (event.topic === 'stream.ready') {
      // Anything written while we were disconnected was missed; refetch once.
      if (!live) refreshEverything();
      setLive(true);
    } else if (event.topic === 'data.changed' && event.payload) {
      const { tables = [], tasks = [], workspaces = [], agents = [] } = event.payload;
      deliver(changedTopics({ tables, tasks, workspaces, agents }));
    }
  };
  // EventSource reconnects by itself; poll until it says ready again.
  stream.onerror = () => setLive(false);
}

/** True while server change events are flowing, so polling can slow down. */
export function useLiveFeed(): boolean {
  useEffect(connect, []);
  return useSyncExternalStore(listener => { liveListeners.add(listener); return () => liveListeners.delete(listener); }, () => live, () => false);
}

/** Calls `onChange` when any of `topics` changes (or after a reconnect). */
export function useTopicChange(topics: string[], onChange: () => void) {
  const latest = useRef(onChange); latest.current = onChange;
  const key = topics.join('\n');
  useEffect(() => {
    connect();
    const wanted = new Set(key.split('\n').filter(Boolean));
    const listener = (changed: Set<string>) => { if (changed.has('*') || [...wanted].some(topic => changed.has(topic))) latest.current(); };
    topicListeners.add(listener);
    return () => { topicListeners.delete(listener); };
  }, [key]);
}

/** True while the page is visible; background tabs should not poll. */
export function usePageVisible(): boolean {
  return useSyncExternalStore(listener => { document.addEventListener('visibilitychange', listener); return () => document.removeEventListener('visibilitychange', listener); },
    () => document.visibilityState !== 'hidden', () => true);
}
