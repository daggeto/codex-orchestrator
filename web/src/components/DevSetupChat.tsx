import { useEffect, useRef, useState } from 'react';
import { get, post, send } from '../api';
import type { DevSetupChatReply, DevSetupListing, DevSetupMessage, DevSetupSaveResult } from '../types';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { MessageContent } from './MessageContent';
import { Button } from './ui/Button';

export function DevSetupChat({ workspaceId, base, includeLog, onApplied, onEditor, beforeApply }: {
  workspaceId: string; base: string; includeLog: boolean; onApplied: () => void; onEditor: () => void; beforeApply: () => boolean;
}) {
  const key = `dev-setup:${workspaceId}`;
  const [messages, setMessages] = useState<DevSetupMessage[]>(() => readJson<DevSetupMessage[]>(() => localStorage, key) || []);
  const [input, setInput] = useState(includeLog ? 'Read the failed instance log and propose the smallest Docker setup fix.' : '');
  const [withLog, setWithLog] = useState(includeLog);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const composer = useRef<HTMLTextAreaElement>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; composer.current?.focus(); return () => { mounted.current = false; }; }, []);
  useEffect(() => { writeJson(() => localStorage, key, messages); }, [messages, key]);
  async function ask(retry = false) {
    if (busy || (!retry && !input.trim())) return;
    const next: DevSetupMessage[] = retry ? messages : [...messages, {role: 'user', content: input.trim(), logIncluded: withLog}];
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
    setBusy(true); setError('');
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
    finally { if (mounted.current) setBusy(false); }
  }
  const interrupted = messages.at(-1)?.role === 'user';
  return <div className="assistant">
    <div><Button variant="ghost" disabled={busy || !messages.length} onClick={() => { if (window.confirm('Start over and discard this Docker setup conversation?')) { setMessages([]); removeStored(key); setError(''); } }}>Start over</Button></div>
    {!messages.length && <><p>The agent reads the code first. Nothing is written until you apply the proposed files.</p>{['Prepare a Docker dev setup for this checkout.', 'Review my Docker setup and propose improvements.'].map(text => <Button key={text} onClick={() => { setInput(text); composer.current?.focus(); }}>{text}</Button>)}</>}
    <div className="assistant-log" aria-label="Docker setup conversation">{messages.map((message, index) => <article key={index} className={`assistant-message is-${message.role}`}>
      <strong>{message.role === 'user' ? 'You' : 'Infrastructure agent'}</strong><MessageContent text={message.content} />
      {message.files?.length ? <div className="proposal-card"><h3>Proposed Docker setup</h3>
        {message.files.map(file => <details key={file.path}><summary><code>{file.path}</code> · {file.exists ? file.changed ? 'Changed' : 'Unchanged' : 'New'}</summary><pre>{file.content}</pre></details>)}
        {message.problems?.map((problem, i) => <p role="alert" key={i}>{problem.path}: {problem.message}</p>)}
        {message.warnings?.map((warning, i) => <p key={i}>{warning}</p>)}
        {message.applied ? <><p>Applied to .orch/dev/. Start the test instance to try it.</p><Button onClick={onEditor}>Open in editor</Button></> : !message.problems?.length && <Button disabled={busy} onClick={() => void apply(index)}>Apply to checkout</Button>}
      </div> : null}
      {!message.files?.length && message.problems?.map((problem, i) => <p role="alert" key={i}>{problem.message}</p>)}
    </article>)}</div>
    {error && <p role="alert">{error}</p>}
    {busy && <p role="status">Working…</p>}
    {!busy && interrupted && <><p>The previous reply was interrupted.</p><Button onClick={() => void ask(true)}>Resend</Button></>}
    {withLog && <div>Last instance log attached <Button variant="ghost" onClick={() => setWithLog(false)}>Remove log</Button></div>}
    <form className="assistant-composer" onSubmit={event => { event.preventDefault(); void ask(); }}>
      <label htmlFor="dev-setup-prompt">Message the infrastructure agent</label><textarea ref={composer} id="dev-setup-prompt" value={input} disabled={busy || interrupted} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void ask(); } }} />
      <Button type="submit" disabled={busy || interrupted || !input.trim()}>Send</Button>
    </form>
  </div>;
}
