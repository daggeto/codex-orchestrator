import type { AgentAdapter, ActionCard, AgentTurn } from './types';
import type { BuilderReply } from '../types';
export async function request<T>(path: string, body: unknown, signal: AbortSignal, timeoutMs = 300000): Promise<T> {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)]) });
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
type WorkspaceReply = { reply: string; changed_files: string[] };
function workspaceTurn(result: WorkspaceReply): AgentTurn {
  const files = result.changed_files || [];
  const shown = files.slice(0, 20).map(f => `- \`${f}\``).join('\n') + (files.length > 20 ? `\n- …and ${files.length - 20} more` : '');
  return { reply: files.length ? `${result.reply}\n\n**Files changed this turn**\n${shown}` : result.reply };
}
export function workspaceAgent(workspaceId: string, taskId?: string): AgentAdapter {
  return {
    async send({ messages, include, choice, turnId }, signal) {
      return workspaceTurn(await request<WorkspaceReply>('/api/assistant/workspace', { workspace_id: workspaceId, task_id: taskId, turn_id: turnId, messages, include, ...choice }, signal, 960000));
    },
    /** Reattach to a turn the server kept running across a reload. The server long-polls, so this loops until it ends. */
    async resume(turnId, signal) {
      for (;;) {
        const response = await fetch(`/api/assistant/workspace/turns/${encodeURIComponent(turnId)}`, { signal });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
        if (result.status !== 'running') return workspaceTurn(result);
      }
    },
  };
}
