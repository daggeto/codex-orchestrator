import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { Eraser, Check, Network, LoaderCircle, MessageSquare, Play, SlidersHorizontal, Send, Square } from 'lucide-react';
import { ApiError, clearSubmissionIdentity, post, send as request, submissionIdentity } from '../api';
import { useResource } from '../useResource';
import { workspaceLabel } from '../workspaceLabel';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { queryClient } from '../liveData';
import { MessageContent } from '../components/MessageContent';
import { AttachmentPicker, LocalPreview } from '../components/AttachmentPicker';
import { useAttachments } from '../useAttachments';
import type { Selection } from '../useAttachments';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { TaskPlanDraft } from '../components/TaskPlanDraft';
import type { DesignMessage, Interview, Mission, TaskPlan, TaskPlanItem, WorkspaceRecord } from '../types';

const STARTERS = [
  'I have an idea and want to think it through',
  'Find out why something is broken and fix it',
  'Plan a feature and start the work',
];

/** A chat an older version of this page kept in the browser. */
interface Saved { messages?: DesignMessage[]; plan?: TaskPlan | null; started?: Record<string, string>; mission?: string }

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

/** "3 min" once an answer has taken a while; nothing in the first minute. */
export function elapsed(since: string | null, now = Date.now()) {
  const minutes = since ? Math.floor((now - Date.parse(since)) / 60_000) : 0;
  return minutes > 0 ? `${minutes} min` : '';
}

