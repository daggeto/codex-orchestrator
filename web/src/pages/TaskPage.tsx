import { useInvestigateMode } from '../assistant/useInvestigateMode';
import { useGeneralChat, useTaskChat } from '../assistant/useWorkspaceChat';
import { ClaudeDesignStatus, designReviewOption } from '../components/ClaudeDesign';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { post } from '../api';
import { useNavigation } from '../navigation';
import type { InputRequest } from '../types';
import { ContinueRun, RestartRun, ValidationRecovery, ValidationResult } from '../components/WorkflowRecovery';
import { WorkflowTimeline } from '../components/WorkflowTimeline';
import { WorkflowProgress, PreviousAttempts } from '../components/WorkflowProgress';
import { AgentHistory } from '../components/AgentConversation';
import { TaskReply } from '../components/TaskReply';
import { AttachmentList } from '../components/AttachmentList';
import { PendingInput } from '../components/PendingInput';
import { missionOf, viewStatus } from '../components/TaskRow';
import { ParticipantStrip, TaskContext } from '../components/TaskContext';
import { Button } from '../components/ui/Button';
import { Notice } from '../components/ui/Notice';
import { ResourceState } from '../components/ui/ResourceState';
import { MessageContent } from '../components/MessageContent';
import { PlanApproval } from '../components/PlanApproval';
import { SaveTempWorkflow } from '../components/SaveTempWorkflow';
import { ScopeSuggestions } from '../components/ScopeSuggestions';
import { RecoveryHistory } from '../components/RecoveryHistory';
import { MergeAndArchive } from '../components/MergeAndArchive';
import { WorktreeInstance } from '../components/WorktreeInstance';
import { OpenTerminalButton } from '../terminal/TerminalPanel';
import { requiredAction, reviewHint, stagePhrase, taskActivity } from '../taskSummary';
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
  const [earlierActivity, setEarlierActivity] = useState(false);
  const [continueSlot, setContinueSlot] = useState<HTMLSpanElement | null>(null);
  function focusSummary() { document.getElementById('task-status')?.focus(); }
  function focusTarget(id: string) { document.getElementById(id)?.focus(); }
  function selectAgent(id: string) {
    setSelected(id);
    requestAnimationFrame(() => focusTarget('agent-history'));
  }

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
      ? active
      : previous);
  }, [data]);
  useEffect(() => { try { sessionStorage.setItem(envelopeKey, JSON.stringify(retained)); } catch { setEnvelopeDurable(false); } }, [envelopeKey, retained]);

  const workspace = navigation.data?.workspaces.find(item => item.workspace_id === data?.task.workspace_id);
  useTaskChat(workspace, data?.task, navigation.loading);
  useInvestigateMode(data, workspace, navigation.loading);
  useGeneralChat(workspace);
  if (!data) return <ResourceState error={!!error}>{missing ? 'Task not found.' : error || 'Loading task…'}{error && <Button onClick={refresh}>Retry task</Button>}</ResourceState>;
  const { task, agents, workflow, steps, pending_input } = data;
  const variables = workflow?.state?.final_variables ?? workflow?.state?.variables;
  const report = variables && typeof variables === 'object' && 'summary' in variables
    && typeof variables.summary === 'string' ? variables.summary : '';
  const closed = ['completed','cancelled','failed'].includes(task.status);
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
  const obligation = requiredAction(data, { stale: !!error });
  const currentIncident = data.recoveries?.find(item => item.current);
  const earlierIncidents = (data.recoveries || []).filter(item => !item.current);
  const activity = taskActivity(data);
  const inputs = [...retained, ...pending_input.filter(input => !retained.some(old => old.request_id === input.request_id))].filter(input => !dismissed.includes(input.request_id));
  const planWaiting = data.plan_approval?.status === 'waiting';
  const awaitingAnswer = inputs.length > 0 || planWaiting;
  const canContinue = workflow && workflow.state?.phase !== 'waiting_for_plan_approval' &&
    (data.failure_recovery ? ['interrupted', 'failed', 'cancelled', 'paused'].includes(workflow.status) : workflow.status === 'paused');
  const showScope = !!data.failure_recovery && !!data.scope_split;
  const recoveryBase = `/api/tasks/${encodeURIComponent(taskId)}/recoveries`;
  return <section className="task-page">
    <TaskContext task={task} status={viewStatus(data)} stage={stagePhrase(progress, task)} obligation={obligation.line}
      next={obligation.next + (closed && workspace?.kind === 'worktree' ? ' Test or merge the worktree below.' : '')} cause={obligation.cause} />
    <div className="task-actions" role="toolbar" aria-label="Task actions">
      {!showScope && canContinue && workflow && <span ref={setContinueSlot} className="task-actions-slot" />}
      {obligation.primary && !(obligation.primary.targetId === 'continue-run' && !showScope && canContinue) && <Button variant="primary" disabled={!!error || !!pending} onClick={() => obligation.primary!.action === 'restore' ? void action('archive', { archived: false }) : focusTarget(obligation.primary!.targetId)}>{obligation.primary.label}</Button>}
      {task.kind === 'agent' && (!closed || task.status === 'cancelled') && <Button disabled={!!error || busy || !!pending} onClick={() => void action('complete')}>{pending === 'complete' ? 'Completing…' : 'Mark complete'}</Button>}
      {closed && obligation.primary?.action !== 'restore' && <Button disabled={!!error || !!pending} onClick={() => void action('archive', { archived: !task.archived_at })}>{pending === 'archive' ? 'Saving…' : task.archived_at ? 'Restore task' : 'Archive task'}</Button>}
      <OpenTerminalButton workspaceId={task.workspace_id} title={task.title.length > 40 ? `${task.title.slice(0, 39)}…` : task.title}
        disabled={workspace?.available === false || ['archiving', 'archived'].includes(workspace?.status || '')} />
      {!closed && <Button className="task-cancel" variant="danger" disabled={!!error || !!pending} title="Stops execution. You can archive the task afterwards." onClick={() => void action('cancel')}>{pending === 'cancel' ? 'Cancelling…' : 'Cancel execution'}</Button>}
    </div>
    {failure && <Notice tone="danger">{failure}</Notice>}
    {error && <Notice tone="danger" title={error} action={<Button onClick={refresh}>Retry task</Button>}>Showing saved task state.</Notice>}
    {!showScope && canContinue && workflow && <div id="continue-run" tabIndex={-1} className="task-continue">
      <ContinueRun key={`continue:${workflow.run_id}`} run={workflow} defaultOpen actionSlot={continueSlot} disabled={!!error || !!pending || !!task.archived_at} />
    </div>}
    {!!earlierIncidents.length && <p><a href="#earlier-incidents" onClick={event => { event.preventDefault(); const history = document.getElementById('earlier-incidents') as HTMLDetailsElement | null; if (history) { history.open = true; history.querySelector('summary')?.focus(); } }}>{earlierIncidents.length} earlier {earlierIncidents.length === 1 ? 'incident is' : 'incidents are'} kept in history.</a></p>}
    {progress ? <WorkflowProgress progress={progress} statusLabel={viewStatus(data)} agents={agents} taskId={taskId} selected={participant?.agent_id} onSelect={selectAgent} />
      : agents.length > 1 && <ParticipantStrip agents={agents} taskId={taskId} selected={participant?.agent_id} onSelect={selectAgent} />}
    {data.claude_design && !closed && !inputs.some(input => designReviewOption(input.options)) && <ClaudeDesignStatus state={data.claude_design} />}
    <div className="task-layout"><div className="task-main">
    {(inputs.length > 0 || !envelopeDurable || planWaiting || data.failure_recovery || canContinue || currentIncident) && <section className="task-attention">
      <h2 className="visually-hidden">Needs your attention</h2>
    {!envelopeDurable && <Notice tone="waiting" title="Question recovery is held only in memory.">Keep this page open.</Notice>}
    {inputs.slice(0, 1).map(input => <PendingInput position={{ index: 0, total: inputs.length + (planWaiting ? 1 : 0) }} headingId="task-input" approvalHint={reviewHint(data)} key={input.request_id} input={input} onRefresh={refresh} messages={data.messages} attachmentContext={{ workspaceId: task.workspace_id, taskId }} disabled={!!error || !!pending} inactive={!pending_input.some(active => active.request_id === input.request_id)} onDismiss={() => { focusSummary(); setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); }} onResolved={() => { setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); focusSummary(); refresh(); }} />)}

      {planWaiting && !inputs.length && <>
        <PlanApproval headingId="plan-approval" key={`${taskId}:${data.plan_approval!.id}`} taskId={taskId} plan={data.plan_approval!} disabled={!!error || closed || !!pending} refresh={() => { refresh(); navigation.refresh(); }} /></>}
      {data.failure_recovery && <section aria-label="Task recovery">
        <h3>{data.failure_recovery.problem}</h3>
        <p><strong>Recorded cause:</strong> {data.failure_recovery.details?.split('\n')[0].slice(0, 240) || 'No cause was recorded.'}</p>
        {(data.failure_recovery.details.includes('\n') || data.failure_recovery.details.length > 240) && <details><summary>Full recorded cause</summary><MessageContent text={data.failure_recovery.details} /></details>}
        <p><strong>Progress kept:</strong> {data.failure_recovery.progress}</p>
        <p><strong>Recommended next step:</strong> {data.failure_recovery.next_step}</p>
        {task.archived_at && <p>Restore this task before starting recovery.</p>}
      </section>}
      {(canContinue || showScope) && <section>
        <h3 id={showScope ? 'continue-run' : undefined} tabIndex={-1}>{showScope ? 'Scope options' : 'Other recovery options'}</h3>
        {data.failure_recovery && data.scope_split && <ScopeSuggestions taskId={taskId} split={data.scope_split} disabled={!!error || !!pending} onStarted={() => { refresh(); navigation.refresh(); }} />}
        {!showScope && canContinue && workflow && <>
          <ValidationRecovery state={workflow.state} />
          <RestartRun key={`restart:${workflow.run_id}`} run={workflow} disabled={!!error || !!pending || !!task.archived_at} select={(_runId, newTaskId) => navigate(newTaskId ? `/tasks/${encodeURIComponent(newTaskId)}` : '/monitor')} />
        </>}
      </section>}
      {workflow && !data.failure_recovery && <ValidationResult state={workflow.state} />}
      {currentIncident && <section><h3 id="task-recovery" tabIndex={-1}>Current recovery</h3><RecoveryHistory incidents={[currentIncident]} retryBase={recoveryBase} stale={!!error} actionPending={!!pending} taskStatus={task.status} refresh={() => { focusSummary(); refresh(); navigation.refresh(); }} /></section>}
    </section>}
    <section className="task-conversation" aria-labelledby="agent-history">
      <div className="section-head"><h2 id="agent-history" tabIndex={-1}>Conversation{participant && agents.length > 1 ? ` · ${participant.role}` : ''}</h2>{participant && <Link to={`/agents/${encodeURIComponent(participant.agent_id)}?task_id=${encodeURIComponent(taskId)}`}>Agent details</Link>}</div>
      {participant ? <AgentHistory key={`${taskId}:${participant.agent_id}`} agentId={participant.agent_id} taskId={taskId} attachments={data.attachments} label={participant.role} /> : <ResourceState>{closed ? 'No recorded agent conversation.' : 'Waiting for an agent to join…'}</ResourceState>}
      {task.kind === 'agent' && !closed && <div className="task-reply"><h3 id="task-reply" tabIndex={-1} className="visually-hidden">Reply to the task</h3><TaskReply taskId={taskId} workspaceId={task.workspace_id} messages={data.messages} disabled={!!error} unavailable={closed || busy || !!pending || awaitingAnswer} reason={awaitingAnswer ? 'Answer the question above to reply here.' : undefined} refresh={refresh} /></div>}
    </section>
    {closed && workspace?.kind === 'worktree' && <section className="task-worktree"><h2>Test or merge worktree</h2>
    {closed && workspace?.kind === 'worktree' && workspace.status !== 'archived' && <WorktreeInstance
      key={`instance:${workspace.workspace_id}`} workspace={workspace}
      disabled={!!error || !!navigation.error || workspace.status !== 'active'} />}
    {closed && workspace?.kind === 'worktree' && <MergeAndArchive key={`merge:${workspace.workspace_id}`} workspaceId={workspace.workspace_id}
      disabled={!!error || !!navigation.error || !!pending} />}

    </section>}
    </div><aside className="task-side">
    <section className="card task-details" aria-labelledby="task-details-title"><h2 id="task-details-title">Details</h2>
      <dl>
        <dt>Workspace</dt><dd>{workspace ? (workspace.kind === 'main' ? 'Main' : workspace.branch || workspace.path.split('/').pop()) : task.workspace_id}</dd>
        {workspace?.branch && <><dt>Branch</dt><dd><code>{workspace.branch}</code></dd></>}
        {missionOf(task) && <><dt>Mission</dt><dd><Link to={`/missions/${encodeURIComponent(missionOf(task)!.id)}`}>{missionOf(task)!.title}</Link></dd></>}
        <dt>Type</dt><dd>{task.settings.graph ? <>Temporary workflow <SaveTempWorkflow taskId={taskId} disabled={!!error} /></> : workflow ? workflow.workflow_name : 'Single agent'}</dd>
        {!!agents.length && <><dt>Agents</dt><dd>{agents.map(agent => agent.role).join(', ')}</dd></>}
        <dt>Started</dt><dd><time dateTime={task.created_at}>{new Date(task.created_at).toLocaleString()}</time></dd>
        <dt>Task ID</dt><dd><code>{taskId}</code></dd>
      </dl>
    </section>
    <section className="card task-activity"><h2>Activity</h2>
      {error && <p>Couldn't refresh activity. Showing saved activity.</p>}
      {!activity.length && <p>No significant activity recorded yet.</p>}
      <ol>{(earlierActivity ? activity : activity.slice(0, 10)).map(row => <li key={row.id}><p>{row.summary}</p><time dateTime={row.time}>{new Date(row.time).toLocaleString()}</time>{row.agent_id && <Link to={`/agents/${encodeURIComponent(row.agent_id)}?task_id=${encodeURIComponent(taskId)}`}>View conversation</Link>}</li>)}</ol>
      {activity.length > 10 && <Button onClick={() => setEarlierActivity(value => !value)}>{earlierActivity ? 'Show recent activity' : `Show earlier activity (${activity.length - 10})`}</Button>}
    </section>
    <section className="card task-history"><h2>History</h2>
      {!!earlierIncidents.length && <details id="earlier-incidents"><summary>Earlier incidents ({earlierIncidents.length})</summary><RecoveryHistory incidents={earlierIncidents} historyUrl={recoveryBase} stale={!!error} actionPending={!!pending} taskStatus={task.status} refresh={() => { refresh(); navigation.refresh(); }} /></details>}
      {progress && <PreviousAttempts progress={progress} agents={agents} taskId={taskId} />}
      {data.plan_approval && !planWaiting && <details><summary>Saved plan</summary><PlanApproval key={`${taskId}:${data.plan_approval.id}`} taskId={taskId} plan={data.plan_approval} disabled={!!error || closed} refresh={() => { refresh(); navigation.refresh(); }} /></details>}
      {report && <details><summary>Implementation report and follow-up work</summary><MessageContent text={report} /></details>}
    {!!data.attachments?.length && <details><summary>Task files ({data.attachments.length})</summary><p>Available to every task role. Removing this worktree permanently deletes these files.</p><AttachmentList taskId={taskId} attachments={data.attachments} />
      <details><summary>Files by message</summary>{data.messages?.filter(message => message.attachment_ids.length).map(message => <article key={message.message_id}><strong>{message.origin === 'initial' ? 'Original request' : message.origin === 'input_response' ? 'Question response' : 'Follow-up'}</strong><MessageContent text={message.text} /><AttachmentList taskId={taskId} attachments={data.attachments.filter(file => message.attachment_ids.includes(file.attachment_id))} /></article>)}</details></details>}

      <details><summary>Execution details</summary>{workflow && <><h3>{workflow.workflow_name}</h3>{!steps.length && <ResourceState>Waiting for workflow steps…</ResourceState>}<WorkflowTimeline steps={steps} taskId={taskId} /></>}</details>
      <details><summary>Original request</summary><MessageContent text={task.prompt} /></details>
      <a href="#task-status" onClick={event => { event.preventDefault(); focusSummary(); }}>Return to task summary</a>
    </section>
  </aside></div>
  </section>;
}
