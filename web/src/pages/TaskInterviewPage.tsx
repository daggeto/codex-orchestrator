import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { Check, Copy, Eraser, LoaderCircle, Send } from 'lucide-react';
import { post } from '../api';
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
import type { DesignMessage, TaskInterviewReply, TaskPlan, TaskPlanItem, WorkspaceRecord } from '../types';

const STARTERS = [
  'Fix a bug I keep hitting',
  'Add a backend endpoint and a screen that uses it',
  'Clean up a part of the code that is hard to change',
];

interface Saved { messages: DesignMessage[]; plan: TaskPlan | null; problems?: TaskInterviewReply['problems'] }

export function TaskInterviewPage() {
  const { workspaceId } = useParams();
  return <TaskInterview key={workspaceId} workspaceId={workspaceId || ''} />;
}

function itemLabel(item: TaskPlanItem) {
  if (item.kind === 'human') return 'You';
  if (item.kind === 'chat') return `Chat${item.roles && Object.keys(item.roles)[0] ? ` · ${Object.keys(item.roles)[0]}` : ''}`;
  const lanes = item.lanes ? [item.lanes.ui === false ? 'no UI' : item.lanes.ui ? 'UI' : '', item.lanes.mode === 'quick' ? 'quick' : ''].filter(Boolean) : [];
  return `${item.workflow || 'workflow'}${lanes.length ? ` · ${lanes.join(', ')}` : ''}`;
}

/** Interview with the task-interviewer profile. It ends in a brief and a proposed plan. */
function TaskInterview({ workspaceId }: { workspaceId: string }) {
  const storageKey = `task-interview:${workspaceId}`;
  const { data, error } = useResource<{ workspace: WorkspaceRecord }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  const workspace = data?.workspace;
  const [saved] = useState<Saved>(() => readJson<Saved>(() => localStorage, storageKey) || { messages: [], plan: null });
  const [messages, setMessages] = useState<DesignMessage[]>(saved.messages);
  const [plan, setPlan] = useState<TaskPlan | null>(saved.plan);
  const [problems, setProblems] = useState<TaskInterviewReply['problems']>(saved.problems || []);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState('');
  const [copyError, setCopyError] = useState('');
  const log = useRef<HTMLDivElement>(null);
  const attachmentContext = useMemo(() => ({ workspaceId }), [workspaceId]);
  const attachments = useAttachments(`${storageKey}:attachments`, attachmentContext);
  const localFiles = useRef(new Map<string, File>());

  useEffect(() => {
    if (messages.length || plan) writeJson(() => localStorage, storageKey, { messages, plan, problems });
    else removeStored(storageKey);
  }, [messages, plan, problems, storageKey]);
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
      }, 300_000);
      setMessages(current => [...current, { role: 'assistant', content: reply.reply }]);
      if (reply.plan) { setPlan(reply.plan); setProblems(reply.problems); }
      else if (reply.problems.length) setProblems(reply.problems);
    } catch (reason) {
      setMessages(current => [...current, { role: 'assistant', content: reason instanceof Error ? reason.message : String(reason), error: true }]);
    } finally { setBusy(false); }
  }

  async function copy(id: string, value: string) {
    try { await navigator.clipboard.writeText(value); setCopied(id); setCopyError(''); window.setTimeout(() => setCopied(''), 2000); }
    catch { setCopyError('Copy failed. Select the text and copy it manually.'); }
  }

  function startOver() {
    if (!window.confirm('Start over? This clears the interview and the plan.')) return;
    setMessages([]); setPlan(null); setProblems([]); setText(''); setCopyError('');
    attachments.clear(); localFiles.current.clear();
  }

  if (!workspace) return <ResourceState error={!!error}>{error || (data ? 'Workspace not found' : 'Loading workspace…')}</ResourceState>;
  const interrupted = !busy && messages.at(-1)?.role === 'user';
  const sendDisabled = busy || !attachments.ready || !(text.trim() || attachments.files.length);
  const workspacePath = `/workspaces/${encodeURIComponent(workspaceId)}`;
  return <>
    <PageHeader eyebrow={<Link to={workspacePath}>{workspaceLabel(workspace)}</Link>} title="Interview me"
      description="Say what you want done. The interviewer reads the code, asks what it can't find out, then proposes the cheapest plan that gets it done. Say “move on” whenever you want the plan."
      actions={(messages.length > 0 || plan) && <Button disabled={busy} onClick={startOver}><Eraser size={14} aria-hidden /> Start over</Button>} />
    <div className="task-layout"><div className="task-main">
      <section className="assistant design-interview" aria-label="Task interview">
        <div className="assistant-log" ref={log} aria-live="polite">
          {messages.length === 0 && <div className="assistant-empty">
            <p>What do you want to get done? A sentence is enough.</p>
            <div className="assistant-suggestions">{STARTERS.map(item => <button type="button" key={item} disabled={busy} onClick={() => setText(item)}>{item}</button>)}</div>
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
          <textarea aria-label="Answer the interviewer" rows={2} value={text}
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
    </div><aside className="task-side">
      <Card>
        <h2>Plan</h2>
        {!plan ? <p className="muted">The brief and the proposed plan appear here when the interviewer has enough. Say “move on” to get it now.</p> : <>
          <p><strong>{plan.brief.title}</strong></p>
          {plan.brief.goal && <p>{plan.brief.goal}</p>}
          <ol className="task-plan-items">{plan.items.map(item => <li key={item.id}>
            <p><strong>{item.title || item.id}</strong> <span className="muted">{itemLabel(item)}</span></p>
            {!!item.depends_on?.length && <p className="muted">Waits for {item.depends_on.join(', ')}</p>}
            {item.lanes?.reason && <p className="muted">{item.lanes.reason}</p>}
            <Button size="sm" onClick={() => void copy(item.id, item.prompt)}>{copied === item.id ? <><Check size={14} aria-hidden /> Copied</> : <><Copy size={14} aria-hidden /> Copy prompt</>}</Button>
          </li>)}</ol>
          {!!plan.brief.acceptance?.length && <><h3>Done when</h3><ul>{plan.brief.acceptance.map(line => <li key={line}>{line}</li>)}</ul></>}
          {!!plan.manual_steps?.length && <><h3>You do</h3><ul>{plan.manual_steps.map(line => <li key={line}>{line}</li>)}</ul></>}
          {plan.rationale && <p className="muted">{plan.rationale}</p>}
        </>}
        {!!problems.length && <div role="alert" className="error"><p>The plan has problems. Ask the interviewer to fix them:</p><ul>{problems.map(item => <li key={`${item.path}:${item.message}`}>{item.path && <code>{item.path}</code>} {item.message}</li>)}</ul></div>}
        {copyError && <p role="alert" className="error">{copyError}</p>}
      </Card>
      <Card>
        <h2>Next steps</h2>
        <p>Starting a plan from here is coming next. For now, copy an item's prompt and start it from <Link to={workspacePath}>Advanced</Link> with the workflow the plan names.</p>
      </Card>
    </aside></div>
  </>;
}
