import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { Container, Search, Wrench, Eraser, ListCollapse, LoaderCircle, MessageSquare, Settings, X } from 'lucide-react';
import { useAssistant } from './AssistantProvider';
import { Chat } from '../components/Chat';
import { MessageContent } from '../components/MessageContent';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { Badge, statusVariant } from '../components/ui/Badge';
import { ChipRemovable } from '../components/ui/Chip';
import { EmptyState } from '../components/ui/EmptyState';
import { Notice } from '../components/ui/Notice';
import { Disclosure } from '../components/ui/Disclosure';
import { Textarea } from '../components/ui/primitives/textarea';
import { Sheet, SheetContent, SheetTitle } from '../components/ui/primitives/sheet';
import { Tooltip, TooltipContent, TooltipTrigger } from '../components/ui/primitives/tooltip';
import { useResource } from '../useResource';
import type { BuilderProposal, ProviderInfo } from '../types';
import { relativeTime } from '../relativeTime';
import { generalTarget, pageOffers, primaryMode, samePath } from './navigation';
import { useOrchWorkspace } from './OrchGeneralChat';
import { DevSetupProposal } from '../components/DevSetupProposal';
import type { DevSetupCardPayload, ModeSuggestion } from './types';
export function AssistantToggle() {
  const a = useAssistant();
  return <Tooltip><TooltipTrigger render={<Button aria-label="Assistant" aria-expanded={a.state.open} onClick={a.toggle} />}><MessageSquare size={16} aria-hidden /></TooltipTrigger><TooltipContent>Assistant (⌘J)</TooltipContent></Tooltip>;
}
export function AssistantPanel({ terminalOpen }: { terminalOpen: boolean }) {
  const a = useAssistant();
  const [wide, setWide] = useState(false);
  useEffect(() => { const query = matchMedia(`(min-width: ${terminalOpen ? 1680 : 1280}px)`); const sync = () => setWide(query.matches); sync(); query.addEventListener('change', sync); return () => query.removeEventListener('change', sync); }, [terminalOpen]);
  useEffect(() => { document.querySelector('.app-shell')?.classList.toggle('assistant-open', a.state.open && wide); return () => document.querySelector('.app-shell')?.classList.remove('assistant-open'); }, [a.state.open, wide]);
  if (!a.state.open) return null;
  if (wide) return <aside aria-label="Assistant" data-feedback-widget className="assistant-panel"><PanelBody /></aside>;
  return <Sheet open onOpenChange={open => { if (!open) a.close(); }}><SheetContent side="right" showCloseButton={false} className="assistant-sheet" data-feedback-widget initialFocus={() => document.querySelector<HTMLTextAreaElement>('.assistant-panel-body textarea')} finalFocus={() => a.opener.current?.isConnected ? a.opener.current : document.getElementById('page-content')}><SheetTitle className="sr-only">Assistant</SheetTitle><PanelBody /></SheetContent></Sheet>;
}
function PanelBody() {
  const a = useAssistant(); const location = useLocation();
  const providers = useResource<{ providers: ProviderInfo[] }>('/api/providers', 0);
  const initializedChoice = useRef(false);
  useEffect(() => {
    if (initializedChoice.current || !providers.data) return;
    initializedChoice.current = true;
    if (!providers.data.providers.some(p => p.id === a.choice.provider && p.available)) { const first = providers.data.providers.find(p => p.available && p.id === 'claude') || providers.data.providers.find(p => p.available); if (first) a.setChoice({ provider: first.id, model: '', effort: '' }); }
  }, [providers.data]);
  const [settings, setSettings] = useState(false);
  const [tab, setTab] = useState('chat');
  const [expanded, setExpanded] = useState(false);
  const [prefill, setPrefill] = useState({ text: '', nonce: 0, key: '' });
  const root = useRef<HTMLDivElement>(null);
  const key = a.activeKey; const session = key ? a.state.sessions[key] : undefined;
  const mode = key ? a.registry.current.get(key) || a.retained.current.get(key) : undefined;
  const currentMode = primaryMode(location.pathname, a.registry.current.values());
  const orch = useOrchWorkspace();
  const target = generalTarget(mode, orch);
  const generalMode = target.key ? a.registry.current.get(target.key) || a.retained.current.get(target.key) : undefined;
  const generalReason = target.reason || (!generalMode ? 'General chat is loading…' : undefined);
  const back = a.state.back;
  const backSession = back && samePath(back.path, location.pathname) && back.key !== key ? a.state.sessions[back.key] : undefined;
  const backMode = backSession ? a.registry.current.get(backSession.key) || a.retained.current.get(backSession.key) : undefined;
  const offers = pageOffers(location.pathname, a.registry.current.values(), key);
  const textSuggestions = mode?.suggestions?.filter((s): s is string => typeof s === 'string') || [];
  function offer(suggestion: ModeSuggestion) {
    const hasHistory = !!a.state.sessions[suggestion.open]?.messages.length;
    const opened = a.open(suggestion.open, { include: suggestion.include, ...(hasHistory ? {} : { prompt: suggestion.prompt }) });
    const nextMode = a.registry.current.get(suggestion.open) || a.retained.current.get(suggestion.open);
    const prompt = suggestion.prompt || nextMode?.autoStart;
    setPrefill(opened?.messages.length && prompt ? { text: prompt, nonce: Date.now(), key: suggestion.open } : { text: '', nonce: 0, key: '' });
  }
  function offerButton(suggestion: ModeSuggestion) {
    const Icon = suggestion.icon === 'docker' ? Container : suggestion.icon === 'fix' ? Wrench : Search;
    return <Button size="sm" className="assistant-suggestion" onClick={() => offer(suggestion)}><Icon size={14} aria-hidden />{suggestion.label}</Button>;
  }
  function generalButton(label: string) {
    return <><Button variant="ghost" aria-disabled={!!generalReason} aria-describedby={generalReason ? 'assistant-general-reason' : undefined} onClick={() => { if (!generalReason && target.key) a.openGeneral(target.key); }}>{label}</Button>{generalReason && <small id="assistant-general-reason">{generalReason}</small>}</>;
  }
  const busy = !!key && a.busy.includes(key);
  const provider = providers.data?.providers.find(p => p.id === a.choice.provider);
  const agentLabel = mode?.agentLabel || `${provider?.display_name || a.choice.provider} · ${!mode?.defaultModel && a.choice.model || 'Default model'} · ${!mode?.defaultModel && a.choice.effort || 'Default effort'}`;
  useEffect(() => { setTab('chat'); const frame = requestAnimationFrame(() => { (root.current?.querySelector<HTMLTextAreaElement>('.chat textarea') || root.current)?.focus(); }); return () => cancelAnimationFrame(frame); }, [key]);
  useEffect(() => { const log = root.current?.querySelector('.assistant-log'); log?.scrollTo({ top: log.scrollHeight }); }, [session?.messages.length, session?.cards.length, busy]);
  const pendingChipFocus = useRef<string | null>(null);
  const included = session?.context.filter(c => session.include.includes(c.id)) || [];
  const visible = expanded ? included : included.slice(0, 5);
  useEffect(() => {
    if (pendingChipFocus.current === null) return;
    const target = Array.from(root.current?.querySelectorAll<HTMLButtonElement>('[data-remove-for]') || []).find(button => button.dataset.removeFor === pendingChipFocus.current);
    (target || root.current?.querySelector<HTMLElement>('[role=tab][aria-selected=true]') || root.current?.querySelector('textarea') || root.current)?.focus();
    pendingChipFocus.current = null;
  }, [session?.include, expanded]);
  function selectTab(value: string) { setTab(value); if (key && value === 'findings') a.update(key, s => ({ ...s, unseen: false })); }
  return <div ref={root} tabIndex={-1} className="assistant-panel-body" onKeyDown={e => { if (e.key === 'Escape') { e.preventDefault(); a.close(); } }}>
    <header className="assistant-header"><div className="assistant-header-row"><h2 className="assistant-title">{mode?.title || session?.title || 'Assistant'}</h2><div className="assistant-header-actions">
      {key && session && <Tooltip><TooltipTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Compact chat" disabled={busy || !mode || !!mode.unavailableReason || session.messages.length < 2} onClick={() => void a.compact(key)} />}><ListCollapse size={16} aria-hidden /></TooltipTrigger><TooltipContent>Compact: replace the history with a summary</TooltipContent></Tooltip>}
      {key && session && <Tooltip><TooltipTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Clear chat" disabled={!session.messages.length && !session.cards.length && !session.findings} onClick={() => { if (window.confirm('Clear this chat, its action cards and findings?')) a.clear(key); }} />}><Eraser size={16} aria-hidden /></TooltipTrigger><TooltipContent>Clear chat</TooltipContent></Tooltip>}
      <Tooltip><TooltipTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Settings" aria-expanded={settings} onClick={() => setSettings(!settings)} />}><Settings size={16} aria-hidden /></TooltipTrigger><TooltipContent>Settings</TooltipContent></Tooltip>
      <Tooltip><TooltipTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Close assistant" onClick={a.close} />}><X size={16} aria-hidden /></TooltipTrigger><TooltipContent>Close assistant (⌘J)</TooltipContent></Tooltip></div></div>
      {session && <Tooltip><TooltipTrigger render={<Button variant="ghost" size="sm" className="chip assistant-agent" aria-expanded={settings} aria-label={`Agent: ${agentLabel}. Change in settings`} onClick={() => setSettings(s => !s)} />}><span className="assistant-chip-label">{agentLabel}</span></TooltipTrigger><TooltipContent>{agentLabel}</TooltipContent></Tooltip>}
    </header>
    {session && <div className="assistant-origin">
      {!samePath(session.origin.path, location.pathname) && <Link to={session.origin.path}>From {session.origin.label}</Link>}
      {mode?.general && backSession && <Button variant="ghost" onClick={() => a.open(backSession.key)}>Back to {backMode?.title || backSession.title}</Button>}
      {currentMode && currentMode.key !== key && currentMode.key !== target.key && currentMode.key !== backSession?.key && <Button variant="ghost" onClick={() => a.open(currentMode.key)}>New chat here</Button>}
      {mode && !mode.general && generalButton('General chat')}
    </div>}
    {settings && <div className="assistant-settings"><Disclosure title="Assistant settings" defaultOpen>
      {providers.error && <Notice tone="danger">{providers.error}</Notice>}
      <select disabled={!!mode?.agentLabel} aria-label="Assistant provider" value={a.choice.provider} onChange={e => a.setChoice({ provider: e.target.value, model: '', effort: '' })}>{providers.data?.providers.map(p => <option key={p.id} value={p.id} disabled={!p.available}>{p.display_name}{p.available ? '' : ' (not installed)'}</option>)}</select>
      <select disabled={!!mode?.defaultModel || !!mode?.agentLabel} aria-label="Assistant model" value={mode?.defaultModel ? '' : a.choice.model} onChange={e => a.setChoice({ ...a.choice, model: e.target.value })}><option value="">Default model</option>{provider?.models.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}</select>
      <select disabled={!!mode?.defaultModel || !!mode?.agentLabel} aria-label="Assistant effort" value={mode?.defaultModel ? '' : a.choice.effort} onChange={e => a.setChoice({ ...a.choice, effort: e.target.value })}><option value="">Default effort</option>{provider?.capabilities.reasoning_effort_levels.map(level => <option key={level}>{level}</option>)}</select>
      {(mode?.agentLabel || mode?.defaultModel) && <small>{mode.agentLabel ? "Docker setup uses the infrastructure agent's role settings." : 'General chat uses the provider defaults.'}</small>}
    </Disclosure></div>}
    {!session || !key ? <EmptyState title="No page assistant here."><p>Start a general chat in the Orch Main checkout.</p><div className="assistant-origin">{generalButton('Start general chat')}</div></EmptyState> : <>
      <div className="assistant-context" role="group" aria-labelledby="assistant-context-label"><span id="assistant-context-label" className="assistant-context-label">Context</span><ul className="assistant-chips">
        {visible.map((c, index) => <ChipRemovable key={c.id} id={c.id} label={c.label} prefix={c.prefix} value={c.value} mono={c.mono} detail={c.title} onRemove={() => {
          pendingChipFocus.current = visible[index + 1]?.id || visible[index - 1]?.id || '';
          a.update(key, s => ({ ...s, include: s.include.filter(id => id !== c.id) }));
        }} />)}
        {!expanded && included.length > 5 && <li><Button variant="ghost" size="sm" className="chip chip-more" aria-label={`Show ${included.length - 5} more context items`} onClick={() => { pendingChipFocus.current = included[5].id; setExpanded(true); }}>+{included.length - 5}</Button></li>}
      </ul></div>
      {session.findingsEnabled && <div className="assistant-tabs" role="tablist" aria-label="Assistant views">{['chat', 'findings'].map(value => <button key={value} id={`assistant-tab-${value}`} role="tab" type="button" aria-selected={tab === value} tabIndex={tab === value ? 0 : -1} aria-controls="assistant-tabpanel" onClick={() => selectTab(value)} onKeyDown={e => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) { e.preventDefault(); const next = e.key === 'Home' ? 'chat' : e.key === 'End' ? 'findings' : value === 'chat' ? 'findings' : 'chat'; selectTab(next); document.getElementById(`assistant-tab-${next}`)?.focus(); } }}>{value === 'chat' ? 'Chat' : <>Findings{session.unseen && <><span className="assistant-unread-dot" aria-hidden /><span className="assistant-tab-note">Updated</span></>}</>}</button>)}</div>}
      <div id="assistant-tabpanel" role={session.findingsEnabled ? 'tabpanel' : undefined} aria-labelledby={session.findingsEnabled ? `assistant-tab-${tab}` : undefined} className="assistant-view">
      {tab === 'findings' ? <><Textarea aria-label="Findings" maxLength={12000} readOnly={busy} value={session.findings} placeholder="Findings appear here as we confirm them." onChange={e => a.update(key, s => ({ ...s, findings: e.target.value, findingsUpdatedAt: new Date().toISOString() }))} />{session.findingsUpdatedAt && <small>Updated {relativeTime(session.findingsUpdatedAt)}</small>}</> : <>
        <div className="assistant-log">
          {!session.messages.length && (!!offers.length || !!textSuggestions.length) && <ul className="assistant-suggestion-list">{offers.map(s => <li key={s.open}>{offerButton(s)}</li>)}{textSuggestions.map(text => <li key={text}><Button size="sm" className="assistant-suggestion" disabled={!!mode?.unavailableReason} onClick={() => void a.send(key, text)}>{text}</Button></li>)}</ul>}
          {session.messages.map(message => <div key={message.id}><div className={`assistant-message is-${message.role}`}>{message.role === 'assistant' ? <MessageContent text={message.content} /> : <p>{message.content}</p>}</div>
            {session.cards.filter(c => c.afterMessageId === message.id).map(card => {
              const collapsed = ['superseded', 'skipped'].includes(card.status);
              const payload = card.payload as { proposal?: BuilderProposal; problems?: { path: string; message: string }[]; prompt?: string; workspace_id?: string; settings?: { base_branch?: string } };
              return <Card key={card.id} className={`assistant-action${card.status === 'waiting' ? ' is-waiting' : ''}`}><div className="assistant-action-head"><strong className="assistant-action-title">{card.title}</strong><Badge variant={statusVariant(card.status === 'finished' ? 'done' : card.status)}>{card.status === 'waiting' ? 'Waiting for your approval' : card.status === 'superseded' ? 'Superseded by a newer proposal' : card.status}</Badge></div>
                {!collapsed && <><p>{card.effect}</p>{card.kind === 'apply-proposal' && payload.proposal && mode?.renderPreview?.(payload.proposal)}{card.kind === 'apply-proposal' && payload.problems?.map((p, i) => <p key={i}>{p.path} {p.message}</p>)}{card.kind === 'apply-dev-setup' && <DevSetupProposal {...card.payload as DevSetupCardPayload} />}
                {card.kind === 'start-task' && <><p>Repository workspace: <code>{payload.workspace_id}</code> · Branch: <code>{payload.settings?.base_branch || 'automatic isolation'}</code> · Workflow: <code>small-change</code></p><pre>{payload.prompt}</pre></>}
                {card.result && <p>{card.result.text} {card.result.href && <Link to={card.result.href}>{card.result.linkLabel}</Link>}</p>}
                {card.kind === 'apply-dev-setup' && card.status === 'finished' && mode?.openEditor && <Button onClick={mode.openEditor}>Open in editor</Button>}
                {card.error && <Notice tone="danger">{card.error}</Notice>}
                {['waiting', 'failed', 'running'].includes(card.status) && <div className="proposal-actions">{card.kind === 'apply-dev-setup' && !!payload.problems?.length ? <span>Fix the problems above before applying. Ask the agent to correct them.</span> : card.kind !== 'start-task' && !a.registry.current.get(key)?.pageActions?.[card.kind] ? <Link to={session.origin.path}>Open {session.origin.label} to apply</Link> : <Button variant="primary" disabled={card.status === 'running'} onClick={() => void a.execute(key, card)}>{card.status === 'running' ? card.kind === 'start-task' ? 'Starting…' : 'Applying…' : card.status === 'failed' ? 'Retry' : card.primary}</Button>}
                {card.status !== 'running' && <Button variant="ghost" onClick={() => a.update(key, s => ({ ...s, cards: s.cards.map(c => c.id === card.id ? { ...c, status: 'skipped' } : c) }))}>Skip</Button>}
                {card.status === 'failed' && <Button variant="ghost" onClick={() => setPrefill({ text: 'Change this: ', nonce: Date.now(), key })}>Ask agent to adjust</Button>}</div>}</>}
              </Card>;
            })}</div>)}
          {busy && <p className="assistant-thinking"><LoaderCircle size={14} className="spin" aria-hidden /> Thinking with {agentLabel}…</p>}
        </div>
      </>}
      </div>
      <div className="assistant-bottom">
        {!!session.messages.length && !!offers.length && <div className="assistant-offers" role="group" aria-label="Suggested actions">{offers.map(s => <span key={s.open}>{offerButton(s)}</span>)}</div>}
        {tab !== 'findings' && <>
        {session.error && <Notice tone="danger" action={<><Button disabled={busy || !mode || !!mode.unavailableReason} onClick={() => void a.send(key)}>Resend</Button><Button onClick={() => setSettings(true)}>Change model</Button></>}>The assistant stopped: {session.error}.</Notice>}
        {mode?.unavailableReason && <Notice>{mode.unavailableReason}</Notice>}
        {!mode && <Notice>Open the origin page to continue this chat.</Notice>}
        </>}
      {!!session.findings.trim() && mode?.final && <div className="assistant-final"><Button onClick={() => { const card = mode.final!.card(session); a.update(key, s => ({ ...s, cards: [...s.cards.map(c => c.kind === card.kind && c.status === 'waiting' ? { ...c, status: 'superseded' as const } : c), card] })); setTab('chat'); }}>{mode.final.label}</Button></div>}
        {tab !== 'findings' && <Chat key={`${key}:${session.clearVersion || 0}`} draftKey={`assistant-draft:${key}`} hideTranscript enterToSend footerStart={<small className="assistant-kbd-hint"><kbd className="kbd">⌘J</kbd> to close</small>} prefill={prefill.nonce && prefill.key === key ? prefill : undefined} messages={[]} label="Message the assistant" rows={2} placeholder={mode?.placeholder || 'Ask about this task or describe what you want'} emptyError="Type a message first." loading={busy} disabled={!mode || !!mode.unavailableReason} onSubmit={async text => { await a.send(key, text); }} />}
        <small className="assistant-footnote">{mode?.footnote || 'Chats and Findings are saved in this browser. Context uses saved API data. Files change only through approved tasks.'}</small>
      </div>
    </>}
    <div role="status" aria-live="polite" className="sr-only">{a.announcement} {session?.cards.filter(c => c.status === 'waiting').map(c => `Action waiting for your approval: ${c.title}.`).join(' ')}</div>
  </div>;
}
