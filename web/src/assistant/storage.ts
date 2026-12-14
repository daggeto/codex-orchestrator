import type { BuilderMessage } from '../types';
export function readJson<T>(storage: () => Storage, key: string): T | null {
  try { return JSON.parse(storage().getItem(key) || 'null') as T | null; } catch { return null; }
}
export function writeJson(storage: () => Storage, key: string, value: unknown) {
  try { storage().setItem(key, JSON.stringify(value)); } catch { /* Optional storage. */ }
}
export function removeStored(key: string) {
  try { localStorage.removeItem(key); sessionStorage.removeItem(key); } catch { /* Optional storage. */ }
}
/** Planner chats live in localStorage so they survive reloads; older chats were kept in sessionStorage. */
function readChat(key: string): BuilderMessage[] {
  return readJson<BuilderMessage[]>(() => localStorage, key) || readJson<BuilderMessage[]>(() => sessionStorage, key) || [];
}
/** Carry a chat over to a new key, e.g. when a new workflow is created and gets its real name. */
export function moveChat(from: string, to: string) {
  const messages = readChat(from);
  if (messages.length) writeJson(() => localStorage, to, messages);
  removeStored(from);
}


import type { AssistantSession } from './types';
export const STORAGE_KEY = 'orchestrator.assistant.v1';
export function prune(sessions: Record<string, AssistantSession>) {
  return Object.fromEntries(Object.values(sessions).sort((a, b) => b.updatedAt - a.updatedAt).slice(0, 20).map(s => [s.key, { ...s, messages: s.messages.slice(-100) }]));
}
export function reconcile(s: AssistantSession): AssistantSession {
  return { ...s, cards: s.cards.map(c => c.status === 'running' ? { ...c, status: 'failed', error: 'Interrupted before it finished. Retry is safe.' } : c), error: s.messages.at(-1)?.role === 'user' && !s.pendingTurn ? 'the page reloaded before a reply arrived' : s.error };
}
