import type { TaskView, WorkspaceRecord } from '../types';
import { Button } from '../components/ui/Button';
import { useAssistantMode } from './useAssistantMode';
import { investigateAgent } from './agents';
import { buildFixTaskPayload } from './actions';
export function InvestigateButton({ data, workspace }: { data: TaskView; workspace?: WorkspaceRecord }) {
  const { task, workflow, steps } = data;
  const enabled = task.status === 'failed' || ['failed', 'paused', 'interrupted'].includes(workflow?.status || '') || !!data.failure_recovery;
  const failed = [...steps].reverse().find(s => s.status === 'failed' && (!workflow || s.run_id === workflow.run_id));
  const ref = task.task_id.slice(-6);
  const assistant = useAssistantMode(enabled ? { key: `investigate:${task.task_id}`, title: 'Investigate', origin: { label: `Task #${ref}`, path: `/tasks/${encodeURIComponent(task.task_id)}` },
    context: [{ id: 'task', label: `Task #${ref} · ${task.title}`, title: task.task_id }, ...(failed ? [{ id: 'step', label: `Failed at ${failed.step_id}`, prefix: 'Failed at', value: failed.step_id, mono: true }] : []), ...(workspace?.kind === 'worktree' ? [{ id: 'branch', label: `Branch ${workspace.branch}`, prefix: 'Branch', value: workspace.branch, mono: true }] : [])],
    agent: investigateAgent(task.task_id), autoStart: `Investigate why Task #${ref} failed.`, findings: true,
    final: { label: 'Fix from findings', card: session => ({ id: crypto.randomUUID(), kind: 'start-task', title: `Start a task to fix Task #${ref}`, effect: 'Starts a small-change task using these Findings. Publication is disabled.', primary: 'Start fix task', afterMessageId: session.messages.at(-1)?.id || '', status: 'waiting', payload: structuredClone(buildFixTaskPayload(task, workspace, session.findings)), idempotencyKey: crypto.randomUUID() }) }
  } : null);
  return enabled ? <Button onClick={assistant.open}>Investigate</Button> : null;
}
