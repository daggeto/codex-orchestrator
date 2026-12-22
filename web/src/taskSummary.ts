import type { TaskView, WorkflowProgress, TaskRecord, InputRequest } from './types';
import { planSummaries, reviewState } from './planSections';
import { taskStatus } from './components/TaskRow';

function capitalize(text: string) { return text.charAt(0).toUpperCase() + text.slice(1); }
function sentence(text: string) {
  const trimmed = text.trim();
  return capitalize(trimmed && !/[.!?…]$/.test(trimmed) ? `${trimmed}.` : trimmed);
}
function recordedCause(details: string, fix: string): NonNullable<RequiredAction['cause']> {
  return { line: details.split('\n')[0].slice(0, 240) || 'No cause was recorded.',
    full: details.includes('\n') || details.length > 240 ? details : undefined, fix };
}
export function questionCount(input: InputRequest) {
  return input.kind === 'backend_input' ? input.options.filter(value => value && typeof value === 'object' && 'id' in value).length || 1 : 1;
}
export function stagePhrase(progress: WorkflowProgress | null | undefined, task: TaskRecord) {
  if (['completed', 'cancelled'].includes(task.status)) return '';
  const step = progress?.steps.find(step => step.current);
  return step && progress ? `Stage ${progress.steps.indexOf(step) + 1} of ${progress.steps.length} · ${step.label}` : task.phase;
}
export function workflowLabel(id: string) { return capitalize(id.replaceAll('-', ' ').toLowerCase()); }
export function recommendedScope(view: TaskView) {
  const split = view.scope_split;
  const item = split?.suggestions.find(suggestion => suggestion.recommended);
  return { item, created: !!item?.task_id,
    startable: !!item && !item.task_id && !!split?.can_start && item.available && !view.task.archived_at };
}
type RequiredAction = {
  line: string; next: string; reason?: string; progress?: string; cause?: { line: string; full?: string; fix: string };
  primary?: { label: string; targetId: string; action?: 'restore' };
};
function reviewTarget(view: TaskView) {
  const steps = view.workflow_progress?.steps || [];
  const index = steps.findIndex(step => step.current);
  const routes = steps[index]?.routes;
  return { approved: routes && 'approved' in routes ? routes.approved : index >= 0 ? steps[index + 1]?.label : undefined,
    revision: routes?.changes_requested };
}
function reviewNext(view: TaskView) {
  const { approved, revision } = reviewTarget(view);
  const forward = approved === null ? 'approve to finish the workflow' : approved ? `approve to start ${approved}` : 'approve to continue the workflow';
  return `Next: ${forward}, or request changes to ${revision ? `send it back to ${revision}` : 'send it back for revision'}.`;
}
export function reviewHint(view: TaskView) {
  const { approved } = reviewTarget(view);
  return `${approved === null ? 'Approving finishes the workflow' : approved ? `Approving starts ${approved}` : 'Approving continues the workflow'}. Requesting changes sends your notes back for revision.`;
}
export function requiredAction(view: TaskView, { stale = false } = {}): RequiredAction {
  const { task, pending_input, plan_approval: plan, workflow_progress: progress } = view;
  const current = progress?.steps.find(step => step.current);
  const stage = current?.label || task.phase || 'the saved stage';
  const role = view.agents.find(agent => agent.agent_id === (pending_input[0]?.agent_id || current?.agent_id))?.role || current?.role || 'the agent';
  const result = (line: string, next: string, label?: string, targetId?: string, cause?: RequiredAction['cause'], action?: 'restore'): RequiredAction => ({
    line: sentence(line), next, cause, primary: label && targetId && !stale ? { label, targetId, action } : undefined,
  });
  const input = pending_input[0];
  if (input?.kind === 'review') {
    const review = reviewState(input.options);
    const preparer = (review ? `${review.author.label} (${review.author.role})` : '') || planSummaries(input.options).find(summary => summary.label.trim())?.label.trim()
      || reviewTarget(view).revision || role;
    return result(`${preparer} prepared a plan for your approval.`, reviewNext(view), 'Review plan', 'task-input');
  }
  if (input?.kind === 'approval') return result(`${role} needs your approval to continue.`, `Next: ${role} continues after your decision.`, 'Review request', 'task-input');
  if (input) {
    const count = pending_input.reduce((n, item) => n + questionCount(item), 0);
    return result(`${role} asked ${count} ${count === 1 ? 'question' : 'questions'}.`, `Next: ${role} continues after you answer.`, 'Answer questions', 'task-input');
  }
  if (plan?.status === 'waiting') return result(`${plan.author} prepared plan revision ${plan.revision} for your approval.`, `Next: approve to start ${reviewTarget(view).approved || 'implementation'}, or send it back to a planning agent.`, 'Review plan', 'plan-approval');
  const incident = view.recoveries?.find(incident => incident.current);
  if (incident) return result(incident.result.summary || incident.issue, 'Next: review the recommended recovery.', 'Review recovery', 'task-recovery', recordedCause(incident.issue, incident.result.next_action?.trim() || 'Review the recovery details and choose how to continue.'));
  const failure = view.failure_recovery;
  const details = failure?.details || '';
  const failureResult: typeof result = (...args) => ({ ...result(...args), reason: failure?.reason, progress: failure?.progress });
  const cause = recordedCause(details, failure?.next_step?.trim() || 'Continue the saved workflow.');
  if (task.archived_at && (failure || view.workflow?.status === 'paused')) return failureResult(failure?.problem || 'Workflow paused', 'Next: restore this task to review recovery.', 'Restore task', 'task-status', { ...cause, fix: 'Restore this task before starting recovery.' }, 'restore');
  if (task.kind === 'workflow' && failure) {
    if (view.scope_split) {
      const r = recommendedScope(view);
      const next = r.created && r.item ? `Next: open the new ${workflowLabel(r.item.workflow)} task to follow its progress.`
        : r.startable && r.item ? `Next: start the full request as a new ${workflowLabel(r.item.workflow)} task.`
        : 'Next: review the scope options below.';
      return failureResult(failure.problem, next, 'Review scope options', 'continue-run', cause);
    }
    if (view.workflow && view.workflow.state?.phase !== 'waiting_for_plan_approval' && ['interrupted', 'failed', 'cancelled', 'paused'].includes(view.workflow.status)) return failureResult(failure.problem, 'Next: review how to continue the saved workflow.', 'Review continuation', 'continue-run', cause);
    return failureResult(failure.problem, 'Next: open Failure details for the recommended fix. No saved stopped workflow is available to continue.', undefined, undefined, cause);
  }
  if (view.workflow?.status === 'paused') return failureResult('Workflow paused.', `Next: continue the run from ${stage}.`, 'Review continuation', 'continue-run');
  if (task.kind === 'agent' && ['failed', 'interrupted'].includes(task.status)) return failureResult('No recovery action is available for a failed agent task. Archive it or start a new task from its workspace.', 'Next: archive this task or start a new task from its workspace.');
  if (task.status === 'completed') return result('Completed.', 'Nothing is needed from you.');
  if (task.status === 'cancelled') return result('Cancelled. Saved work is kept.', 'Nothing else will run.');
  if (task.kind === 'agent' && taskStatus(task) === 'Ready') return result('Ready for your next message.', 'Next: the agent continues after you reply.', 'Reply', 'task-reply');
  if (task.status === 'queued') return result('Queued.', `Next: ${progress?.steps[0]?.label || 'the workflow'} starts when execution begins.`);
  const steps = progress?.steps || [];
  const index = steps.findIndex(step => step.current);
  const routes = current?.routes;
  const success = routes && (Object.hasOwn(routes, 'done') ? routes.done : routes.approved);
  const target = routes ? success : index >= 0 ? steps[index + 1]?.label : undefined;
  const next = target ? `Next: ${target} starts when ${role} finishes.`
    : target === null || (!routes && index >= 0 && index === steps.length - 1) ? 'Next: the task completes when this stage finishes.'
    : 'Next: the workflow picks the next stage when this one finishes.';
  return result(`${role} is working on this stage.`, next);
}
/** The newest thing that happened, named the way the workflow names its steps. */
export function latestUpdate(view: TaskView): { summary: string; time: string } | undefined {
  const words: Record<string, string> = { completed: 'finished', failed: 'failed', interrupted: 'was interrupted', cancelled: 'was cancelled' };
  const label = (id: string) => view.workflow_progress?.steps.find(step => step.step_id === id)?.label || workflowLabel(id);
  const rows = view.steps.flatMap(step => [
    ...(step.created_at ? [{ summary: `${label(step.step_id)} started`, time: step.created_at }] : []),
    ...(step.updated_at && words[step.status] ? [{ summary: `${label(step.step_id)} ${words[step.status]}`, time: step.updated_at }] : []),
  ]).filter(row => Number.isFinite(Date.parse(row.time)));
  // A later row wins a tie, so a step's own outcome beats its start.
  return rows.reduce<typeof rows[number] | undefined>((best, row) => !best || Date.parse(row.time) >= Date.parse(best.time) ? row : best, undefined);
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
  for (const input of view.pending_input) add({ id: input.request_id, time: input.created_at, summary: `${capitalize(view.agents.find(agent => agent.agent_id === input.agent_id)?.role || 'Agent')} ${input.kind === 'review' ? 'requested your approval' : input.kind === 'approval' ? 'requested approval' : `asked ${questionCount(input)} ${questionCount(input) === 1 ? 'question' : 'questions'}`}`, agent_id: input.agent_id });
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