/** The open conversation with the interviewer. The server owns it, so it goes on when this page closes. */
function TaskInterview({ workspaceId, mission: target }: { workspaceId: string; mission?: Mission }) {
  const storageKey = target ? `task-interview:mission:${target.mission_id}` : `task-interview:${workspaceId}`;
  const { data, error } = useResource<{ workspace: WorkspaceRecord }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  const workspace = data?.workspace;
  const base = `/api/workspaces/${encodeURIComponent(workspaceId)}/interview`;
  const query = target ? `?mission_id=${encodeURIComponent(target.mission_id)}` : '';
  const chat = useResource<Interview>(base + query, 2000);
  const { messages = [], plan = null, problems: savedProblems = [], started = {}, mission } = chat.data || {};
  const [startProblems, setProblems] = useState<Interview['problems']>([]);
  const problems = savedProblems.length ? savedProblems : startProblems;
  const answering = chat.data?.status === 'running';
  const draftKey = `${storageKey}:draft`;
  const [text, setText] = useState(() => readJson<string>(() => localStorage, draftKey) || '');
  useEffect(() => { if (text) writeJson(() => localStorage, draftKey, text); else removeStored(draftKey); }, [text, draftKey]);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState('');
  const busy = sending || answering || !chat.data;
  const [starting, setStarting] = useState<string | null>(null);
  const [startError, setStartError] = useState('');
  const navigate = useNavigate();
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const attachmentContext = useMemo(() => ({ workspaceId }), [workspaceId]);
  const attachments = useAttachments(`${storageKey}:attachments`, attachmentContext);
  const localFiles = useRef(new Map<string, File>());

  function show(next: Interview) { queryClient.setQueryData(['resource', base + query], next); }

  // Chats from before the server kept them move over once, then the browser copy goes.
  const imported = useRef(false);
  useEffect(() => {
    if (!chat.data || imported.current) return;
    imported.current = true;
    const old = readJson<Saved>(() => localStorage, storageKey);
    if (!old) return;
    if (chat.data.messages.length || !old.messages?.length) { removeStored(storageKey); return; }
    post<Interview>(`${base}/import${query}`, old).then(next => { show(next); removeStored(storageKey); })
      .catch(reason => setSendError(reason instanceof Error ? reason.message : String(reason)));
  }, [chat.data]);
  useEffect(() => { setProblems([]); setStartError(''); }, [messages.length]);
  // What the interviewer is doing changes in memory, not in the database, so ask for it while it works.
  useEffect(() => {
    if (!answering) return;
    const timer = setInterval(() => { if (document.visibilityState !== 'hidden') chat.refresh(); }, 2000);
    return () => clearInterval(timer);
  }, [answering]);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [messages.length, answering]);

  async function act(change: () => Promise<Interview>) {
    setSending(true); setSendError('');
    try { show(await change()); return true; }
    catch (reason) { setSendError(reason instanceof Error ? reason.message : String(reason)); chat.refresh(); return false; }
    finally { setSending(false); }
  }

  // The same id is reused when sending the same text again, so a lost response never runs it twice.
  const attempt = useRef<{ id: string; content: string } | null>(null);
  async function ask(content: string) {
    const trimmed = content.trim();
    const files = attachments.files;
    if (!(trimmed || files.length) || busy || !attachments.ready) return;
    if (attempt.current?.content !== trimmed) attempt.current = { id: crypto.randomUUID(), content: trimmed };
    for (const file of files) if (file.local) localFiles.current.set(file.attachment_id, file.local);
    const sent = await act(() => post<Interview>(`${base}/messages${query}`, {
      message_id: attempt.current!.id, content: trimmed, ...(files.length ? { attachments: attachments.payload } : {}),
    }));
    if (!sent) return;
    attempt.current = null;
    setText(''); attachments.clear();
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
      chat.refresh();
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
      chat.refresh();
      navigate(`/missions/${encodeURIComponent(result.mission_id)}`);
    } catch (reason) { failed(reason); } finally { setStarting(null); }
  }

  // Swap the revised plan into the mission. Done steps keep their results; ready steps start.
  async function applyToMission() {
    if (!plan || !target || starting) return;
    setStarting('mission'); setStartError('');
    try {
      await post<Mission>(`/api/missions/${encodeURIComponent(target.mission_id)}/plan`, { plan, interview: transcript() }, 120_000);
      show(await request<Interview>('DELETE', base + query));
      navigate(`/missions/${encodeURIComponent(target.mission_id)}`);
    } catch (reason) { failed(reason); } finally { setStarting(null); }
  }

  function failed(reason: unknown) {
    const details = reason instanceof ApiError ? (reason.details as { problems?: Interview['problems'] } | undefined) : undefined;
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

  async function startOver() {
    if (!window.confirm('Start over? This clears the conversation and the plan. Changed files and started work stay.')) return;
    if (await act(() => request<Interview>('DELETE', base + query))) {
      setText(''); setStartError(''); attachments.clear(); localFiles.current.clear();
    }
  }

  if (!workspace) return <ResourceState error={!!error}>{error || (data ? 'Workspace not found' : 'Loading workspace…')}</ResourceState>;
  if (!chat.data) return <ResourceState error={!!chat.error}>{chat.error || 'Loading the conversation…'}</ResourceState>;
  const unanswered = !busy && messages.length > 0 && (messages.at(-1)!.error || messages.at(-1)!.role === 'user');
  const waited = elapsed(chat.data.turn_started_at);
  const sendDisabled = busy || !attachments.ready || !(text.trim() || attachments.files.length);
  const workspacePath = `/workspaces/${encodeURIComponent(workspaceId)}`;
  const agentItems = plan?.items.filter(item => item.kind !== 'human') || [];
  // A plan that is one task with nothing around it starts as that task; anything else is a mission.
  const single = !target && plan?.items.length === 1 && agentItems.length === 1 ? agentItems[0] : null;
  const missionPath = target && `/missions/${encodeURIComponent(target.mission_id)}`;
  const blocked = busy || !!starting || problems.length > 0;
  return <>
    <PageHeader eyebrow={missionPath ? <Link to={missionPath}>{target.title}</Link> : <Link to={workspacePath}>{workspaceLabel(workspace)}</Link>}
      title={target ? 'Change the plan' : 'Interviewer'}
      description={target
        ? 'Say what changed. The interviewer sees the current plan and which steps are done, running or failed, and proposes a revised plan for this mission.'
        : 'Work on anything in this checkout together: ask, think an idea through, have something changed, or plan bigger work and start it.'}
      actions={(messages.length > 0 || plan) && <Button disabled={busy} onClick={() => void startOver()}><Eraser size={14} aria-hidden /> Start over</Button>} />
    <div className="task-layout"><div className="task-main">
      <section className="assistant design-interview" aria-label="Interviewer conversation">
        <div className="assistant-log" ref={log} aria-live="polite">
          {messages.length === 0 && <div className="assistant-empty">
            <p>{target ? 'What should change in this mission? New requirements, a step to redo, or why a step failed.' : 'What are you working on? A question or a rough idea is enough.'}</p>
            {!target && <div className="assistant-suggestions">{STARTERS.map(item => <button type="button" key={item} disabled={busy} onClick={() => setText(item)}>{item}</button>)}</div>}
          </div>}
          {messages.map(item => <div key={item.id} className={`assistant-message is-${item.role}${item.error ? ' is-error' : ''}`}>
            {item.role === 'user' ? <>
              {item.content && <p>{item.content}</p>}
              {!!item.files?.length && <ul className="attachment-list">{item.files.map(file => <li key={file.attachment_id}>
                <LocalPreview file={{ ...file, local: localFiles.current.get(file.attachment_id) } as Selection} />
                <span className="attachment-name">{file.filename}</span>
              </li>)}</ul>}
            </> : <>
              <MessageContent text={item.content} />
              {!!item.changed_files?.length && <details className="interview-files"><summary>{item.changed_files.length === 1 ? '1 file changed' : `${item.changed_files.length} files changed`}</summary>
                <ul>{item.changed_files.map(file => <li key={file}><code>{file}</code></li>)}</ul></details>}
            </>}
          </div>)}
          {unanswered && <div><Button onClick={() => void act(() => post<Interview>(`${base}/retry${query}`, {}))}>Try again</Button></div>}
          {answering && <div className="assistant-message is-assistant is-thinking" role="status"><LoaderCircle size={14} className="spin" aria-hidden />
            <span>{chat.data.activity || 'Thinking…'}{waited && ` (${waited})`}</span></div>}
        </div>
        <form className="assistant-composer" onSubmit={event => { event.preventDefault(); void ask(text); }}
          onDragOver={event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); }}
          onDrop={event => { if (event.dataTransfer.files.length) { event.preventDefault(); if (!busy) void attachments.select(event.dataTransfer.files); } }}>
          <textarea ref={input} aria-label="Message the interviewer" rows={2} value={text}
            placeholder={target ? 'Say what should change' : 'Message the interviewer'}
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
          {answering
            ? <Button type="button" aria-label="Stop answering" disabled={sending} onClick={() => void act(() => post<Interview>(`${base}/stop${query}`, {}))}><Square size={16} aria-hidden /></Button>
            : <Button type="submit" variant="primary" aria-label="Send" disabled={sendDisabled}>{busy ? <LoaderCircle size={16} className="spin" aria-hidden /> : <Send size={16} aria-hidden />}</Button>}
        </form>
        <AttachmentPicker controller={attachments} disabled={busy} />
        {sendError && <p role="alert" className="error">{sendError}</p>}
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
        </> : !plan ? <p className="muted">Ask for a plan whenever you want one. It appears under the chat with a Start button, or tell the interviewer to start it.</p> : <>
          <p>A one-step plan starts as a task. A bigger plan starts as a mission: steps that wait for nothing start right away, each in its own worktree, and the rest unlock as their dependencies finish. Ask in the chat to change anything first.</p>
          <p className="muted">Open in Advanced copies the first step into the task composer so you can adjust every setting yourself.</p>
        </>}
        <p>You can leave this page. The interviewer keeps working, and its answer is here when you come back.</p>
        <p className="muted">{chat.data.full_access
          ? 'It has full access: it can edit files in this checkout, run any command as you, and use the network. It asks before pushing, merging or deleting. While another agent works in this checkout it only reads.'
          : 'It can only read, because the task-interviewer profile is set to read-only on the Agents page.'}</p>
      </Card>
    </aside></div>
  </>;
}
