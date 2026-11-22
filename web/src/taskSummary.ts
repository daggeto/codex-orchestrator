import type { TaskView, WorkflowProgress, TaskRecord, InputRequest } from './types';
import { taskStatus } from './components/TaskRow';

export function questionCount(input: InputRequest) {
  return input.kind === 'backend_input' ? input.options.filter(value => value && typeof value === 'object' && 'id' in value).length || 1 : 1;
}
export function stagePhrase(progress: WorkflowProgress | null | undefined, task: TaskRecord) {
  if (['completed', 'cancelled'].includes(task.status)) return '';
  const step = progress?.steps.find(step => step.current);
  return step && progress ? `Stage ${progress.steps.indexOf(step) + 1} of ${progress.steps.length} · ${step.label}` : task.phase;
}
export function requiredAction(view: TaskView, { stale = false } = {}) {
  const { task, pending_input, plan_approval: plan, workflow_progress: progress } = view;
  const current = progress?.steps.find(step => step.current);
  const stage = current?.label || task.phase || 'the saved stage';
  const role = view.agents.find(agent => agent.agent_id === (pending_input[0]?.agent_id || current?.agent_id))?.role || current?.role || 'the agent';
  const result = (line: string, label?: string, targetId?: string) => ({ line, primary: label && targetId && !stale ? { label, targetId } : undefined });
  if (pending_input.length) return result(`Needs your input: ${pending_input.reduce((n, input) => n + questionCount(input), 0)} question(s) from ${role}.`, 'Answer questions', 'task-input');
  if (plan?.status === 'waiting') return result(`Needs your review: plan revision ${plan.revision} is ready for approval.`, 'Review plan', 'plan-approval');
  const incident = view.recoveries?.find(incident => incident.current);
  if (incident) return result(`Stopped at ${stage}: ${incident.result.summary || incident.issue}. The workflow assistant needs your decision.`, 'Review recovery', 'task-recovery');
  if (task.archived_at) return result('No recovery action is available: Restore this task before starting recovery.');
  if (task.kind === 'workflow' && (view.failure_recovery || view.workflow?.status === 'paused')) {
    const line = `Stopped at ${stage}: ${view.failure_recovery?.problem || 'Workflow paused'}.`;
    if (view.failure_recovery && view.scope_split) return result(line, 'Review scope options', 'continue-run');
    if (view.workflow && view.workflow.state?.phase !== 'waiting_for_plan_approval' && ['interrupted', 'failed', 'cancelled', 'paused'].includes(view.workflow.status)) return result(line, 'Review continuation', 'continue-run');
    return result(`${line} No saved stopped workflow is available to continue.`);
  }
  if (task.kind === 'agent' && ['failed', 'interrupted'].includes(task.status)) return result('No recovery action is available for a failed agent task. Archive it or start a new task from its workspace.');
  if (task.status === 'completed') return result('Completed. Nothing is needed from you.');
  if (task.status === 'cancelled') return result('Cancelled. Saved work is kept.');
  if (task.kind === 'agent' && taskStatus(task) === 'Ready') return result('Ready for your next message.', 'Reply', 'task-reply');
  if (task.status === 'queued') return result('Queued. Waiting for execution to start.');
  return result(`Working: ${role} on ${stage}. Nothing is needed from you right now.`);
}
export interface TaskActivity { id: string; time: string; summary: string; agent_id?: string | null; step_id?: string; outcome?: string }
export function taskActivity(view: TaskView): TaskActivity[] {
  const rows: TaskActivity[] = [];
  const add = (row: Omit<TaskActivity, 'time'> & { time?: string | null }) => { if (row.time && Number.isFinite(Date.parse(row.time))) rows.push({ ...row, time: row.time }); };
  for (const step of view.steps) {
    add({ id: `${step.execution_id}:start`, time: step.created_at, summary: `${step.step_id} started`, step_id: step.step_id, outcome: 'started', agent_id: step.agent_id });
    if (['completed', 'failed', 'interrupted', 'cancelled'].includes(step.status)) add({ id: `${step.execution_id}:end`, time: step.updated_at, summary: `${step.step_id} ${step.status}`, step_id: step.step_id, outcome: step.status, agent_id: step.agent_id });
  }
  for (const incident of view.recoveries || []) {
    add({ id: `${incident.incident_id}:opened`, time: incident.created_at, summary: `Recovery opened: ${incident.issue}`, agent_id: incident.agent_id });
    if (['recovered', 'superseded'].includes(incident.status)) add({ id: `${incident.incident_id}:closed`, time: incident.updated_at, summary: `Recovery ${incident.status}: ${incident.issue}`, agent_id: incident.agent_id });
  }
  for (const message of view.messages || []) add({ id: message.message_id, time: message.created_at, summary: { initial: 'Task submitted', followup: 'You sent a follow-up', input_response: 'You answered a question' }[message.origin] });
  for (const input of view.pending_input) add({ id: input.request_id, time: input.created_at, summary: `${view.agents.find(agent => agent.agent_id === input.agent_id)?.role || 'Agent'} asked ${questionCount(input)} question(s)`, agent_id: input.agent_id });
  if (['completed', 'failed', 'cancelled'].includes(view.task.status)) add({ id: `${view.task.task_id}:outcome`, time: view.task.completed_at, summary: `Task ${view.task.status}` });
  rows.sort((a, b) => Date.parse(b.time) - Date.parse(a.time) || a.id.localeCompare(b.id));
  const grouped: TaskActivity[] = [];
  for (let i = 0; i < rows.length;) {
    const row = rows[i++];
    if (!row.step_id) { grouped.push(row); continue; }
    const counts: Record<string, number> = { [row.outcome!]: 1 };
    while (i < rows.length && rows[i].step_id === row.step_id) { const outcome = rows[i++].outcome!; counts[outcome] = (counts[outcome] || 0) + 1; }
    grouped.push({ ...row, summary: `${row.step_id}: ${Object.entries(counts).map(([outcome, count]) => `${count} ${outcome}`).join(', ')}` });
  }
  return grouped;
}
