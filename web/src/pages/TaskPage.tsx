import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { post } from '../api';
import { useNavigation } from '../navigation';
import type { InputRequest } from '../types';
import { ContinueRun, RestartRun, ValidationRecovery } from '../components/WorkflowRecovery';
import { WorkflowTimeline } from '../components/WorkflowTimeline';
import { WorkflowProgress } from '../components/WorkflowProgress';
import { AgentHistory } from '../components/AgentConversation';
import { TaskReply } from '../components/TaskReply';
import { AttachmentList } from '../components/AttachmentList';
import { PendingInput } from '../components/PendingInput';
import { ParticipantStrip, TaskContext } from '../components/TaskContext';
import { Button } from '../components/ui/Button';
import { ResourceState } from '../components/ui/ResourceState';
import { MessageContent } from '../components/MessageContent';
import { PlanApproval } from '../components/PlanApproval';
import { ScopeSuggestions } from '../components/ScopeSuggestions';
import { RecoveryHistory } from '../components/RecoveryHistory';
import { MergeAndArchive } from '../components/MergeAndArchive';
import { WorktreeInstance } from '../components/WorktreeInstance';
export function TaskPage() {
  const { taskId } = useParams();
  return <TaskContent key={taskId} taskId={taskId || ''} />;
}
function TaskContent({ taskId }: { taskId: string }) {
  const navigation = useNavigation();
  const { data, error, missing, refresh } = navigation.selected;
  const navigate = useNavigate();
  const [failure, setFailure] = useState('');
  const [pending, setPending] = useState('');
  const lock = useRef(false);
  const [selected, setSelected] = useState('');
  const envelopeKey = `task:${taskId}:questions`;
  const [envelopeDurable, setEnvelopeDurable] = useState(true);
  const [retained, setRetained] = useState<InputRequest[]>(() => {
    try { const saved = JSON.parse(sessionStorage.getItem(envelopeKey) || '[]'); return Array.isArray(saved) ? saved.filter(input => typeof input?.request_id === 'string') : []; } catch { return []; }
  });
  const [dismissed, setDismissed] = useState<string[]>([]);
  useEffect(() => {
    if (!data) return;
    // A live request supersedes expired ones; keep stale drafts only while nothing newer is asked.
    const active = data.pending_input;
    setRetained(previous => active.length
      ? active.map(input => previous.find(old => old.request_id === input.request_id) || input)
      : previous);
  }, [data]);
  useEffect(() => { try { sessionStorage.setItem(envelopeKey, JSON.stringify(retained)); } catch { setEnvelopeDurable(false); } }, [envelopeKey, retained]);

  if (!data) return <ResourceState error={!!error}>{missing ? 'Task not found.' : error || 'Loading task…'}</ResourceState>;
  const { task, agents, workflow, steps, pending_input } = data;
  const variables = workflow?.state?.final_variables ?? workflow?.state?.variables;
  const report = variables && typeof variables === 'object' && 'summary' in variables
    && typeof variables.summary === 'string' ? variables.summary : '';
  const closed = ['completed','cancelled','failed'].includes(task.status);
  const workspace = navigation.data?.workspaces.find(item => item.workspace_id === task.workspace_id);
  const busy = ['queued','waiting_input'].includes(task.status) || task.phase === 'Agent running' || task.phase === 'Starting agents';
  const progress = data.workflow_progress;
  const currentAgents = progress ? agents.filter(agent => progress.agent_ids.includes(agent.agent_id)) : agents;
  const currentAgentId = progress?.steps.find(step => step.current)?.agent_id;
  const participant = currentAgents.find(a => a.agent_id === selected)
    || currentAgents.find(a => a.agent_id === currentAgentId)
    || currentAgents.find(a => a.activity?.state === 'working') || currentAgents[0];
  async function action(name: string, body = {}) {
    if (lock.current || error) return;
    lock.current = true; setPending(name); setFailure('');
    try { await post(`/api/tasks/${encodeURIComponent(taskId)}/${name}`, body); refresh(); navigation.refresh(); }
    catch (reason) { setFailure(`${String(reason)}. Acceptance is unconfirmed. Refresh the task before deciding whether to try again.`); refresh(); navigation.refresh(); }
    finally { lock.current = false; setPending(''); }
  }
  return <section className="task-page"><TaskContext task={task} />
    {data.failure_recovery && <section className="execution-details" aria-label="Task recovery">
      <h2>{data.failure_recovery.problem}</h2>
      <p>{data.failure_recovery.progress}</p>
      <p><strong>Recommended next step:</strong> {data.failure_recovery.next_step}</p>
      {task.archived_at && <p>Restore this task before starting recovery.</p>}
    {data.scope_split && <ScopeSuggestions taskId={taskId} split={data.scope_split} disabled={!!error || !!pending}
      onStarted={() => { refresh(); navigation.refresh(); }} />}
    {!data.scope_split && workflow && workflow.state?.phase !== 'waiting_for_plan_approval' && ['interrupted', 'failed', 'cancelled', 'paused'].includes(workflow.status) && <section aria-label="Workflow recovery">
      <ValidationRecovery state={workflow.state} />
      <ContinueRun key={`continue:${workflow.run_id}`} run={workflow} disabled={!!error || !!pending || !!task.archived_at} />
      <RestartRun key={`restart:${workflow.run_id}`} run={workflow} disabled={!!error || !!pending || !!task.archived_at}
        select={(_runId, newTaskId) => navigate(newTaskId ? `/tasks/${encodeURIComponent(newTaskId)}` : '/monitor')} />
    </section>}
      <RecoveryHistory key={`${taskId}:current`} incidents={(data.recoveries || []).filter(item => ['working', 'needs_input', 'repair_applied', 'replanning', 'awaiting_approval'].includes(item.status)).slice(0, 1)}
        retryBase={!error && !task.archived_at ? `/api/tasks/${encodeURIComponent(taskId)}/recoveries` : undefined}
        refresh={() => { refresh(); navigation.refresh(); }} />
      <details><summary>Failure details and recovery history</summary>
        <MessageContent text={data.failure_recovery.details} />
    <RecoveryHistory key={taskId} incidents={data.recoveries}
      historyUrl={`/api/tasks/${encodeURIComponent(taskId)}/recoveries`}
      retryBase={!error && !task.archived_at && ['failed', 'interrupted', 'waiting_input'].includes(task.status) ? `/api/tasks/${encodeURIComponent(taskId)}/recoveries` : undefined}
      refresh={() => { refresh(); navigation.refresh(); }} />
      </details>
    </section>}
    {!data.failure_recovery && workflow && workflow.status === 'paused' && workflow.state?.phase !== 'waiting_for_plan_approval' && <section aria-label="Workflow recovery">
      <ContinueRun run={workflow} disabled={!!error || !!pending || !!task.archived_at} />
      <RestartRun run={workflow} disabled={!!error || !!pending || !!task.archived_at} select={(_id, id) => navigate(id ? `/tasks/${encodeURIComponent(id)}` : '/monitor')} />
    </section>}
    {!data.failure_recovery && <>
    <RecoveryHistory key={taskId} incidents={data.recoveries}
      historyUrl={`/api/tasks/${encodeURIComponent(taskId)}/recoveries`}
      retryBase={!error && !task.archived_at && ['failed', 'interrupted', 'waiting_input'].includes(task.status) ? `/api/tasks/${encodeURIComponent(taskId)}/recoveries` : undefined}
      refresh={() => { refresh(); navigation.refresh(); }} />
    </>}

    {closed && workspace?.kind === 'worktree' && workspace.status !== 'archived' && <WorktreeInstance
      key={`instance:${workspace.workspace_id}`} workspaceId={workspace.workspace_id}
      disabled={!!error || !!navigation.error || workspace.status !== 'active'} />}
    {closed && workspace?.kind === 'worktree' && <MergeAndArchive key={`merge:${workspace.workspace_id}`} workspaceId={workspace.workspace_id}
      disabled={!!error || !!navigation.error || !!pending} />}
    {!envelopeDurable && <p role="alert">Question recovery is held only in memory. Keep this page open.</p>}
    {[...retained, ...pending_input.filter(input => !retained.some(old => old.request_id === input.request_id))].filter(input => !dismissed.includes(input.request_id)).map(input => <PendingInput key={input.request_id} input={input} messages={data.messages} attachmentContext={{ workspaceId: task.workspace_id, taskId }} disabled={!!error} inactive={!pending_input.some(active => active.request_id === input.request_id)} onDismiss={() => { setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); }} onResolved={() => { setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); refresh(); }} />)}
    {error && <p className="error" role="alert">{error} · Showing saved task state. <Button onClick={refresh}>Retry task</Button></p>}
    {data.plan_approval?.status !== 'approved' && data.plan_approval && <details className="execution-details"><summary>Original request for this plan</summary><MessageContent text={task.prompt} /></details>}
    {data.plan_approval && <PlanApproval key={`${taskId}:${data.plan_approval.id}`} taskId={taskId} plan={data.plan_approval} disabled={!!error || closed} refresh={() => { refresh(); navigation.refresh(); }} />}
    {progress && <WorkflowProgress progress={progress} agents={agents} taskId={task.task_id} selected={participant?.agent_id} onSelect={setSelected} />}
    {!progress && <ParticipantStrip agents={agents} taskId={task.task_id} selected={participant?.agent_id} onSelect={setSelected} />}
    <section className="conversation-panel" aria-label="Task conversation">{participant ? <AgentHistory key={`${task.task_id}:${participant.agent_id}`} agentId={participant.agent_id} taskId={task.task_id} attachments={data.attachments} label={participant.role} /> : <ResourceState>{closed ? 'No recorded agent conversation.' : 'Waiting for an agent to join…'}</ResourceState>}
      {task.kind === 'agent' && <TaskReply taskId={taskId} workspaceId={task.workspace_id} messages={data.messages} disabled={!!error} unavailable={closed || busy || !!pending} refresh={refresh} />}
    </section>
    {report && <details className="execution-details"><summary>Implementation report and follow-up work</summary><MessageContent text={report} /></details>}
    {!!data.attachments?.length && <section aria-label="Task attachments"><h2>Task files</h2><p>Available to every task role. Removing this worktree permanently deletes these files.</p><AttachmentList taskId={taskId} attachments={data.attachments} />
      <details><summary>Files by message</summary>{data.messages?.filter(message => message.attachment_ids.length).map(message => <article key={message.message_id}><strong>{message.origin === 'initial' ? 'Original request' : message.origin === 'input_response' ? 'Question response' : 'Follow-up'}</strong><MessageContent text={message.text} /><AttachmentList taskId={taskId} attachments={data.attachments.filter(file => message.attachment_ids.includes(file.attachment_id))} /></article>)}</details></section>}
    <div className="task-controls">
      {task.kind === 'agent' && (!closed || task.status === 'cancelled') && <Button disabled={!!error || busy || !!pending} onClick={() => void action('complete')}>{pending === 'complete' ? 'Completing…' : 'Mark complete'}</Button>}
      {!closed && <Button variant="danger" disabled={!!error || !!pending} onClick={() => void action('cancel')}>{pending === 'cancel' ? 'Cancelling…' : 'Cancel execution'}</Button>}
      <Button disabled={!!error || !closed || !!pending} onClick={() => void action('archive', { archived: !task.archived_at })}>{pending === 'archive' ? 'Saving…' : task.archived_at ? 'Restore task' : 'Archive task'}</Button>
      {!closed && <small>Complete or cancel this task before archiving.</small>}
    </div>
    {failure && <p role="alert" className="error">{failure}</p>}
    <details className="execution-details"><summary>Execution details and original request</summary><h2>Original request</h2><MessageContent text={task.prompt} /><p className="muted">Task ID: <code>{task.task_id}</code> · {task.kind}</p>{workflow && <><h2>{workflow.workflow_name}</h2>{!steps.length && <ResourceState>Waiting for workflow steps…</ResourceState>}<WorkflowTimeline steps={steps} taskId={task.task_id} /></>}</details>
  </section>;
}
