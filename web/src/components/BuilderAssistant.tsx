import { useEffect, useRef, useState } from 'react';
import { Check, Eraser, LoaderCircle, Send, Sparkles } from 'lucide-react';
import { post } from '../api';
import { MessageContent } from './MessageContent';
import { Button } from './ui/Button';
import type { BuilderMessage, BuilderProposal, BuilderReply, ProviderInfo } from '../types';

const MODEL_KEY = 'builder-assistant-model';
interface ModelChoice { provider: string; model: string; effort: string }

export function readJson<T>(storage: () => Storage, key: string): T | null {
  try { return JSON.parse(storage().getItem(key) || 'null') as T | null; } catch { return null; }
}
export function writeJson(storage: () => Storage, key: string, value: unknown) {
  try { storage().setItem(key, JSON.stringify(value)); } catch { /* Optional storage. */ }
}
export function removeStored(key: string) {
  try { localStorage.removeItem(key); sessionStorage.removeItem(key); } catch { /* Optional storage. */ }
}
/** Planner chats live in localStorage so they survive reloads; older chats were kept in sessionStorage. */
function readChat(key: string): BuilderMessage[] {
  return readJson<BuilderMessage[]>(() => localStorage, key) || readJson<BuilderMessage[]>(() => sessionStorage, key) || [];
}
/** Carry a chat over to a new key, e.g. when a new workflow is created and gets its real name. */
export function moveChat(from: string, to: string) {
  const messages = readChat(from);
  if (messages.length) writeJson(() => localStorage, to, messages);
  removeStored(from);
}

