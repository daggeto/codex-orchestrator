import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { useNavigation } from '../navigation';

/** A browser tab bound to one server terminal session in one workspace. */
export interface TerminalTab { id: string; workspaceId: string; title: string; createdAt: number }
export interface TerminalSessionInfo {
  session_id: string; workspace_id: string; path?: string; title?: string;
  persistent: boolean; alive: boolean; attached: number; created_at: number; last_output_at: number | null;
}
export interface TerminalState { tabs: TerminalTab[]; activeId: string | null; closed: TerminalTab[]; open: boolean; width: number }

export function pruneTabs(state: TerminalState, live: Set<string>, now = Date.now()): TerminalState {
  // A navigation poll may have started before a newly opened workspace existed.
  const keep = (tab: TerminalTab) => live.has(tab.workspaceId) || now - tab.createdAt <= 60_000;
  const tabs = state.tabs.filter(keep);
  const closed = state.closed.filter(keep);
  if (tabs.length === state.tabs.length && closed.length === state.closed.length) return state;
  const activeId = tabs.some(tab => tab.id === state.activeId) ? state.activeId : tabs[0]?.id ?? null;
  return { ...state, tabs, closed, activeId, open: state.open && tabs.length > 0 };
}

const storageKey = 'orchestrator.terminal.tabs.v1';
const MAX_CLOSED = 20;
export const MIN_WIDTH = 320;
const empty: TerminalState = { tabs: [], activeId: null, closed: [], open: false, width: 560 };

const isTab = (value: unknown): value is TerminalTab => !!value && typeof value === 'object'
  && typeof (value as TerminalTab).id === 'string' && /^[A-Za-z0-9_-]{8,64}$/.test((value as TerminalTab).id)
  && typeof (value as TerminalTab).workspaceId === 'string' && typeof (value as TerminalTab).title === 'string';

function load(): TerminalState {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null');
    if (!saved || typeof saved !== 'object') return empty;
    const tabs = Array.isArray(saved.tabs) ? saved.tabs.filter(isTab) : [];
    const closed = Array.isArray(saved.closed) ? saved.closed.filter(isTab).slice(0, MAX_CLOSED) : [];
    const activeId = tabs.some((tab: TerminalTab) => tab.id === saved.activeId) ? saved.activeId : tabs[0]?.id ?? null;
    const width = typeof saved.width === 'number' && saved.width >= MIN_WIDTH ? saved.width : empty.width;
    return { tabs, closed, activeId, open: !!saved.open && tabs.length > 0, width };
  } catch { return empty; }
}

export function newSessionId() {
  try { return crypto.randomUUID(); }
  catch { return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join(''); }
}

/** Ctrl+Shift+T reopens the last closed terminal tab (Cmd+Shift+T is reserved by browsers). */
export const isReopenShortcut = (event: KeyboardEvent) =>
  event.type === 'keydown' && event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code === 'KeyT';

export interface TerminalTabs extends TerminalState {
  openFor: (workspaceId: string, title: string, options?: { newTab?: boolean }) => void;
  activate: (id: string) => void;
  close: (id: string) => void;
  reopen: (id?: string) => void;
  adopt: (session: TerminalSessionInfo, title: string) => void;
  forget: (id: string) => void;
  kill: (id: string) => Promise<void>;
  setOpen: (open: boolean) => void;
  setWidth: (width: number) => void;
  rename: (id: string, title: string) => void;
}

const Context = createContext<TerminalTabs | null>(null);

