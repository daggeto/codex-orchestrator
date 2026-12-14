import { NativeSelect } from './ui/primitives/native-select';
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { reduceConversation } from '../conversation';
import { ActivityGroup } from './ActivityGroup';
import { Button } from './ui/Button';
import { get } from '../api';
import { useLiveFeed, usePageVisible, useTopicChange } from '../liveData';
import type { Attachment, DurableEvent, OwnedAgent } from '../types';
import { ResourceState } from './ui/ResourceState';
import { AttachmentList } from './AttachmentList';
import { MessageContent } from './MessageContent';

/** Conversation entries rendered at a time; earlier ones load on request. */
const PAGE = 60;

export function AgentHistory({ agentId, taskId, attachments = [], label = 'Agent' }: { agentId: string; taskId?: string; attachments?: Attachment[]; label?: string }) {
  const [events, setEvents] = useState<DurableEvent[]>([]);
  const [failure, setFailure] = useState('');
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);
  const [unread, setUnread] = useState(false);
  const transcript = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const live = useLiveFeed();
  const visible = usePageVisible();
  // Fetch new events when this agent's transcript changes; poll slowly as a fallback.
  const poke = useRef<() => void>(() => {});
  useTopicChange([`agent:${agentId}`], () => poke.current());
  const pace = useRef({ live, visible }); pace.current = { live, visible };
  useEffect(() => { if (visible) poke.current(); }, [visible, live]);
  const [shown, setShown] = useState(PAGE);
  const restore = useRef<number | null>(null);
  useEffect(() => {
    if (following.current) transcript.current?.scrollTo({ top: transcript.current.scrollHeight });
    else setUnread(true);
  }, [events]);
  useEffect(() => {
    setEvents([]); setFailure(''); setLoading(true); setUnread(false); setShown(PAGE); following.current = true;
    let cursor = 0;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let running = false;
    let again = false;
    function schedule(delay: number) {
      clearTimeout(timer);
      // Hidden tabs wait for the visibility change to poke them.
      if (pace.current.visible) timer = setTimeout(refresh, delay);
    }
    async function refresh() {
      if (running) { again = true; return; }
      running = true; clearTimeout(timer);
      try {
        setUpdating(true);
        const result = await get<{ events: DurableEvent[]; next_cursor: number }>(`/api/agents/${agentId}/events?after=${cursor}&limit=500${taskId ? `&task_id=${encodeURIComponent(taskId)}` : ''}`, controller.signal);
        if (controller.signal.aborted) return;
        cursor = result.next_cursor;
        if (result.events.length) setEvents(previous => { const ids = new Set(previous.map(e => e.id)); return [...previous, ...result.events.filter(e => !ids.has(e.id))]; }); setFailure(''); setLoading(false); setUpdating(false);
        schedule(result.events.length === 500 || again ? 0 : pace.current.live ? 30_000 : 2000);
      } catch (reason) {
        if (!controller.signal.aborted) { setFailure(String(reason)); setLoading(false); setUpdating(false); schedule(3000); }
      } finally { running = false; again = false; }
    }
    poke.current = () => { if (!controller.signal.aborted) void refresh(); };
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); poke.current = () => {}; };
  }, [agentId, taskId]);
  const messages = useMemo(() => reduceConversation(events), [events]);
  // Long histories render the latest entries; earlier ones load on request.
  const hidden = Math.max(0, messages.length - shown);
  const visibleMessages = hidden ? messages.slice(hidden) : messages;
  function showEarlier() {
    const node = transcript.current;
    restore.current = node ? node.scrollHeight - node.scrollTop : null;
    following.current = false;
    setShown(value => value + PAGE);
  }
  useLayoutEffect(() => {
    const node = transcript.current;
    if (node && restore.current !== null) { node.scrollTop = node.scrollHeight - restore.current; restore.current = null; }
  }, [shown]);
  return <><div ref={transcript} className="chat-transcript conversation-scroll" aria-label="Persisted conversation" role="region" tabIndex={0} onScroll={event => {
    const node = event.currentTarget;
    following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
    if (following.current) setUnread(false);
  }}>
    {hidden > 0 && <Button variant="ghost" onClick={showEarlier}>Show {Math.min(PAGE, hidden)} earlier {hidden === 1 ? 'entry' : 'entries'} ({hidden} hidden)</Button>}
    {visibleMessages.map(message => message.kind === 'activity' ? <ActivityGroup key={message.key} events={message.events} /> :
      <article key={message.key} className={`chat-message ${message.kind}`}><strong>{message.kind === 'user' ? 'You' : message.kind === 'assistant' ? label : 'Error'}</strong><MessageContent text={message.text} />{taskId && message.attachmentIds?.length ? <AttachmentList taskId={taskId} attachments={attachments.filter(file => message.attachmentIds?.includes(file.attachment_id))} /> : null}{message.kind === 'error' && <details><summary>Failure details</summary><pre>{JSON.stringify(message.events[0].payload, null, 2)}</pre></details>}</article>)}
    {loading && <ResourceState>Loading conversation…</ResourceState>}
    {!loading && !failure && !events.length && <ResourceState>No recorded messages yet.</ResourceState>}
  </div>
    {unread && <Button onClick={() => { following.current = true; transcript.current?.scrollTo({ top: transcript.current.scrollHeight }); setUnread(false); }}>New messages ↓</Button>}
    {failure ? <p className="error" role="alert">Updates failed: {failure}. {events.length ? 'Showing recorded history. Retrying…' : 'Retrying…'}</p> : <small className="conversation-updating">{updating ? 'Updating…' : 'History up to date'}</small>}
  </>;

}
// Compatibility for the old Home view: history is durable and read-only here.
export function AgentConversation({ cwd: _cwd }: { cwd: string }) {
  const [agents, setAgents] = useState<OwnedAgent[]>([]);
  const [selected, setSelected] = useState('');
  useEffect(() => { const controller = new AbortController(); void get<{ agents: OwnedAgent[] }>('/api/agents', controller.signal).then(result => setAgents(result.agents)).catch(() => {}); return () => controller.abort(); }, []);
  return <><label>Agent history<NativeSelect value={selected} onChange={event => setSelected(event.target.value)}><option value="">Select agent</option>{agents.map(agent => <option key={agent.agent_id} value={agent.agent_id}>{agent.role}</option>)}</NativeSelect></label>{selected && <AgentHistory key={selected} agentId={selected} />}</>;
}
