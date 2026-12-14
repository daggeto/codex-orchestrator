import type { AssistantMode, AssistantSession } from './types';

function decoded(path: string): string {
  try { return decodeURIComponent(path); } catch { return path; }
}

/** Router pathnames keep percent-encoding (task ids contain ":" and "+"), so compare decoded paths. */
export function samePath(a: string | undefined, b: string | undefined): boolean {
  return a != null && b != null && decoded(a) === decoded(b);
}

/** A toolbar open belongs to this page, even if another page has a saved chat. */
export function pageSessionKey(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>, modes: Iterable<AssistantMode>): string | undefined {
  const registered = [...modes].filter(mode => samePath(mode.origin.path, path));
  if (activeKey && samePath(sessions[activeKey]?.origin.path, path)) return activeKey;
  return registered.at(-1)?.key;
}

/** Hide the old page immediately, before the navigation effect closes the panel. */
export function panelOnPage(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>): boolean {
  return !activeKey || samePath(sessions[activeKey]?.origin.path, path);
}
