import type { AgentAdapter, ActionCard, AgentTurn } from './types';
import type { BuilderReply } from '../types';
export async function request<T>(path: string, body: unknown, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: AbortSignal.any([signal, AbortSignal.timeout(300000)]) });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}
export function builderAgent(kind: 'workflow' | 'profile', draft: unknown, editing?: string): AgentAdapter {
  return { async send({ messages, include, choice }, signal) {
    const result = await request<BuilderReply>('/api/builder/assistant', { kind, editing, draft: include.includes('draft') ? draft : undefined, ...choice, messages }, signal);
    const cards: ActionCard[] = result.proposal ? [{ id: crypto.randomUUID(), kind: 'apply-proposal', title: `Proposed ${kind}`, effect: 'Updates the form. Review it before saving.', primary: 'Apply to form', afterMessageId: '', status: 'waiting', payload: { proposal: result.proposal, problems: result.problems } }] : [];
    return { reply: result.reply, cards };
  } };
}
export function investigateAgent(taskId: string): AgentAdapter {
  return { send: ({ messages, include, findings, choice }, signal) => request<AgentTurn>('/api/assistant/investigate', { task_id: taskId, messages, include, findings, ...choice }, signal) };
}
