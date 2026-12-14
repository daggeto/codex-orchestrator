import { useEffect, useRef, useState } from 'react';
import { ArrowUp, Check, Container, FileSearch, LoaderCircle, Paperclip, RotateCcw, ScrollText, X } from 'lucide-react';
import { get, post, send } from '../api';
import type { DevSetupChatReply, DevSetupListing, DevSetupMessage, DevSetupSaveResult } from '../types';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { MessageContent } from './MessageContent';
import { Button } from './ui/Button';
import { Notice } from './ui/Notice';

const starters = [
  { Icon: Container, title: 'Create a Docker dev setup', detail: 'Reads the code and proposes compose and Dockerfiles for this checkout.', prompt: 'Prepare a Docker dev setup for this checkout.' },
  { Icon: FileSearch, title: 'Review my current setup', detail: 'Checks the files in .orch/dev and suggests focused improvements.', prompt: 'Review my Docker setup and propose improvements.' },
];

function fileStatus(file: { exists?: boolean; changed?: boolean }) {
  return !file.exists ? 'New' : file.changed ? 'Changed' : 'Unchanged';
}

export function DevSetupChat({ workspaceId, base, includeLog, onApplied, onEditor, beforeApply }: {
  workspaceId: string; base: string; includeLog: boolean; onApplied: () => void; onEditor: () => void; beforeApply: () => boolean;
}) {
  const key = `dev-setup:${workspaceId}`;
  const [messages, setMessages] = useState<DevSetupMessage[]>(() => readJson<DevSetupMessage[]>(() => localStorage, key) || []);
  const [input, setInput] = useState(includeLog ? 'Read the failed instance log and propose the smallest Docker setup fix.' : '');
  const [withLog, setWithLog] = useState(includeLog);
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState<number | null>(null);
  const [error, setError] = useState('');
  const composer = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; composer.current?.focus(); return () => { mounted.current = false; }; }, []);
  useEffect(() => { writeJson(() => localStorage, key, messages); }, [messages, key]);
  // Keep the newest message and the working indicator in view.
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' }); }, [messages.length, busy, error]);

  async function ask(text = input, retry = false) {
    if (busy || (!retry && !text.trim())) return;
    const next: DevSetupMessage[] = retry ? messages : [...messages, {role: 'user', content: text.trim(), logIncluded: withLog}];
    setMessages(next); writeJson(() => localStorage, key, next); setInput(''); setBusy(true); setError('');
    try {
      const result = await post<DevSetupChatReply>(base + '/chat', {messages: next.map(m => ({role: m.role, content: m.content})), include_log: retry ? next.at(-1)?.logIncluded : withLog}, 300000);
      const updated: DevSetupMessage[] = [...next, {role: 'assistant', content: result.reply, files: result.files, problems: result.problems, warnings: result.warnings, logIncluded: result.log_included}];
      writeJson(() => localStorage, key, updated);
      if (mounted.current) setMessages(updated);
    } catch (reason) { if (mounted.current) setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { if (mounted.current) { setBusy(false); composer.current?.focus(); } }
  }
  async function apply(index: number) {
    const proposal = messages[index];
    if (!beforeApply()) return;
    setApplying(index); setError('');
    try {
      // Re-read current files: a proposal may predate edits in another tab.
      const current = await get<DevSetupListing>(base);
      if (proposal.files?.some(file => current.files.some(existing => existing.path === file.path)) && !window.confirm('Overwrite the existing Docker setup files in this checkout?')) return;
      const result = await send<DevSetupSaveResult>('PUT', base, {files: proposal.files}, 30000);
      const updated = messages.map((message, i) => i === index ? {...message, applied: true} : message);
      writeJson(() => localStorage, key, updated);
      if (mounted.current) {
        setMessages(updated);
        if (result.validation && !result.validation.ok) setError(result.validation.unavailable ? 'Applied. Docker is unavailable, so the setup could not be validated.' : 'Applied, but compose validation found errors: ' + result.validation.errors);
      }
      onApplied();
    } catch (reason) { if (mounted.current) setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { if (mounted.current) setApplying(null); }
  }
  function startOver() {
    if (!window.confirm('Start over and discard this Docker setup conversation?')) return;
    setMessages([]); removeStored(key); setError(''); composer.current?.focus();
  }

  const interrupted = !busy && messages.at(-1)?.role === 'user';
  const locked = busy || applying !== null;
  const lastProposal = messages.reduce((found, item, index) => item.files?.length ? index : found, -1);

  return <div className="dev-setup-chat">
    <div className="dev-setup-log" ref={log} aria-label="Docker setup conversation" aria-live="polite">
      {!messages.length && <div className="dev-setup-empty">
        <span className="dev-setup-empty-icon" aria-hidden><Container size={20} /></span>
        <h3>Set up Docker for this checkout</h3>
        <p>The infrastructure agent reads your code, then proposes files for <code>.orch/dev</code>. Nothing is written until you apply them.</p>
        <div className="dev-setup-starters">
          {starters.map(({ Icon, title, detail, prompt }) => <button key={prompt} type="button" disabled={locked} onClick={() => void ask(prompt)}>
            <Icon size={16} aria-hidden /><span><strong>{title}</strong><small>{detail}</small></span>
          </button>)}
        </div>
      </div>}

      {messages.map((message, index) => <article key={index} className={`assistant-message is-${message.role}`} aria-label={message.role === 'user' ? 'You' : 'Infrastructure agent'}>
        {message.role === 'user' ? <p>{message.content}</p> : <MessageContent text={message.content} />}
        {message.role === 'user' && message.logIncluded && <span className="dev-setup-attached"><ScrollText size={12} aria-hidden /> Instance log attached</span>}
        {message.files?.length ? <section className="proposal-card dev-setup-proposal" aria-label="Proposed Docker setup">
          <header className="proposal-head">
            <strong>Proposed files</strong>
            <small>{message.files.length} {message.files.length === 1 ? 'file' : 'files'} in .orch/dev</small>
            {index !== lastProposal && <small className="dev-setup-superseded">Superseded</small>}
          </header>
          <ul className="dev-setup-file-list">
            {message.files.map(file => <li key={file.path}><details>
              <summary><code>{file.path}</code><span className={`dev-setup-file-status is-${fileStatus(file).toLowerCase()}`}>{fileStatus(file)}</span></summary>
              <pre>{file.content}</pre>
            </details></li>)}
          </ul>
          {!!message.problems?.length && <ul className="dev-setup-problems" role="alert">{message.problems.map((problem, i) => <li key={i}>{problem.path && <code>{problem.path}</code>} {problem.message}</li>)}</ul>}
          {!!message.warnings?.length && <ul className="dev-setup-warnings">{message.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}
          <footer className="proposal-actions">
            {message.applied
              ? <><span className="proposal-applied"><Check size={14} aria-hidden /> Applied. Start the test instance to try it.</span><Button onClick={onEditor}>Open in editor</Button></>
              : message.problems?.length
                ? <span className="muted">Fix the problems above before applying. Ask the agent to correct them.</span>
                : <Button variant="primary" disabled={locked} onClick={() => void apply(index)}>
                    {applying === index ? <><LoaderCircle size={14} className="spin" aria-hidden /> Applying…</> : 'Apply to checkout'}</Button>}
          </footer>
        </section> : null}
        {!message.files?.length && !!message.problems?.length && <ul className="dev-setup-problems" role="alert">{message.problems.map((problem, i) => <li key={i}>{problem.message}</li>)}</ul>}
      </article>)}

      {busy && <div className="assistant-message is-assistant is-thinking" role="status">
        <LoaderCircle size={14} className="spin" aria-hidden /> Reading the code and drafting a reply. This can take a few minutes.
      </div>}
      {interrupted && <Notice tone="waiting" title="No reply yet." action={<Button onClick={() => void ask(undefined, true)}><RotateCcw size={14} aria-hidden /> Resend</Button>}>
        The last request was interrupted before the agent answered.
      </Notice>}
      {error && <Notice tone="danger">{error}</Notice>}
    </div>

    <form className="dev-setup-composer" onSubmit={event => { event.preventDefault(); void ask(); }}>
      <label htmlFor="dev-setup-prompt" className="visually-hidden">Message the infrastructure agent</label>
      <div className="dev-setup-input">
        {withLog && <div className="dev-setup-chip">
          <Paperclip size={12} aria-hidden /> Last instance log
          <button type="button" aria-label="Remove the instance log" onClick={() => setWithLog(false)}><X size={12} aria-hidden /></button>
        </div>}
        <textarea ref={composer} id="dev-setup-prompt" rows={3} value={input} disabled={busy || interrupted}
          placeholder={messages.length ? 'Ask for changes or a follow-up…' : 'Describe your stack, services or what is failing…'}
          onChange={event => setInput(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void ask(); } }} />
        <div className="dev-setup-input-bar">
          <span className="dev-setup-hint">Enter to send · Shift+Enter for a new line</span>
          {messages.length > 0 && <Button variant="ghost" size="sm" disabled={locked} onClick={startOver}><RotateCcw size={14} aria-hidden /> Start over</Button>}
          <Button type="submit" variant="primary" size="icon-sm" aria-label="Send" disabled={busy || interrupted || !input.trim()}>
            {busy ? <LoaderCircle size={16} className="spin" aria-hidden /> : <ArrowUp size={16} aria-hidden />}
          </Button>
        </div>
      </div>
    </form>
  </div>;
}
