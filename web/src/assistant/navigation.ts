import type { WorkspaceRecord } from '../types';
import type { AssistantMode, AssistantSession, ModeSuggestion } from './types';

function decoded(path: string): string {
  try { return decodeURIComponent(path); } catch { return path; }
}

/** Router pathnames keep percent-encoding (task ids contain ":" and "+"), so compare decoded paths. */
export function samePath(a: string | undefined, b: string | undefined): boolean {
  return a != null && b != null && decoded(a) === decoded(b);
}

/** A toolbar open belongs to this page, even if another page has a saved chat. */
export function pageSessionKey(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>, modes: Iterable<AssistantMode>): string | undefined {
  if (activeKey && onPage(sessions[activeKey], path)) return activeKey;
  return primaryMode(path, modes)?.key;
}

/** Hide the old page immediately, before the navigation effect closes the panel. */
export function panelOnPage(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>): boolean {
  return !activeKey || onPage(sessions[activeKey], path);
}

export function onPage(session: AssistantSession | undefined, path: string): boolean {
  return samePath(session?.origin.path, path) || !!session?.pages?.some(p => samePath(p, path));
}
export function primaryMode(path: string, modes: Iterable<AssistantMode>): AssistantMode | undefined {
  const registered = [...modes].filter(mode => samePath(mode.origin.path, path));
  return registered.find(mode => mode.primary) ?? registered.at(-1);
}
export function pageOffers(path: string, modes: Iterable<AssistantMode>, activeKey: string | null): ModeSuggestion[] {
  const offers = new Map<string, ModeSuggestion>();
  for (const mode of modes) if (samePath(mode.origin.path, path)) {
    for (const suggestion of mode.suggestions || []) if (typeof suggestion !== 'string' && suggestion.open !== activeKey && !offers.has(suggestion.open)) offers.set(suggestion.open, suggestion);
  }
  return [...offers.values()];
}
export function generalTarget(mode: AssistantMode | undefined, orch: { workspace?: import('../types').WorkspaceRecord | null; error?: string; loading: boolean }): { key?: string; reason?: string } {
  if (mode?.folderError) return { reason: mode.folderError };
  if (mode?.folder === null) return { reason: 'Loading this checkout…' };
  const workspace = mode?.folder ?? orch.workspace;
  if (workspace) {
    if (workspace.status !== 'active' || workspace.available === false) return { reason: "This checkout isn't active, so General chat can't work here." };
    return { key: `chat:workspace:${workspace.workspace_id}` };
  }
  return { reason: orch.loading ? 'Finding the Orch checkout…' : orch.error || 'The Orch Main checkout is unavailable.' };
}

/** Keep task history readable while preventing turns in a missing or inactive checkout. */
export function workspaceChatUnavailableReason(workspace: WorkspaceRecord | undefined, loading: boolean): string | undefined {
  if (!workspace) return loading ? 'Loading this checkout…' : "This task's checkout is unavailable.";
  if (workspace.status !== 'active' || workspace.available === false) return "This task's checkout is unavailable.";
  return undefined;
}
