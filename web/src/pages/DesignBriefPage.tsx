import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { Check, Copy, Eraser, FolderCheck, LoaderCircle, Send } from 'lucide-react';
import { post } from '../api';
import { useResource } from '../useResource';
import { workspaceLabel } from '../workspaceLabel';
import { designSystemPath } from '../designSystem';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { MessageContent } from '../components/MessageContent';
import { AttachmentPicker, LocalPreview } from '../components/AttachmentPicker';
import { useAttachments } from '../useAttachments';
import type { Selection } from '../useAttachments';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { Input } from '../components/ui/primitives/input';
import type { DesignBrief, DesignInterviewReply, DesignMessage, PreparedDesignFolder, WorkspaceRecord } from '../types';

const STARTERS = [
  'A first-run empty state for the dashboard',
  'Redesign the settings page so it is easier to scan',
  'A review screen for approving agent changes',
];

interface Saved { messages: DesignMessage[]; brief: DesignBrief | null; designSystem?: DesignInterviewReply['design_system'] }

export function DesignBriefPage() {
  const { workspaceId } = useParams();
  return <DesignBrief key={workspaceId} workspaceId={workspaceId || ''} />;
}

/** Interview with the design-interviewer profile. It ends in a brief to paste into Claude Desktop. */
function DesignBrief({ workspaceId }: { workspaceId: string }) {
  const storageKey = `design-brief:${workspaceId}`;
  const { data, error } = useResource<{ workspace: WorkspaceRecord }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  const workspace = data?.workspace;
  const [saved] = useState<Saved>(() => readJson<Saved>(() => localStorage, storageKey) || { messages: [], brief: null });
  const [messages, setMessages] = useState<DesignMessage[]>(saved.messages);
  const [brief, setBrief] = useState<DesignBrief | null>(saved.brief);
  const [designSystem, setDesignSystem] = useState(saved.designSystem ?? null);
  const [slug, setSlug] = useState(saved.brief?.slug || '');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [slugError, setSlugError] = useState('');
  const [copied, setCopied] = useState<'brief' | 'folder' | ''>('');
  const [prepared, setPrepared] = useState<PreparedDesignFolder | null>(null);
  const [preparing, setPreparing] = useState(false);
  const log = useRef<HTMLDivElement>(null);
  // Reference images use the task chat's upload drafts. Local copies give
  // thumbnails for this session; after a reload only the file names remain.
  const attachmentContext = useMemo(() => ({ workspaceId }), [workspaceId]);
  const attachments = useAttachments(`${storageKey}:attachments`, attachmentContext);
  const localFiles = useRef(new Map<string, File>());

  useEffect(() => {
    if (messages.length || brief) writeJson(() => localStorage, storageKey, { messages, brief, designSystem });
    else removeStored(storageKey);
  }, [messages, brief, designSystem, storageKey]);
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

  // Sends the conversation and appends the reply. Messages are saved before the
  // reply arrives, so a reload mid-request leaves a trailing user message.
  async function send(next: DesignMessage[]) {
    setMessages(next); setBusy(true);
    try {
      const reply = await post<DesignInterviewReply>(`/api/workspaces/${encodeURIComponent(workspaceId)}/design-interview`, {
        slug: brief && slug !== brief.slug ? slug : undefined,
        messages: next.map(({ role, content: body, attachments: refs }) => ({ role, content: body, ...(refs ? { attachments: refs } : {}) })),
      }, 300_000);
      setMessages(current => [...current, { role: 'assistant', content: reply.reply }]);
      setDesignSystem(reply.design_system);
      if (reply.brief) { setBrief(reply.brief); setSlug(reply.brief.slug); setSlugError(''); }
    } catch (reason) {
      setMessages(current => [...current, { role: 'assistant', content: reason instanceof Error ? reason.message : String(reason), error: true }]);
    } finally { setBusy(false); }
  }

  async function renameFolder() {
    if (!brief || !slug.trim() || slug === brief.slug) return;
    try {
      const next = await post<DesignBrief>(`/api/workspaces/${encodeURIComponent(workspaceId)}/design-brief`, { name: brief.name, slug, body: brief.body });
      setBrief(next); setSlug(next.slug); setSlugError('');
    } catch (reason) { setSlugError(reason instanceof Error ? reason.message : String(reason)); }
  }

  // Writes BRIEF.md, CONTRACT.md and INSTRUCTIONS.md so a feature-designed task can hand the brief to Claude Design.
  async function prepare() {
    if (!brief || preparing) return;
    setPreparing(true); setSlugError('');
    try {
      const next = await post<PreparedDesignFolder>(`/api/workspaces/${encodeURIComponent(workspaceId)}/design-folder`, { name: brief.name, slug, body: brief.body });
      setPrepared(next); setBrief({ ...brief, slug: next.slug, folder: next.folder, markdown: next.markdown, exists: true }); setSlug(next.slug);
    } catch (reason) { setSlugError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setPreparing(false); }
  }

  async function copy(kind: 'brief' | 'folder', value: string) {
    try { await navigator.clipboard.writeText(value); setCopied(kind); window.setTimeout(() => setCopied(''), 2000); }
    catch { setSlugError('Copy failed. Select the text and copy it manually.'); }
  }

  function startOver() {
    if (!window.confirm('Start over? This clears the interview and the brief.')) return;
    setMessages([]); setBrief(null); setDesignSystem(null); setSlug(''); setText(''); setSlugError(''); setPrepared(null);
    attachments.clear(); localFiles.current.clear();
  }

  if (!workspace) return <ResourceState error={!!error}>{error || (data ? 'Workspace not found' : 'Loading workspace…')}</ResourceState>;
  // A trailing user message with no request in flight means the page was
  // reloaded or left before the interviewer replied.
  const interrupted = !busy && messages.at(-1)?.role === 'user';
  const sendDisabled = busy || !attachments.ready || !(text.trim() || attachments.files.length);
  return <>
    <PageHeader eyebrow={<Link to={`/workspaces/${encodeURIComponent(workspaceId)}`}>{workspaceLabel(workspace)}</Link>} title="Design brief"
      description="Answer a few questions about the feature. You get a brief to paste into Claude Desktop, which saves the finished design where new tasks can pick it up."
      actions={(messages.length > 0 || brief) && <Button disabled={busy} onClick={startOver}><Eraser size={14} aria-hidden /> Start over</Button>} />
    <div className="task-layout"><div className="task-main">
      <section className="assistant design-interview" aria-label="Design interview">
        <div className="assistant-log" ref={log} aria-live="polite">
          {messages.length === 0 && <div className="assistant-empty">
            <p>What are you designing? A sentence is enough; the interviewer reads the code before asking anything.</p>
            <div className="assistant-suggestions">{STARTERS.map(item => <button type="button" key={item} disabled={busy} onClick={() => void ask(item)}>{item}</button>)}</div>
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
            placeholder={brief ? 'Ask for changes to the brief' : 'Describe the feature or answer the question'}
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
        <h2>Brief</h2>
        {!brief ? <p className="muted">The brief appears here when the interviewer has enough to go on. You can also ask for it at any point.</p> : <>
          <p><strong>{brief.name}</strong></p>
          <label>Folder name<Input value={slug} onChange={event => setSlug(event.target.value)} onBlur={() => void renameFolder()}
            onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); void renameFolder(); } }} /></label>
          <p className="resource-path"><code>{brief.folder}</code></p>
          <p className="muted">{designSystem ? <>Follows the design system <code>{designSystem.path}/</code>.</> : <>No design system found, so the brief uses general design practice. <Link to={designSystemPath(workspace.repository_id)}>Create one</Link></>}</p>
          {brief.exists && <p role="status" className="muted">This folder already exists. Claude Desktop will overwrite it unless you pick another name.</p>}
          {prepared?.folder === brief.folder && <p role="status" className="muted">Wrote {prepared.files.join(', ')} to the folder. Start a <code>feature-designed</code> task and pick this brief. Claude Design runs in a terminal tab and you approve the screens before planning starts.</p>}
          {slugError && <p role="alert" className="error">{slugError}</p>}
          <div className="proposal-actions">
            <Button variant="primary" disabled={preparing} onClick={() => void prepare()}>{preparing ? <><LoaderCircle size={14} className="spin" aria-hidden /> Preparing…</> : prepared?.folder === brief.folder ? <><FolderCheck size={14} aria-hidden /> Prepared again</> : <><FolderCheck size={14} aria-hidden /> Prepare for Claude Design</>}</Button>
            <Button onClick={() => void copy('brief', brief.markdown)}>{copied === 'brief' ? <><Check size={14} aria-hidden /> Copied</> : <><Copy size={14} aria-hidden /> Copy brief</>}</Button>
            <Button onClick={() => void copy('folder', brief.folder)}>{copied === 'folder' ? <><Check size={14} aria-hidden /> Copied</> : 'Copy folder path'}</Button>
          </div>
        </>}
      </Card>
      <Card>
        <h2>Next steps</h2>
        <p>Let a task run Claude Design for you:</p>
        <ol>
          <li>Click <strong>Prepare for Claude Design</strong>.</li>
          <li>Start a <code>feature-designed</code> task and pick the brief. Claude Design designs every screen in a terminal tab you can watch.</li>
          <li>Approve the screens, or ask for changes, in the task. Then planning and implementation continue.</li>
        </ol>
        <p>Or design it yourself:</p>
        <ol>
          <li>Paste the brief into Claude Desktop and design the screens.</li>
          <li>Approve the design. Claude Desktop saves it to the folder above.</li>
          <li>Start a <code>feature</code> or <code>feature-lite</code> task and pick the design. Agents use it as direction and build with this project's components.</li>
        </ol>
        <p><Link to={`/workspaces/${encodeURIComponent(workspaceId)}`}>Back to the task composer</Link></p>
      </Card>
      {brief && <Card><h2>Preview</h2><div className="design-brief-preview"><MessageContent text={brief.markdown} /></div></Card>}
    </aside></div>
  </>;
}
