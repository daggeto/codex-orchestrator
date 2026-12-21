import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { Eraser, Check, Network, LoaderCircle, MessageSquare, Play, SlidersHorizontal, Send } from 'lucide-react';
import { ApiError, clearSubmissionIdentity, post, submissionIdentity } from '../api';
import { useResource } from '../useResource';
import { workspaceLabel } from '../workspaceLabel';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { MessageContent } from '../components/MessageContent';
import { AttachmentPicker, LocalPreview } from '../components/AttachmentPicker';
import { useAttachments } from '../useAttachments';
import type { Selection } from '../useAttachments';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { TaskPlanDraft } from '../components/TaskPlanDraft';
import type { DesignMessage, Mission, TaskInterviewReply, TaskPlan, TaskPlanItem, WorkspaceRecord } from '../types';

const STARTERS = [
  'Fix a bug I keep hitting',
  'Add a backend endpoint and a screen that uses it',
  'Clean up a part of the code that is hard to change',
];

interface Saved { messages: DesignMessage[]; plan: TaskPlan | null; problems?: TaskInterviewReply['problems']; started?: Record<string, string>; mission?: string }

export function TaskInterviewPage() {
  const { workspaceId } = useParams();
  return <TaskInterview key={workspaceId} workspaceId={workspaceId || ''} />;
}

/** Change plan on a mission: the interviewer sees the current plan and step statuses and revises it. */
export function MissionReplanPage() {
  const { missionId = '' } = useParams();
  const { data: mission, error } = useResource<Mission>(`/api/missions/${encodeURIComponent(missionId)}`);
  if (!mission) return <ResourceState error={!!error}>{error || 'Loading mission…'}</ResourceState>;
  return <TaskInterview key={missionId} workspaceId={mission.workspace_id} mission={mission} />;
}

/** The prompt a plan item starts with, as the server builds it (workflows/task_plan.py submission). */
function itemPrompt(plan: TaskPlan, item: TaskPlanItem) {
  const lines = [item.prompt];
  const criteria = item.acceptance?.length ? item.acceptance
    : plan.items.filter(entry => entry.kind !== 'human').length === 1 ? plan.brief.acceptance : [];
  if (criteria?.length) lines.push('', '## Done when', ...criteria.map(line => `- ${line}`));
  if (plan.brief.out_of_scope?.length) lines.push('', '## Out of scope', ...plan.brief.out_of_scope.map(line => `- ${line}`));
  if (plan.brief.assumptions?.length) lines.push('', '## Assumptions', ...plan.brief.assumptions.map(line => `- ${line}`));
  return lines.join('\n');
}