export function TerminalProvider({ children }: { children: ReactNode }) {
  const navigation = useNavigation();
  const workspaces = navigation.data?.workspaces;
  const live = useMemo(() => workspaces && new Set(workspaces
    .filter(workspace => !['archiving', 'archived'].includes(workspace.status))
    .map(workspace => workspace.workspace_id)), [workspaces]);
  const [state, setState] = useState<TerminalState>(load);
  // Hide stale tabs before child connection effects run, then persist the pruning.
  const reconciledState = useMemo(() => live ? pruneTabs(state, live) : state, [state, live]);
  useEffect(() => { if (live) setState(previous => pruneTabs(previous, live)); }, [live]);
  useEffect(() => { try { localStorage.setItem(storageKey, JSON.stringify(state)); } catch { /* Storage is optional. */ } }, [state]);
  useEffect(() => { document.documentElement.style.setProperty('--terminal-width', `${state.width}px`); }, [state.width]);

  const remove = (previous: TerminalState, id: string): TerminalState => {
    const index = previous.tabs.findIndex(tab => tab.id === id);
    const tabs = previous.tabs.filter(tab => tab.id !== id);
    const activeId = previous.activeId !== id ? previous.activeId : tabs[Math.min(index, tabs.length - 1)]?.id ?? null;
    return { ...previous, tabs, activeId, open: previous.open && tabs.length > 0 };
  };

  const openFor = useCallback((workspaceId: string, title: string, options: { newTab?: boolean } = {}) => setState(previous => {
    if (!options.newTab) {
      const existing = previous.tabs.find(tab => tab.workspaceId === workspaceId);
      if (existing) return { ...previous, activeId: existing.id, open: true };
      const closed = previous.closed.find(tab => tab.workspaceId === workspaceId);
      if (closed) return { ...previous, tabs: [...previous.tabs, closed], closed: previous.closed.filter(tab => tab !== closed), activeId: closed.id, open: true };
    }
    const tab = { id: newSessionId(), workspaceId, title, createdAt: Date.now() };
    return { ...previous, tabs: [...previous.tabs, tab], activeId: tab.id, open: true };
  }), []);

  const close = useCallback((id: string) => setState(previous => {
    const tab = previous.tabs.find(item => item.id === id);
    if (!tab) return previous;
    // Closing only detaches the browser; the shell keeps running on the server.
    return { ...remove(previous, id), closed: [tab, ...previous.closed.filter(item => item.id !== id)].slice(0, MAX_CLOSED) };
  }), []);

  const reopen = useCallback((id?: string) => setState(previous => {
    const tab = id ? previous.closed.find(item => item.id === id) : previous.closed[0];
    if (!tab) return previous;
    return { ...previous, tabs: [...previous.tabs, tab], closed: previous.closed.filter(item => item !== tab), activeId: tab.id, open: true };
  }), []);

  const adopt = useCallback((session: TerminalSessionInfo, title: string) => setState(previous => {
    if (previous.tabs.some(tab => tab.id === session.session_id)) return { ...previous, activeId: session.session_id, open: true };
    const tab = { id: session.session_id, workspaceId: session.workspace_id, title, createdAt: session.created_at * 1000 };
    return { ...previous, tabs: [...previous.tabs, tab], closed: previous.closed.filter(item => item.id !== tab.id), activeId: tab.id, open: true };
  }), []);

  const forget = useCallback((id: string) => setState(previous => ({ ...remove(previous, id), closed: previous.closed.filter(tab => tab.id !== id) })), []);

  const kill = useCallback(async (id: string) => {
    const response = await fetch(`/api/terminal/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!response.ok) {
      const result = await response.json().catch(() => null);
      throw new Error(typeof result?.error === 'string' ? result.error : `Could not kill the terminal (${response.status})`);
    }
    forget(id);
  }, [forget]);

  const value = useMemo<TerminalTabs>(() => ({
    ...reconciledState, openFor, close, reopen, adopt, forget, kill,
    activate: id => setState(previous => ({ ...previous, activeId: id, open: true })),
    setOpen: open => setState(previous => ({ ...previous, open: open && previous.tabs.length > 0 })),
    setWidth: width => setState(previous => ({ ...previous, width: Math.max(MIN_WIDTH, Math.round(width)) })),
    rename: (id, title) => setState(previous => ({ ...previous, tabs: previous.tabs.map(tab => tab.id === id ? { ...tab, title } : tab) })),
  }), [reconciledState, openFor, close, reopen, adopt, forget, kill]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!isReopenShortcut(event) || !state.closed.length) return;
      event.preventDefault();
      reopen();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [state.closed.length, reopen]);

  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useTerminalTabs() {
  const value = useContext(Context);
  if (!value) throw new Error('TerminalProvider is required');
  return value;
}

export async function listTerminalSessions(): Promise<{ sessions: TerminalSessionInfo[]; tmux: boolean }> {
  const response = await fetch('/api/terminal/sessions', { signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error(`Could not list terminal sessions (${response.status})`);
  return response.json();
}

/** Recent plain-text output of a session. The hook for parsing terminal results; nothing acts on it yet. */
export async function readTerminalOutput(sessionId: string, lines = 200): Promise<{ session_id: string; source: 'tmux' | 'buffer'; text: string }> {
  const response = await fetch(`/api/terminal/sessions/${encodeURIComponent(sessionId)}/output?lines=${lines}`, { signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`Could not read terminal output (${response.status})`);
  return response.json();
}