/** Planning chat that runs a headless model and proposes a complete design to apply to the form. */
export function BuilderAssistant({ kind, storageKey, draft, editing, providers, suggestions, onApply, renderProposal, hasDraft = false, onClear }: {
  kind: 'profile' | 'workflow'; storageKey: string; draft: unknown; editing?: string; providers: ProviderInfo[];
  suggestions: string[]; onApply: (proposal: BuilderProposal) => Promise<void> | void;
  renderProposal: (proposal: BuilderProposal) => React.ReactNode;
  /** True when the form holds unsaved draft changes that Clear would discard. */
  hasDraft?: boolean; onClear?: () => void;
}) {
  const usable = providers.filter(item => item.available);
  const [choice, setChoice] = useState<ModelChoice>(() => {
    const saved = readJson<ModelChoice>(() => localStorage, MODEL_KEY);
    if (saved && usable.some(item => item.id === saved.provider)) return saved;
    const first = usable.find(item => item.id === 'claude') || usable[0] || providers[0];
    return { provider: first?.id || '', model: first?.models[0]?.id || '', effort: '' };
  });
  const [messages, setMessages] = useState<BuilderMessage[]>(() => readChat(storageKey));
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState<number | null>(null);
  const [applyError, setApplyError] = useState('');
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const provider = providers.find(item => item.id === choice.provider);

  useEffect(() => {
    if (messages.length) writeJson(() => localStorage, storageKey, messages);
    else removeStored(storageKey);
  }, [messages, storageKey]);
  useEffect(() => writeJson(() => localStorage, MODEL_KEY, choice), [choice]);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' }); }, [messages.length, busy]);

  async function ask(content: string) {
    const trimmed = content.trim();
    if (!trimmed || busy) return;
    const next: BuilderMessage[] = [...messages.filter(item => !item.error), { role: 'user', content: trimmed }];
    setMessages(next); setText(''); setBusy(true);
    try {
      const reply = await post<BuilderReply>('/api/builder/assistant', {
        kind, editing, draft, provider: choice.provider, model: choice.model || null, effort: choice.effort || null,
        messages: next.map(({ role, content: body }) => ({ role, content: body })),
      }, 300_000);
      setMessages(current => [...current, { role: 'assistant', content: reply.reply, proposal: reply.proposal, problems: reply.problems }]);
    } catch (reason) {
      setMessages(current => [...current, { role: 'assistant', content: reason instanceof Error ? reason.message : String(reason), error: true }]);
    } finally { setBusy(false); }
  }

  async function apply(index: number, proposal: BuilderProposal) {
    setApplying(index); setApplyError('');
    try {
      await onApply(proposal);
      setMessages(current => current.map((item, i) => i === index ? { ...item, applied: true } : item));
    } catch (reason) { setApplyError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setApplying(null); }
  }

  function clear() {
    if (hasDraft && !window.confirm('Clear the chat and discard the unsaved draft in the form?')) return;
    setMessages([]); setText(''); setApplyError('');
    onClear?.();
  }

  const lastProposal = messages.reduce((found, item, index) => item.proposal ? index : found, -1);

  return <section className="assistant" aria-label="Plan with an assistant">
    <header className="assistant-header">
      <div className="assistant-title"><Sparkles size={16} aria-hidden /><div><strong>Plan it together</strong>
        <small>Describe what you want. The assistant asks questions, proposes a design, and you apply it to the form.</small></div></div>
      <div className="assistant-model">
        <select aria-label="Assistant provider" value={choice.provider} onChange={event => {
          const next = providers.find(item => item.id === event.target.value);
          setChoice({ provider: event.target.value, model: next?.models[0]?.id || '', effort: '' });
        }}>{providers.map(item => <option key={item.id} value={item.id} disabled={!item.available}>{item.display_name}{item.available ? '' : ' (not installed)'}</option>)}</select>
        <select aria-label="Assistant model" value={choice.model} onChange={event => setChoice({ ...choice, model: event.target.value })}>
          <option value="">Default model</option>
          {provider?.models.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
        <select aria-label="Assistant effort" value={choice.effort} onChange={event => setChoice({ ...choice, effort: event.target.value })}>
          <option value="">Default effort</option>
          {provider?.capabilities.reasoning_effort_levels.map(level => <option key={level}>{level}</option>)}
        </select>
        {(messages.length > 0 || hasDraft) && <Button disabled={busy} onClick={clear} title={onClear ? 'Clear the chat and discard the unsaved draft' : 'Clear the chat'}><Eraser size={14} aria-hidden /> Clear</Button>}
      </div>
    </header>

    <div className="assistant-log" ref={log} aria-live="polite">
      {messages.length === 0 && <div className="assistant-empty">
        <p>Try one of these, or write your own:</p>
        <div className="assistant-suggestions">{suggestions.map(item => <button type="button" key={item} onClick={() => void ask(item)} disabled={busy || !usable.length}>{item}</button>)}</div>
      </div>}
      {messages.map((item, index) => <div key={index} className={`assistant-message is-${item.role}${item.error ? ' is-error' : ''}`}>
        {item.role === 'user' ? <p>{item.content}</p> : <MessageContent text={item.content} />}
        {item.proposal && <div className="proposal-card">
          <div className="proposal-head"><Sparkles size={14} aria-hidden /><strong>Proposed {kind === 'profile' ? 'agent' : 'workflow'}</strong>
            {index !== lastProposal && <small>Superseded by a newer proposal</small>}</div>
          {renderProposal(item.proposal)}
          {!!item.problems?.length && <ul className="proposal-problems">{item.problems.map((problem, i) => <li key={i}>{problem.path && <code>{problem.path}</code>} {problem.message}</li>)}</ul>}
          <div className="proposal-actions">
            {item.applied && <span className="proposal-applied"><Check size={14} aria-hidden /> Applied to the form. Review it, then save.</span>}
            <Button variant={item.applied ? undefined : 'primary'} disabled={applying !== null} onClick={() => void apply(index, item.proposal!)}>
              {applying === index ? <><LoaderCircle size={14} className="spin" aria-hidden /> Applying…</> : item.applied ? 'Apply again' : 'Apply to form'}</Button>
            {!item.applied && <Button disabled={busy} onClick={() => { setText('Change this: '); input.current?.focus(); }}>Ask for changes</Button>}
          </div>
          {applyError && applying === null && index === lastProposal && <p role="alert" className="error">{applyError}</p>}
        </div>}
      </div>)}
      {busy && <div className="assistant-message is-assistant is-thinking"><LoaderCircle size={14} className="spin" aria-hidden /> Thinking with {provider?.display_name || choice.provider}{choice.model ? ` · ${choice.model}` : ''}…</div>}
    </div>

    <form className="assistant-composer" onSubmit={event => { event.preventDefault(); void ask(text); }}>
      <textarea ref={input} aria-label="Message the assistant" rows={2} value={text} disabled={!usable.length}
        placeholder={usable.length ? (kind === 'profile' ? 'e.g. A careful reviewer for our Python API that blocks on missing tests' : 'e.g. Plan, implement, then review with a security pass') : 'Install the claude or codex CLI to use the assistant'}
        onChange={event => setText(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void ask(text); } }} />
      <Button type="submit" variant="primary" aria-label="Send" disabled={busy || !text.trim()}>{busy ? <LoaderCircle size={16} className="spin" /> : <Send size={16} />}</Button>
    </form>
  </section>;
}