/** Interview with the task-interviewer profile. It ends in a brief and a proposed plan. */
function TaskInterview({ workspaceId, mission: target }: { workspaceId: string; mission?: Mission }) {
  const storageKey = target ? `task-interview:mission:${target.mission_id}` : `task-interview:${workspaceId}`;
  const { data, error } = useResource<{ workspace: WorkspaceRecord }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  const workspace = data?.workspace;
  const [saved] = useState<Saved>(() => readJson<Saved>(() => localStorage, storageKey) || { messages: [], plan: null });
  const [messages, setMessages] = useState<DesignMessage[]>(saved.messages);
  const [plan, setPlan] = useState<TaskPlan | null>(saved.plan);
  const [problems, setProblems] = useState<TaskInterviewReply['problems']>(saved.problems || []);
  const [started, setStarted] = useState<Record<string, string>>(saved.started || {});
  const [mission, setMission] = useState<string | undefined>(saved.mission);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState<string | null>(null);
  const [startError, setStartError] = useState('');
  const navigate = useNavigate();
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const attachmentContext = useMemo(() => ({ workspaceId }), [workspaceId]);
  const attachments = useAttachments(`${storageKey}:attachments`, attachmentContext);
  const localFiles = useRef(new Map<string, File>());

  useEffect(() => {
    if (messages.length || plan) writeJson(() => localStorage, storageKey, { messages, plan, problems, started, mission });
    else removeStored(storageKey);
  }, [messages, plan, problems, started, mission, storageKey]);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' }); }, [messages.length, busy]);

  async function ask(content: string) {
    const trimmed = content.trim();
    const files = attachments.files;
    if (!(trimmed || files.length) || busy || !attachments.ready) return;
    const message: DesignMessage = { role: 'user', content: trimmed };
    if (files.length) {
      message.attachments = attachments.payload;
      message.files = files.map(({ attachment_id, filename }) => ({ attachment_id, filename }));
      for (const file of files) if (file.local) localFiles.current.set(file.attachment_id, file.local);
      attachments.clear();
    }
    setText('');
    await send([...messages.filter(item => !item.error), message]);
  }

  // Messages are saved before the reply arrives, so a reload mid-request leaves a trailing user message.
  async function send(next: DesignMessage[]) {
    setMessages(next); setBusy(true);
    try {
      const reply = await post<TaskInterviewReply>(`/api/workspaces/${encodeURIComponent(workspaceId)}/task-interview`, {
        messages: next.map(({ role, content: body, attachments: refs }) => ({ role, content: body, ...(refs ? { attachments: refs } : {}) })),
        ...(target ? { mission_id: target.mission_id } : {}),
      }, 300_000);
      setMessages(current => [...current, { role: 'assistant', content: reply.reply }]);
      if (reply.plan) { setPlan(reply.plan); setProblems(reply.problems); setStartError(''); setStarted({}); setMission(undefined); }
      else if (reply.problems.length) setProblems(reply.problems);
    } catch (reason) {
      setMessages(current => [...current, { role: 'assistant', content: reason instanceof Error ? reason.message : String(reason), error: true }]);
    } finally { setBusy(false); }
  }

  // The server validates the plan again and starts the item as a task; a retry reuses the same key.
  async function start(item: TaskPlanItem) {
    if (!plan || starting) return;
    const key = `task-plan:${workspaceId}:${item.id}`;
    const payload = { plan, item_id: item.id };
    setStarting(item.id); setStartError('');
    try {
      const idempotency_key = submissionIdentity(key, payload);
      const result = await post<{ task_id: string }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/task-plan/start`, { ...payload, idempotency_key });
      clearSubmissionIdentity(key, idempotency_key);
      setStarted(current => ({ ...current, [item.id]: result.task_id }));
      navigate(`/tasks/${encodeURIComponent(result.task_id)}`);
    } catch (reason) { failed(reason); } finally { setStarting(null); }
  }

  // Several items, dependencies or your own steps run as a mission of linked tasks.
  // The chat text kept with the mission, so the request can be compared with the plan later.
  function transcript() {
    return messages.filter(message => !message.error).map(message => ({ role: message.role, content: message.content }));
  }

  async function startMission() {
    if (!plan || starting) return;
    const key = `task-mission:${workspaceId}`;
    const payload = { plan };
    setStarting('mission'); setStartError('');
    try {
      const idempotency_key = submissionIdentity(key, payload);
      const result = await post<Mission>(`/api/workspaces/${encodeURIComponent(workspaceId)}/missions`, { ...payload, idempotency_key, interview: transcript() }, 120_000);
      clearSubmissionIdentity(key, idempotency_key);
      setMission(result.mission_id);
      navigate(`/missions/${encodeURIComponent(result.mission_id)}`);
    } catch (reason) { failed(reason); } finally { setStarting(null); }
  }

  // Swap the revised plan into the mission. Done steps keep their results; ready steps start.
  async function applyToMission() {
    if (!plan || !target || starting) return;
    setStarting('mission'); setStartError('');
    try {
      await post<Mission>(`/api/missions/${encodeURIComponent(target.mission_id)}/plan`, { plan, interview: transcript() }, 120_000);
      removeStored(storageKey);
      navigate(`/missions/${encodeURIComponent(target.mission_id)}`);
    } catch (reason) { failed(reason); } finally { setStarting(null); }
  }

  function failed(reason: unknown) {
    const details = reason instanceof ApiError ? (reason.details as { problems?: TaskInterviewReply['problems'] } | undefined) : undefined;
    if (details?.problems?.length) setProblems(details.problems);
    setStartError(reason instanceof Error ? reason.message : String(reason));
  }

  // Advanced opens with the first agent item's prompt as the draft and its workflow selected.
  function openAdvanced() {
    const item = plan?.items.find(entry => entry.kind !== 'human');
    if (!plan || !item) return;
    try {
      sessionStorage.setItem(`workspace:${workspaceId}`, itemPrompt(plan, item));
      localStorage.setItem('start-task-mode', 'advanced');
    } catch { /* The composer opens without the draft. */ }
    navigate(`/workspaces/${encodeURIComponent(workspaceId)}`, { state: { preset: item.kind === 'workflow' && item.workflow ? { workflow: item.workflow } : {} } });
  }

  function startOver() {
    if (!window.confirm('Start over? This clears the interview and the plan.')) return;
    setMessages([]); setPlan(null); setProblems([]); setText(''); setStarted({}); setMission(undefined); setStartError('');
    attachments.clear(); localFiles.current.clear();
  }

  if (!workspace) return <ResourceState error={!!error}>{error || (data ? 'Workspace not found' : 'Loading workspace…')}</ResourceState>;
  const interrupted = !busy && messages.at(-1)?.role === 'user';
  const sendDisabled = busy || !attachments.ready || !(text.trim() || attachments.files.length);
  const workspacePath = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const agentItems = plan?.items.filter(item => item.kind !== 'human') || [];
  // A plan that is one task with nothing around it starts as that task; anything else is a mission.
  const single = !target && plan?.items.length === 1 && agentItems.length === 1 ? agentItems[0] : null;
  const missionPath = target && `/missions/${encodeURIComponent(target.mission_id)}`;
  const blocked = busy || !!starting || problems.length > 0;
  return <>
    <PageHeader eyebrow={missionPath ? <Link to={missionPath}>{target.title}</Link> : <Link to={workspacePath}>{workspaceLabel(workspace)}</Link>}
      title={target ? 'Change the plan' : 'Interview me'}
      description={target
        ? 'Say what changed. The interviewer sees the current plan and which steps are done, running or failed, and proposes a revised plan for this mission.'
        : 'Say what you want done. The interviewer reads the code, asks what it can\'t find out, then proposes the cheapest plan that gets it done. Say “move on” whenever you want the plan.'}
      actions={(messages.length > 0 || plan) && <Button disabled={busy} onClick={startOver}><Eraser size={14} aria-hidden /> Start over</Button>} />
    <div className="task-layout"><div className="task-main">
      <section className="assistant design-interview" aria-label="Task interview">
        <div className="assistant-log" ref={log} aria-live="polite">
          {messages.length === 0 && <div className="assistant-empty">
            <p>{target ? 'What should change in this mission? New requirements, a step to redo, or why a step failed.' : 'What do you want to get done? A sentence is enough.'}</p>
            {!target && <div className="assistant-suggestions">{STARTERS.map(item => <button type="button" key={item} disabled={busy} onClick={() => setText(item)}>{item}</button>)}</div>}
          </div>}
          {messages.map((item, index) => <div key={index} className={`assistant-message is-${item.role}${item.error ? ' is-error' : ''}`}>
            {item.role === 'user' ? <>
              {item.content && <p>{item.content}</p>}
              {!!item.files?.length && <ul className="attachment-list">{item.files.map(file => <li key={file.attachment_id}>
                <LocalPreview file={{ ...file, local: localFiles.current.get(file.attachment_id) } as Selection} />
                <span className="attachment-name">{file.filename}</span>
              </li>)}</ul>}
            </> : <MessageContent text={item.content} />}
          </div>)}
          {interrupted && <div className="assistant-message is-assistant is-error" role="status">
            <p>The reply to your last message was lost because the page reloaded before it arrived.</p>
            <Button onClick={() => void send(messages)}>Resend</Button>
          </div>}
          {busy && <div className="assistant-message is-assistant is-thinking"><LoaderCircle size={14} className="spin" aria-hidden /> Reading the code and thinking…</div>}
        </div>
        <form className="assistant-composer" onSubmit={event => { event.preventDefault(); void ask(text); }}
          onDragOver={event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); }}
          onDrop={event => { if (event.dataTransfer.files.length) { event.preventDefault(); if (!busy) void attachments.select(event.dataTransfer.files); } }}>
          <textarea ref={input} aria-label="Answer the interviewer" rows={2} value={text}
            placeholder={plan ? 'Ask for changes to the plan' : 'Describe the task or answer the question'}
            onChange={event => setText(event.target.value)}
            onPaste={event => {
              if (!attachments.limits?.enabled) return;
              const files = Array.from(event.clipboardData.items).filter(item => item.kind === 'file')
                .map(item => item.getAsFile()).filter((file): file is File => file !== null);
              if (!files.length) return;
              event.preventDefault();
              if (!busy) void attachments.select(files);
            }}
            onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void ask(text); } }} />
          <Button type="submit" variant="primary" aria-label="Send" disabled={sendDisabled}>{busy ? <LoaderCircle size={16} className="spin" aria-hidden /> : <Send size={16} aria-hidden />}</Button>
        </form>
        <AttachmentPicker controller={attachments} disabled={busy} />
      </section>
      {plan && <Card className="task-plan-card">
        <h2>{plan.brief.title || 'Plan'}</h2>
        <TaskPlanDraft plan={plan} />
        <div className="task-plan-actions">
          {single && (started[single.id]
            ? <Link to={`/tasks/${encodeURIComponent(started[single.id])}`}>Open task</Link>
            : <Button variant="primary" disabled={blocked} onClick={() => void start(single)}>
              {starting ? <LoaderCircle size={14} className="spin" aria-hidden /> : <Play size={14} aria-hidden />} Start</Button>)}
          {target && <Button variant="primary" disabled={blocked} onClick={() => void applyToMission()}>
            {starting ? <LoaderCircle size={14} className="spin" aria-hidden /> : <Check size={14} aria-hidden />} Apply to mission</Button>}
          {!target && !single && agentItems.length > 0 && (mission
            ? <Link to={`/missions/${encodeURIComponent(mission)}`}>Open mission</Link>
            : <Button variant="primary" disabled={blocked} onClick={() => void startMission()}>
              {starting ? <LoaderCircle size={14} className="spin" aria-hidden /> : <Network size={14} aria-hidden />} Start mission</Button>)}
          <Button disabled={busy} onClick={() => input.current?.focus()}><MessageSquare size={14} aria-hidden /> Change something</Button>
          {!target && plan.items.some(item => item.kind !== 'human') && <Button disabled={busy} onClick={openAdvanced}><SlidersHorizontal size={14} aria-hidden /> Open in Advanced</Button>}
        </div>
        {!!problems.length && <div role="alert" className="error"><p>The plan has problems. Ask the interviewer to fix them:</p><ul>{problems.map(item => <li key={`${item.path}:${item.message}`}>{item.path && <code>{item.path}</code>} {item.message}</li>)}</ul></div>}
        {startError && !problems.length && <p role="alert" className="error">{startError}</p>}
      </Card>}
    </div><aside className="task-side">
      <Card>
        <h2>How this works</h2>
        {target ? <>
          <p>Applying the revised plan keeps done steps as they are. Failed or cancelled steps start again from the new plan, steps you drop are removed, and every agent step that is ready starts.</p>
          <p className="muted">A running step keeps its task. Use Start over on the mission page to run it from the new plan.</p>
        </> : !plan ? <p className="muted">The brief and the proposed plan appear under the chat when the interviewer has enough. Say “move on” to get it now.</p> : <>
          <p>A one-step plan starts as a task. A bigger plan starts as a mission: steps that wait for nothing start right away, each in its own worktree, and the rest unlock as their dependencies finish. Ask in the chat to change anything first.</p>
          <p className="muted">Open in Advanced copies the first step into the task composer so you can adjust every setting yourself.</p>
        </>}
      </Card>
    </aside></div>
  </>;
}
