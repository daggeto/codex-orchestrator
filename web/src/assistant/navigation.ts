import type { AssistantMode, AssistantSession } from './types';

/** A toolbar open belongs to this page, even if another page has a saved chat. */
export function pageSessionKey(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>, modes: Iterable<AssistantMode>): string | undefined {
  const registered = [...modes].filter(mode => mode.origin.path === path);
  if (activeKey && sessions[activeKey]?.origin.path === path) return activeKey;
  return registered.at(-1)?.key;
}

/** Hide the old page immediately, before the navigation effect closes the panel. */
export function panelOnPage(path: string, activeKey: string | null, sessions: Record<string, AssistantSession>): boolean {
  return !activeKey || sessions[activeKey]?.origin.path === path;
}
