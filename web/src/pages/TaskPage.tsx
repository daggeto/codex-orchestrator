import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { post } from '../api';
import { useNavigation } from '../navigation';
import { useAssistant } from '../assistant/AssistantProvider';
import { useInvestigateMode } from '../assistant/useInvestigateMode';
import { useGeneralChat, useTaskChat } from '../assistant/useWorkspaceChat';
import type { InputRequest } from '../types';
import { failureBrief } from '../failureBrief';
import { latestUpdate, recommendedScope, requiredAction, reviewHint, stagePhrase, taskActivity, workflowLabel } from '../taskSummary';
import { relativeTime } from '../relativeTime';
import { useMedia } from '../useMedia';
import { AgentHistory } from '../components/AgentConversation';
import { AttachmentList } from '../components/AttachmentList';
import { ClaudeDesignStatus, designReviewOption } from '../components/ClaudeDesign';
import { MergeAndArchive } from '../components/MergeAndArchive';
import { MessageContent } from '../components/MessageContent';
import { PendingInput } from '../components/PendingInput';
import { PlanApproval } from '../components/PlanApproval';
import { RecoveryHistory, RetryRecovery } from '../components/RecoveryHistory';
import { SaveTempWorkflow } from '../components/SaveTempWorkflow';
import { ScopeSuggestions } from '../components/ScopeSuggestions';
import { DetailsBar, DetailsPanel } from '../components/TaskDetails';
import type { DetailTab } from '../components/TaskDetails';
import { TaskHeader } from '../components/TaskHeader';
import type { TaskMenuItem } from '../components/TaskHeader';
import { TaskRail } from '../components/TaskRail';
import { TaskReply } from '../components/TaskReply';
import { missionOf, viewStatus } from '../components/TaskRow';
import { ContinueStep, NextSteps, StatePanel, StopReasons } from '../components/TaskState';
import { PreviousAttempts } from '../components/WorkflowProgress';
import { ContinueRun, RestartRun, ValidationRecovery, ValidationResult } from '../components/WorkflowRecovery';
import { WorkflowTimeline } from '../components/WorkflowTimeline';
import { WorktreeInstance } from '../components/WorktreeInstance';
import { Button } from '../components/ui/Button';
import { NativeSelect } from '../components/ui/primitives/native-select';
import { Notice } from '../components/ui/Notice';
import { ResourceState } from '../components/ui/ResourceState';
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
  const [detail, setDetail] = useState('');
  const [factsSlot, setFactsSlot] = useState<HTMLElement | null>(null);
  const [scopeSlot, setScopeSlot] = useState<HTMLSpanElement | null>(null);
  const [barSlot, setBarSlot] = useState<HTMLElement | null>(null);
  const phone = useMedia('(max-width: 640px)');
  const wide = useMedia('(min-width: 1200px)');
  const assistant = useAssistant();
  // Task chat and details share the space beside the page, so only one of them is open.
  useEffect(() => { if (assistant.state.open) setDetail(''); }, [assistant.state.open]);
  function openDetail(id: string) { if (assistant.state.open) assistant.close(); setDetail(id); }
  // The bar with the opening buttons is back only after the panel is gone.
  function closeDetail() { const id = detail; setDetail(''); requestAnimationFrame(() => document.getElementById(`open-${id}`)?.focus({ preventScroll: true })); }
  function focusSummary() { document.getElementById('task-status')?.focus(); }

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
  const refreshAll = () => { refresh(); navigation.refresh(); };
  const status = viewStatus(data);
  const obligation = requiredAction(data, { stale: !!error });
  const incidents = data.recoveries || [];
  const currentIncident = incidents.find(item => item.current);
  const earlierIncidents = incidents.filter(item => !item.current);
  const activity = taskActivity(data);
  const inputs = [...retained, ...pending_input.filter(input => !retained.some(old => old.request_id === input.request_id))].filter(input => !dismissed.includes(input.request_id));
  const planWaiting = data.plan_approval?.status === 'waiting';
  const waiting = inputs.length > 0 || planWaiting;
  const canContinue = workflow && workflow.state?.phase !== 'waiting_for_plan_approval' &&
    (data.failure_recovery ? ['interrupted', 'failed', 'cancelled', 'paused'].includes(workflow.status) : workflow.status === 'paused');
  const showScope = !!data.failure_recovery && !!data.scope_split;
  const scopeAction = recommendedScope(data);
  const portalScope = showScope && !task.archived_at && (scopeAction.startable || scopeAction.created);
  const stopped = !waiting && !!(data.failure_recovery || canContinue || currentIncident || task.status === 'failed' || status === 'Needs attention');
  const recoveryBase = `/api/tasks/${encodeURIComponent(taskId)}/recoveries`;
  const locked = !!error || !!pending;
  const worktree = workspace?.kind === 'worktree' ? workspace : undefined;
  const agentTask = task.kind === 'agent';
  const investigate = `investigate:${taskId}`;
  const terminalTitle = task.title.length > 40 ? `${task.title.slice(0, 39)}…` : task.title;
  const showConversation = (agentId?: string) => { if (agentId) setSelected(agentId); if (!agentTask) openDetail('conversation'); };
  const menu: TaskMenuItem[] = [
    ...(agentTask && (!closed || task.status === 'cancelled') ? [{ label: 'Mark complete', disabled: locked || busy, onClick: () => void action('complete') }] : []),
    ...(closed ? [{ label: task.archived_at ? 'Restore task' : 'Archive task', disabled: locked, onClick: () => void action('archive', { archived: !task.archived_at }) }] : []),
    ...(!closed ? [{ label: 'Cancel execution', danger: true, disabled: locked, onClick: () => void action('cancel') }] : []),
  ];

  const conversation = <section className="task-conversation" aria-labelledby="agent-history">
    <div className="section-head"><h2 id="agent-history" tabIndex={-1}>{participant ? workflowLabel(participant.role) : 'Conversation'}</h2>{participant && <Link to={`/agents/${encodeURIComponent(participant.agent_id)}?task_id=${encodeURIComponent(taskId)}`}>Agent details</Link>}</div>
    {currentAgents.length > 1 && <label className="conversation-agent">Agent <NativeSelect value={participant?.agent_id} onChange={event => setSelected(event.target.value)}>{currentAgents.map(agent => <option key={agent.agent_id} value={agent.agent_id}>{workflowLabel(agent.role)}{agent.activity?.state === 'working' ? ' (working)' : ''}</option>)}</NativeSelect></label>}
    {participant ? <AgentHistory key={`${taskId}:${participant.agent_id}`} agentId={participant.agent_id} taskId={taskId} attachments={data.attachments} label={participant.role} /> : <ResourceState>{closed ? 'No recorded agent conversation.' : 'Waiting for an agent to join…'}</ResourceState>}
  </section>;
  const hasRounds = incidents.length > 0 || !!progress?.history.length || stopped;
  const tabs: DetailTab[] = [
    ...(agentTask ? [] : [{ id: 'conversation', label: 'Conversation', render: () => conversation }]),
    ...(hasRounds ? [{ id: 'rounds', label: 'Rounds', count: incidents.length, render: () => <>
      {currentIncident && <RecoveryHistory incidents={[currentIncident]} stale={!!error} actionPending={!!pending} taskStatus={task.status} />}
      {data.failure_recovery && <section className="execution-details"><h2>Recorded error</h2><MessageContent text={data.failure_recovery.details} /><p className="muted">{data.failure_recovery.progress}</p></section>}
      {stopped && workflow && <ValidationRecovery state={workflow.state} />}
      {!!earlierIncidents.length && <><h2>Earlier rounds</h2><RecoveryHistory incidents={earlierIncidents} historyUrl={recoveryBase} stale={!!error} actionPending={!!pending} taskStatus={task.status} refresh={refreshAll} /></>}
      {progress && <PreviousAttempts progress={progress} agents={agents} taskId={taskId} />}
    </> }] : []),
    { id: 'activity', label: 'Activity', render: () => <section className="task-activity"><h2>Activity</h2>
      {error && <p>Couldn't refresh activity. Showing saved activity.</p>}
      {!activity.length && <p>No significant activity recorded yet.</p>}
      <ol>{(earlierActivity ? activity : activity.slice(0, 10)).map(row => <li key={row.id}><p>{row.summary}</p><time dateTime={row.time}>{new Date(row.time).toLocaleString()}</time>{row.agent_id && <Link to={`/agents/${encodeURIComponent(row.agent_id)}?task_id=${encodeURIComponent(taskId)}`}>View conversation</Link>}</li>)}</ol>
      {activity.length > 10 && <Button onClick={() => setEarlierActivity(value => !value)}>{earlierActivity ? 'Show recent activity' : `Show earlier activity (${activity.length - 10})`}</Button>}
      {workflow && steps.length > 0 && <details><summary>Every step run</summary><WorkflowTimeline steps={steps} taskId={taskId} /></details>}
    </section> },
    ...(data.plan_approval && !planWaiting || report ? [{ id: 'plan', label: data.plan_approval && !planWaiting ? 'Plan' : 'Report', render: () => <>
      {report && <section><h2>Implementation report</h2><MessageContent text={report} /></section>}
      {data.plan_approval && !planWaiting && <PlanApproval key={`${taskId}:${data.plan_approval.id}`} taskId={taskId} plan={data.plan_approval} disabled={!!error || closed} refresh={refreshAll} />}
    </> }] : []),
    { id: 'request', label: 'Request and files', count: data.attachments?.length, render: () => <>
      <section className="task-details"><h2>About this task</h2><dl>
        <dt>Workspace</dt><dd>{workspace ? (workspace.kind === 'main' ? 'Main' : workspace.branch || workspace.path.split('/').pop()) : task.workspace_id}</dd>
        {missionOf(task) && <><dt>Mission</dt><dd><Link to={`/missions/${encodeURIComponent(missionOf(task)!.id)}`}>{missionOf(task)!.title}</Link></dd></>}
        <dt>Type</dt><dd>{task.settings.graph ? <>Temporary workflow <SaveTempWorkflow taskId={taskId} disabled={!!error} /></> : workflow ? workflow.workflow_name : 'Single agent'}</dd>
        {!!agents.length && <><dt>Agents</dt><dd>{[...new Set(agents.map(agent => agent.role))].join(', ')}</dd></>}
        <dt>Started</dt><dd><time dateTime={task.created_at}>{new Date(task.created_at).toLocaleString()}</time></dd>
        <dt>Task ID</dt><dd><code>{taskId}</code></dd>
      </dl></section>
      <section><h2>Original request</h2><MessageContent text={task.prompt} /></section>
      {!!data.attachments?.length && <section><h2>Task files</h2><p>Available to every task role. Removing this worktree permanently deletes these files.</p><AttachmentList taskId={taskId} attachments={data.attachments} />
        <details><summary>Files by message</summary>{data.messages?.filter(message => message.attachment_ids.length).map(message => <article key={message.message_id}><strong>{message.origin === 'initial' ? 'Original request' : message.origin === 'input_response' ? 'Question response' : 'Follow-up'}</strong><MessageContent text={message.text} /><AttachmentList taskId={taskId} attachments={data.attachments.filter(file => message.attachment_ids.includes(file.attachment_id))} /></article>)}</details></section>}
    </> },
  ];
  const activeTab = tabs.some(tab => tab.id === detail) ? detail : '';
  const detailsPanel = activeTab && <DetailsPanel tabs={tabs} active={activeTab} onChange={setDetail} onClose={closeDetail} sheet={!wide} />;

  const restore = task.archived_at && <Button variant="primary" disabled={locked} onClick={() => void action('archive', { archived: false })}>Restore task</Button>;
  function stoppedPanel() {
    if (!data) return null;
    const brief = failureBrief(data);
    const cancelled = task.status === 'cancelled';
    const paused = !data.failure_recovery && !currentIncident && workflow?.status === 'paused';
    const startOver = !showScope && canContinue && workflow && !task.archived_at;
    const footer = !task.archived_at && (currentIncident || startOver || data.failure_recovery) && <><span>Other ways forward</span>
      {currentIncident && <RetryRecovery key={currentIncident.incident_id} blocked={locked} eligible={!!currentIncident.retry_eligible && !locked} endpoint={`${recoveryBase}/${encodeURIComponent(currentIncident.incident_id)}/retry`} refresh={() => { focusSummary(); refreshAll(); }} />}
      {!cancelled && <Button disabled={!workspace} onClick={() => assistant.open(investigate)}>Investigate</Button>}
      {startOver && <RestartRun key={`restart:${workflow.run_id}`} run={workflow} disabled={locked} select={(_runId, newTaskId) => navigate(newTaskId ? `/tasks/${encodeURIComponent(newTaskId)}` : '/monitor')} />}
    </>;
    return <StatePanel tone={cancelled ? 'idle' : paused ? 'waiting' : 'danger'} id="task-recovery" title={brief.headline} note={brief.note} footer={footer}>
      {!paused && !cancelled && <StopReasons brief={brief} onReport={() => openDetail('rounds')} />}
      {task.archived_at ? <p>Restore this task before you continue it. {restore}</p>
        : showScope ? <div className="state-block" id="continue-run" tabIndex={-1}><h3>How to continue</h3>
          {portalScope && !phone && <span ref={setScopeSlot} className="state-scope-action" />}
          <ScopeSuggestions actionSlot={portalScope ? phone ? barSlot : scopeSlot : null} taskId={taskId} split={data.scope_split!} disabled={locked} onStarted={refreshAll} />
          {canContinue && workflow && <ContinueRun key={`rerun:${workflow.run_id}`} run={workflow} rerunScope disabled={locked} />}
        </div>
        : canContinue && workflow ? <NextSteps steps={paused || cancelled ? [] : brief.steps} taskId={taskId} workspaceId={task.workspace_id} title={terminalTitle} unavailable={!workspace || workspace.available === false}>
          <ContinueStep key={`continue:${workflow.run_id}`} run={workflow} disabled={locked} suggestedStep={brief.restartFrom} actionSlot={phone ? barSlot : null} />
        </NextSteps>
        : agentTask && !closed ? <p>Reply below to try again, or cancel the task from the menu.</p>
        : <p>{agentTask ? 'A failed single-agent task cannot be continued. Archive it, or start a new task from its workspace.' : 'No saved run is available to continue. Start a new task from its workspace.'}</p>}
    </StatePanel>;
  }
  function calmPanel() {
    if (!data) return null;
    if (task.status === 'completed') {
      const mergeable = worktree && !task.archived_at;
      return <StatePanel tone="done" title={mergeable && worktree.status !== 'archived' ? 'Finished and ready to merge' : 'Finished'} note={progress?.steps.length ? `All ${progress.steps.length} steps are done.` : 'Nothing else will run.'}>
        {workflow && <ValidationResult state={workflow.state} />}
        {report && <button type="button" className="link-button" onClick={() => openDetail('plan')}>Read the implementation report</button>}
        {worktree && <MergeAndArchive key={`merge:${worktree.workspace_id}`} workspace={worktree} primary factsSlot={factsSlot} actionSlot={phone ? barSlot : null} disabled={locked || !!navigation.error} />}
        {restore}
      </StatePanel>;
    }
    const ready = status === 'Ready';
    const latest = latestUpdate(data);
    return <StatePanel tone={ready || task.status !== 'active' ? 'idle' : 'running'} title={obligation.line.replace(/\.$/, '')} note={obligation.next.replace(/^Next: (.)/, (_, first: string) => first.toUpperCase())}>
      {!ready && <>{latest && <div className="state-block"><h3>Latest update</h3><p>{latest.summary} · <time dateTime={latest.time}>{relativeTime(latest.time)}</time></p></div>}
      <div className="state-actions">
        {!agentTask && participant && <Button onClick={() => showConversation(participant.agent_id)}>Watch the conversation</Button>}
        {!closed && <Button variant="danger" disabled={locked} title="Stops execution. You can archive the task afterwards." onClick={() => void action('cancel')}>{pending === 'cancel' ? 'Cancelling…' : 'Cancel execution'}</Button>}
      </div></>}
    </StatePanel>;
  }

  // Stopped worktrees can still be merged, but the page says the checks did not pass.
  const cardMerge = worktree && closed && task.status !== 'completed';
  return <section className={`task-page task-view ${activeTab && wide ? 'has-details' : ''}`}>
    <TaskHeader task={task} workspace={workspace} status={status} stage={stagePhrase(progress, task).replace(' · ', ', ')} menu={menu} />
    {failure && <Notice tone="danger">{failure}</Notice>}
    {error && <Notice tone="danger" title={error} action={<Button onClick={refresh}>Retry task</Button>}>Showing saved task state.</Notice>}
    {progress && <TaskRail progress={progress} statusLabel={status} selected={activeTab === 'conversation' ? participant?.agent_id : undefined} onSelect={showConversation} />}
    <div className="task-view-grid">
      <div className="task-view-main">
        {!envelopeDurable && <Notice tone="waiting" title="Question recovery is held only in memory.">Keep this page open.</Notice>}
        {inputs.slice(0, 1).map(input => <PendingInput position={{ index: 0, total: inputs.length + (planWaiting ? 1 : 0) }} headingId="task-input" approvalHint={reviewHint(data)} key={input.request_id} input={input} onRefresh={refresh} messages={data.messages} attachmentContext={{ workspaceId: task.workspace_id, taskId }} disabled={locked} inactive={!pending_input.some(active => active.request_id === input.request_id)} onDismiss={() => { focusSummary(); setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); }} onResolved={() => { setDismissed(previous => [...previous, input.request_id]); setRetained(previous => previous.filter(item => item.request_id !== input.request_id)); focusSummary(); refresh(); }} />)}
        {planWaiting && !inputs.length && <PlanApproval headingId="plan-approval" key={`${taskId}:${data.plan_approval!.id}`} taskId={taskId} plan={data.plan_approval!} disabled={locked || closed} refresh={refreshAll} />}
        {!waiting && (stopped ? stoppedPanel() : calmPanel())}
        {data.claude_design && !closed && !inputs.some(input => designReviewOption(input.options)) && <ClaudeDesignStatus state={data.claude_design} />}
        {agentTask && conversation}
        {agentTask && !closed && <div className="task-reply"><h3 id="task-reply" tabIndex={-1} className="visually-hidden">Reply to the task</h3><TaskReply taskId={taskId} workspaceId={task.workspace_id} messages={data.messages} disabled={!!error} unavailable={closed || busy || !!pending || waiting} reason={waiting ? 'Answer the question above to reply here.' : undefined} refresh={refresh} /></div>}
      </div>
      {worktree && <section className="worktree-card" aria-labelledby="worktree-title"><h2 id="worktree-title">Worktree</h2>
        {task.status === 'completed' && <div ref={setFactsSlot} />}
        {!closed && <><dl><dt>Branch</dt><dd><code title={worktree.path}>{worktree.branch}</code></dd></dl><p className="muted">Merging and the test instance open up when the task finishes or stops.</p></>}
        {cardMerge && <MergeAndArchive key={`merge:${worktree.workspace_id}`} workspace={worktree} disabled={locked || !!navigation.error} note="This work has not passed all its checks yet." />}
        {closed && worktree.status !== 'archived' && <WorktreeInstance key={`instance:${worktree.workspace_id}`} workspace={worktree} disabled={!!error || !!navigation.error || worktree.status !== 'active'} />}
      </section>}
      {wide && detailsPanel}
    </div>
    {!activeTab && <DetailsBar tabs={tabs} onOpen={openDetail} />}
    {!wide && detailsPanel}
    {phone && <div className="task-action-bar" ref={setBarSlot} />}
  </section>;
}
