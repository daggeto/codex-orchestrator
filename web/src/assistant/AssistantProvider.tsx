import { createContext, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode, MutableRefObject } from 'react';
import type { BuilderMessage, BuilderProposal, DevSetupMessage } from '../types';
import type { ActionCard, AgentTurn, AssistantMode, AssistantSession, DevSetupCardPayload, ModelChoice } from './types';
import { prune, readJson, reconcile, removeStored, STORAGE_KEY, writeJson } from './storage';
import { request } from './agents';
import { useLocation } from 'react-router';
import { pageSessionKey, panelOnPage, samePath } from './navigation';
interface State { back?: { key: string; path: string } | null; open: boolean; activeKey: string | null; sessions: Record<string, AssistantSession> }
interface API {
  state: State; activeKey: string | null; registry: MutableRefObject<Map<string, AssistantMode>>; retained: MutableRefObject<Map<string, AssistantMode>>; opener: MutableRefObject<HTMLElement | null>;
  register(mode: AssistantMode): () => void; open(key?: string, options?: { include?: string[]; prompt?: string }): AssistantSession | undefined; openGeneral(key: string): void; close(): void; toggle(): void;
  renameSession(from: string, to: string): void; removeSession(key: string): void;
  update(key: string, fn: (s: AssistantSession) => AssistantSession): void;
  send(key: string, text?: string): Promise<void>; compact(key: string): Promise<void>; execute(key: string, card: ActionCard): Promise<void>; clear(key: string): void;
  busy: string[]; choice: ModelChoice; setChoice(choice: ModelChoice): void; announcement: string;
}
const COMPACT_PROMPT = 'Summarize our conversation so far so it can replace the full history. Keep decisions, confirmed facts, open questions, and anything still waiting on me. Write it as a short Markdown summary only, with no proposal and no new findings.';
const Context = createContext<API | null>(null);
export function useAssistant() { const value = useContext(Context); if (!value) throw new Error('AssistantProvider is required'); return value; }
export function AssistantProvider({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const previousPath = useRef(pathname);
  const [state, setState] = useState<State>(() => {
    const saved = readJson<State>(() => localStorage, STORAGE_KEY);
    try { return saved ? { ...saved, sessions: prune(Object.fromEntries(Object.entries(saved.sessions).map(([k, s]) => [k, reconcile(s)]))) } : { open: false, activeKey: null, sessions: {} }; }
    catch { return { open: false, activeKey: null, sessions: {} }; }
  });
  const turnTargets = useRef(new Map<AbortController, string>());
  const current = useRef(state);
  const registry = useRef(new Map<string, AssistantMode>());
  const retained = useRef(new Map<string, AssistantMode>());
  const opener = useRef<HTMLElement | null>(null);
  const flights = useRef(new Map<string, AbortController>());
  const locks = useRef(new Set<string>());
  const [busy, setBusy] = useState<string[]>([]);
  const [announcement, announce] = useState({ key: '', text: '' });
  const [choice, setChoice] = useState<ModelChoice>(() => readJson<ModelChoice>(() => localStorage, 'builder-assistant-model') || { provider: 'claude', model: '', effort: '' });
  function change(fn: (s: State) => State) { const next = fn(current.current); current.current = next; setState(next); writeJson(() => localStorage, STORAGE_KEY, { ...next, sessions: prune(next.sessions) }); }
  function update(key: string, fn: (s: AssistantSession) => AssistantSession) { change(s => s.sessions[key] ? { ...s, sessions: { ...s.sessions, [key]: { ...fn(s.sessions[key]), updatedAt: Date.now() } } } : s); }
  useEffect(() => writeJson(() => localStorage, 'builder-assistant-model', choice), [choice]);
  useEffect(() => {
    const navigated = previousPath.current !== pathname;
    previousPath.current = pathname;
    if (current.current.open && (navigated || !panelOnPage(pathname, current.current.activeKey, current.current.sessions))) {
      // Do not abort turns or restore focus to the page we just left.
      change(s => ({ ...s, open: false }));
    }
  }, [pathname]);
  async function send(key: string, text?: string) {
    const mode = registry.current.get(key) || retained.current.get(key);
    const session = current.current.sessions[key];
    if (!mode || mode.unavailableReason || !session || flights.current.has(key)) return;
    const messages = text ? [...session.messages, { id: crypto.randomUUID(), role: 'user' as const, content: text }] : session.messages;
    if (messages.at(-1)?.role !== 'user') return;
    const turnId = crypto.randomUUID();
    update(key, s => ({ ...s, messages: messages.slice(-100), error: undefined, pendingTurn: mode.agent.resume ? turnId : undefined }));
    await runTurn(key, signal => mode.agent.send({ messages, include: session.include, findings: session.findings, choice: mode.defaultModel ? { ...choice, model: '', effort: '' } : choice, turnId }, signal));
  }
  /** Reattach to a turn the server kept running while the page reloaded. */
  function resume(key: string) {
    const mode = registry.current.get(key) || retained.current.get(key);
    const turnId = current.current.sessions[key]?.pendingTurn;
    if (!turnId || !mode?.agent.resume || flights.current.has(key)) return;
    void runTurn(key, signal => mode.agent.resume!(turnId, signal));
  }
  async function runTurn(key: string, start: (signal: AbortSignal) => Promise<AgentTurn>) {
    const controller = new AbortController(); turnTargets.current.set(controller, key); flights.current.set(key, controller); setBusy([...flights.current.keys()]);
    const target = () => turnTargets.current.get(controller) || key;
    try {
      const turn = await start(controller.signal);
      if (flights.current.get(target()) !== controller) return;
      const id = crypto.randomUUID();
      update(target(), s => ({ ...s, pendingTurn: undefined, messages: [...s.messages, { id, role: 'assistant' as const, content: turn.reply }].slice(-100),
        cards: [...s.cards.map(c => c.status === 'waiting' && turn.cards?.some(n => n.kind === c.kind) ? { ...c, status: 'superseded' as const } : c), ...(turn.cards || []).map(c => ({ ...c, payload: structuredClone(c.payload), afterMessageId: id }))],
        ...(turn.findings != null ? { findings: turn.findings, findingsUpdatedAt: new Date().toISOString(), unseen: true } : {}) }));
      announce({ key: target(), text: `${turn.reply}${turn.cards?.length ? ' Action waiting for your approval.' : ''}` });
    } catch (reason) { if (flights.current.get(target()) === controller) update(target(), s => ({ ...s, pendingTurn: undefined, error: reason instanceof Error ? reason.message : String(reason) })); }
    finally { if (flights.current.get(target()) === controller) { flights.current.delete(target()); setBusy([...flights.current.keys()]); } turnTargets.current.delete(controller); }
  }
  /** Replace the transcript with an agent-written summary so later turns send less history. Waiting cards and findings stay. */
  async function compact(key: string) {
    const mode = registry.current.get(key) || retained.current.get(key);
    const session = current.current.sessions[key];
    if (!mode || mode.unavailableReason || !session || flights.current.has(key) || session.messages.length < 2) return;
    const controller = new AbortController(); turnTargets.current.set(controller, key); flights.current.set(key, controller); setBusy([...flights.current.keys()]);
    const target = () => turnTargets.current.get(controller) || key;
    try {
      const turn = await mode.agent.send({ messages: [...session.messages, { id: crypto.randomUUID(), role: 'user', content: COMPACT_PROMPT }], include: session.include, findings: session.findings, choice: mode.defaultModel ? { ...choice, model: '', effort: '' } : choice, turnId: crypto.randomUUID() }, controller.signal);
      if (flights.current.get(target()) !== controller) return;
      const id = crypto.randomUUID();
      update(target(), s => ({ ...s, error: undefined, messages: [{ id, role: 'assistant', content: `**Earlier conversation (compacted)**\n\n${turn.reply}` }],
        cards: s.cards.filter(c => ['waiting', 'failed'].includes(c.status)).map(c => ({ ...c, afterMessageId: id })) }));
      announce({ key: target(), text: 'Conversation compacted.' });
    } catch (reason) { if (flights.current.get(target()) === controller) update(target(), s => ({ ...s, error: `compacting failed: ${reason instanceof Error ? reason.message : String(reason)}` })); }
    finally { if (flights.current.get(target()) === controller) { flights.current.delete(target()); setBusy([...flights.current.keys()]); } turnTargets.current.delete(controller); }
  }
  function open(key?: string, options?: { include?: string[]; prompt?: string }) {
    if (!current.current.open || (document.activeElement instanceof HTMLElement && !document.activeElement.closest('.assistant-panel-body'))) opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    key ||= pageSessionKey(pathname, current.current.activeKey, current.current.sessions, registry.current.values());
    const mode = key ? registry.current.get(key) || retained.current.get(key) : undefined;
    if (key && mode && !current.current.sessions[key]) {
      const legacyKey = `builder-chat:${key}`;
      const legacyRaw = /^(workflow|profile):/.test(key) ? readJson<BuilderMessage[]>(() => localStorage, legacyKey) || readJson<BuilderMessage[]>(() => sessionStorage, legacyKey) || [] : [];
      const legacy = Array.isArray(legacyRaw) ? legacyRaw : [];
      const imported = legacy.filter(m => !m.error).map(m => ({ id: crypto.randomUUID(), role: m.role, content: m.content }));
      const lastProposal = legacy.reduce((last, m, i) => m.proposal ? i : last, -1);
      const importedCards: ActionCard[] = [];
      let messageIndex = 0;
      legacy.forEach((m, i) => { if (m.error) return; const message = imported[messageIndex++]; if (m.proposal) importedCards.push({ id: crypto.randomUUID(), kind: 'apply-proposal', title: 'Imported proposal', effect: 'Updates the form. Review it before saving.', primary: 'Apply to form', afterMessageId: message.id, status: m.applied ? 'finished' : i === lastProposal ? 'waiting' : 'superseded', payload: { proposal: m.proposal, problems: m.problems }, ...(m.applied ? { result: { text: 'Applied to the form. Review it, then save.' } } : {}) }); });
      const session: AssistantSession = { key, title: mode.title, origin: mode.origin, context: mode.context, include: mode.context.map(c => c.id), messages: imported.slice(-100), cards: importedCards, findings: '', findingsEnabled: mode.findings, updatedAt: Date.now() };
      if (key.startsWith('dev-setup:')) {
        const raw = readJson<DevSetupMessage[]>(() => localStorage, key);
        const legacyDocker = Array.isArray(raw) ? raw.filter(m => !m.error) : [];
        session.messages = legacyDocker.map(m => ({ id: crypto.randomUUID(), role: m.role, content: m.content }));
        const last = legacyDocker.reduce((found, m, i) => m.files?.length ? i : found, -1);
        session.cards = legacyDocker.flatMap((m, i): ActionCard[] => m.files?.length ? [{
          id: crypto.randomUUID(), kind: 'apply-dev-setup', title: 'Proposed Docker setup', effect: `${m.files.length} file(s) in .orch/dev. Nothing is written until you apply.`, primary: 'Apply to checkout', afterMessageId: session.messages[i].id,
          status: m.applied ? 'finished' : i === last && !m.problems?.length ? 'waiting' : 'superseded',
          payload: { files: m.files, problems: m.problems || [], warnings: m.warnings || [] },
          ...(m.applied ? { result: { text: 'Applied. Start the test instance to try it.' } } : {}),
        }] : []);
        session.messages = session.messages.slice(-100);
      }
      change(s => ({ ...s, sessions: { ...s.sessions, [key!]: session } }));
      removeStored(legacyKey);
      if (key.startsWith('dev-setup:')) removeStored(key);
    }
    if (key && mode) update(key, session => ({ ...session,
      ...(options?.include ? { context: mode.context, include: options.include.filter(id => mode.context.some(c => c.id === id)) } : {}),
      ...(!samePath(session.origin.path, pathname) ? { pages: [...(session.pages || []).filter(p => !samePath(p, pathname)), pathname].slice(-10) } : {}),
    }));
    if (current.current.open && current.current.activeKey !== key && mode) announce({ key: key!, text: `Switched to ${mode.title}.` });
    change(s => ({ ...s, open: true, activeKey: key || null }));
    const opened = key ? current.current.sessions[key] : undefined;
    const start = options?.prompt ?? mode?.autoStart;
    if (key && start && !opened?.messages.length) void send(key, start);
    return opened;
  }
  function openGeneral(key: string) {
    const activeKey = current.current.activeKey;
    const mode = activeKey ? registry.current.get(activeKey) || retained.current.get(activeKey) : undefined;
    if (activeKey && mode && !mode.general) change(s => ({ ...s, back: { key: activeKey, path: pathname } }));
    open(key);
  }
  function close() { change(s => ({ ...s, open: false })); const target = opener.current; (target?.isConnected ? target : document.getElementById('page-content'))?.focus(); }
  function toggle() { if (current.current.open) close(); else open(); }
  const controls = useRef({ toggle }); controls.current = { toggle };
  useEffect(() => { const listener = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && !e.repeat && e.key.toLowerCase() === 'j') { e.preventDefault(); e.stopPropagation(); controls.current.toggle(); } }; window.addEventListener('keydown', listener, true); return () => window.removeEventListener('keydown', listener, true); }, []);
  async function execute(key: string, proposed: ActionCard) {
    const card = current.current.sessions[key]?.cards.find(c => c.id === proposed.id);
    if (!card || !['waiting', 'failed'].includes(card.status) || locks.current.has(card.id)) return;
    const actions = registry.current.get(key)?.pageActions;
    if (card.kind !== 'start-task' && !actions?.[card.kind]) return;
    locks.current.add(card.id);
    const patch = (value: Partial<ActionCard>) => update(Object.values(current.current.sessions).find(s => s.cards.some(c => c.id === card.id))?.key || key, s => ({ ...s, cards: s.cards.map(c => c.id === card.id ? { ...c, ...value } : c) }));
    patch({ status: 'running', error: undefined });
    try {
      if (card.kind === 'start-task') {
        const result = await request<{ task_id: string }>('/api/tasks', { ...(card.payload as object), idempotency_key: card.idempotencyKey }, new AbortController().signal);
        patch({ status: 'finished', result: { text: 'Task started.', href: `/tasks/${encodeURIComponent(result.task_id)}`, linkLabel: `View Task #${result.task_id.slice(-6)}` } });
      } else if (card.kind === 'apply-dev-setup') {
        const result = await actions!['apply-dev-setup']!(card.payload as DevSetupCardPayload);
        patch(result === false ? { status: 'waiting' } : { status: 'finished', result });
      } else {
        await actions!['apply-proposal']!((card.payload as { proposal: BuilderProposal }).proposal);
        patch({ status: 'finished', result: { text: 'Applied to the form. Review it, then save.' } });
      }
    } catch (reason) { patch({ status: 'failed', error: reason instanceof Error ? reason.message : String(reason) }); }
    finally { locks.current.delete(card.id); }
  }
  const visibleState = panelOnPage(pathname, state.activeKey, state.sessions) ? state : { ...state, open: false };
  const value: API = { state: visibleState, activeKey: state.activeKey, registry, retained, opener, busy, choice, setChoice, announcement: visibleState.open && announcement.key === state.activeKey ? announcement.text : '', update, open, openGeneral, close, toggle, send, compact, execute,
    register(mode) { registry.current.set(mode.key, mode); retained.current.set(mode.key, mode); resume(mode.key); setState(s => ({ ...s })); return () => { registry.current.delete(mode.key); setState(s => ({ ...s })); }; },
    renameSession(from, to) { const flight = flights.current.get(from); if (flight) { flights.current.delete(from); flights.current.set(to, flight); turnTargets.current.set(flight, to); setBusy([...flights.current.keys()]); } change(s => { const old = s.sessions[from]; if (!old) return s; const sessions = { ...s.sessions, [to]: { ...old, key: to, origin: { ...old.origin, path: old.origin.path.replace(/\/new$/, `/${to.split(':').slice(1).join(':')}`) } } }; delete sessions[from]; return { ...s, sessions, activeKey: s.activeKey === from ? to : s.activeKey }; }); },
    removeSession(key) { flights.current.get(key)?.abort(); flights.current.delete(key); setBusy([...flights.current.keys()]); change(s => { const sessions = { ...s.sessions }; delete sessions[key]; return { ...s, sessions, activeKey: s.activeKey === key ? null : s.activeKey }; }); },
    clear(key) { const mode = registry.current.get(key) || retained.current.get(key); if (mode?.beforeClear && !mode.beforeClear()) return; flights.current.get(key)?.abort(); flights.current.delete(key); setBusy([...flights.current.keys()]); removeStored(`assistant-draft:${key}`); update(key, s => ({ ...s, clearVersion: (s.clearVersion || 0) + 1, messages: [], cards: [], findings: '', error: undefined, pendingTurn: undefined, unseen: false })); mode?.onClear?.(); }
  };
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
