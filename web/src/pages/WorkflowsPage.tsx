import { fixedWorkflowProposal } from '../fixedWorkflowProposal';
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { ArrowRight, Bot, Camera, Eye, LoaderCircle, MessageSquareText, Palette, Plus, Save, Sparkles, Trash2, UserRound, Workflow as WorkflowIcon } from 'lucide-react';
import { ApiError, get, post, send } from '../api';
import { useResource } from '../useResource';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Disclosure } from '../components/ui/Disclosure';
import { PageHeader } from '../components/ui/PageHeader';
import { NativeSelect } from '../components/ui/primitives/native-select';
import { readJson, removeStored, writeJson } from '../assistant/storage';
import { useBuilderMode } from '../assistant/useBuilderMode';
import { useAssistant } from '../assistant/AssistantProvider';
import { FallbackFields, describeFallback, initialFallback, profileFallback } from '../components/FallbackFields';
import type { AgentProfile, BuilderProposal, FallbackConfig, GraphDefinition, GraphEdge, GraphNode, GraphProblem, NodePreview, ProviderInfo, StoredWorkflow, SystemWorkflow, WorkflowMeta } from '../types';

const statusLabels: Record<string, string> = { done: 'done', approved: 'approved', changes_requested: 'changes requested', blocked: 'blocked', needs_input: 'needs input', escalate: 'escalate' };
const relationVerb: Record<GraphEdge['relation'], string> = { handoff: 'hands off', review: 'reviewed by', consult: 'consults' };
// While typing, keep a trailing dash so names like "code-review" can be entered.
const typingSlug = (value: string) => value.toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+/, '').slice(0, 64);
const slug = (value: string) => typingSlug(value).replace(/-+$/, '');
const emptyDefinition = (): GraphDefinition => ({ name: '', description: '', entry: '', max_iterations: 40, prepare_worktree: true, nodes: [], edges: [] });
const NODE_W = 232, NODE_H = 92, COL = 300, ROW = 150, PAD = 40;
type Selection = { type: 'node' | 'edge'; id: string } | null;
type Point = { x: number; y: number };

export function WorkflowsPage() {
  const { name } = useParams();
  const list = useResource<{ workflows: StoredWorkflow[]; system: SystemWorkflow[] }>('/api/workflow-defs', 0);
  if (name) return <WorkflowEditorLoader name={name} onSaved={list.refresh} />;
  return <section>
    <PageHeader title="Workflows" description="Chain agents into a flow. Saved workflows appear in every workspace's task composer."
      actions={<Link className="button primary" to="/workflows/new">New workflow</Link>} />
    {list.error && <p role="alert">{list.error}</p>}
    {list.loading && <p role="status">Loading workflows…</p>}
    {list.data && <>
      {list.data.workflows.length === 0
        ? <Link to="/workflows/new" className="builder-empty is-link"><Sparkles size={28} aria-hidden /><p><strong>Build your first workflow.</strong> Describe it to the assistant or sketch it on the canvas.</p></Link>
        : <div className="workflow-cards">{list.data.workflows.map(item => <Link key={item.name} to={`/workflows/${item.name}`} className="workflow-card">
          <div className="workflow-card-head"><strong>{item.name}</strong>
            {item.runnable ? <Badge variant="done">Ready</Badge> : <Badge variant="waiting">{item.errors.length} problem{item.errors.length === 1 ? '' : 's'}</Badge>}</div>
          {item.internal && <><Badge>Internal</Badge><p>Used by the app; not offered in the task composer.</p></>}
          {item.definition.description && <p>{item.definition.description}</p>}
          <div className="mini-flow">{item.definition.nodes.map((node, index) => <span key={node.id}>{index > 0 && <ArrowRight size={12} aria-hidden />}<span className={`mini-node is-${node.kind}`}>{node.label || node.id}</span></span>)}</div>
        </Link>)}</div>}
      {list.data.system.length > 0 && <><h2 className="workflow-section-title">Built-in workflows</h2>
      <div className="workflow-cards">{list.data.system.map(item => <div key={item.name} className="workflow-card is-static">
        <div className="workflow-card-head"><strong>{item.name}</strong><Badge>Built in</Badge></div>
        <p>{item.description}</p><small>Uses {item.required_roles.join(', ')}</small>
      </div>)}</div></>}
    </>}
  </section>;
}

function WorkflowEditorLoader({ name, onSaved }: { name: string; onSaved: () => void }) {
  const isNew = name === 'new';
  const stored = useResource<{ workflow: StoredWorkflow }>(isNew ? null : `/api/workflow-defs/${name}`, 0);
  const profiles = useResource<{ profiles: AgentProfile[] }>('/api/profiles', 0);
  const providers = useResource<{ providers: ProviderInfo[] }>('/api/providers', 0);
  const meta = useResource<WorkflowMeta>('/api/workflow-defs/meta', 0);
  const error = stored.error || profiles.error || meta.error || providers.error;
  if (error) return <p role="alert">{error} <Link to="/workflows">Back to workflows</Link></p>;
  if (!profiles.data || !meta.data || !providers.data || (!isNew && !stored.data)) return <p role="status">Loading…</p>;
  const workflow = stored.data?.workflow;
  return <WorkflowEditor key={workflow ? `${workflow.name}:${workflow.version}` : 'new'} stored={workflow}
    profiles={profiles.data.profiles} providers={providers.data.providers} meta={meta.data}
    onProfilesChanged={profiles.refresh} onSaved={() => { onSaved(); stored.refresh(); }} />;
}

/** Place nodes in columns by handoff/review depth; consulted advisors sit under the agent that consults them. */
function autoLayout(def: GraphDefinition, force = false): GraphDefinition {
  if (!force && def.nodes.every(node => node.position?.x !== undefined && node.position?.y !== undefined)) return def;
  const advisors = new Map(def.edges.filter(edge => edge.relation === 'consult').map(edge => [edge.to, edge.from]));
  const depth = new Map<string, number>();
  const start = def.entry || def.nodes[0]?.id;
  const queue = start ? [start] : [];
  if (start) depth.set(start, 0);
  while (queue.length) {
    const current = queue.shift()!;
    for (const edge of def.edges) if (edge.from === current && edge.relation !== 'consult' && !depth.has(edge.to) && !advisors.has(edge.to)) {
      depth.set(edge.to, depth.get(current)! + 1); queue.push(edge.to);
    }
  }
  let next = Math.max(-1, ...depth.values()) + 1;
  for (const node of def.nodes) if (!depth.has(node.id) && !advisors.has(node.id)) depth.set(node.id, next++);
  for (const node of def.nodes) if (advisors.has(node.id)) depth.set(node.id, depth.get(advisors.get(node.id)!) ?? next++);
  const rows = new Map<number, number>();
  const ordered = [...def.nodes.filter(node => !advisors.has(node.id)), ...def.nodes.filter(node => advisors.has(node.id))];
  const positions = new Map<string, Point>();
  for (const node of ordered) {
    const col = depth.get(node.id)!, row = rows.get(col) || 0;
    rows.set(col, row + 1);
    positions.set(node.id, { x: PAD + col * COL, y: PAD + row * ROW });
  }
  return { ...def, nodes: def.nodes.map(node => {
    const generated = positions.get(node.id)!;
    return { ...node, position: {
      x: force ? generated.x : node.position?.x ?? generated.x,
      y: force ? generated.y : node.position?.y ?? generated.y,
    } };
  }) };
}

function edgeGeometry(edge: GraphEdge, from: Point, to: Point) {
  if (edge.relation === 'consult') {
    const s = { x: from.x + NODE_W / 2, y: from.y + NODE_H }, t = { x: to.x + NODE_W / 2, y: to.y };
    const dy = Math.max(30, Math.abs(t.y - s.y) / 2);
    const c1 = { x: s.x, y: s.y + dy }, c2 = { x: t.x, y: t.y - dy };
    return { d: `M${s.x},${s.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${t.x},${t.y}`, mid: { x: (s.x + 3 * c1.x + 3 * c2.x + t.x) / 8, y: (s.y + 3 * c1.y + 3 * c2.y + t.y) / 8 } };
  }
  const s = { x: from.x + NODE_W, y: from.y + NODE_H / 2 }, t = { x: to.x, y: to.y + NODE_H / 2 };
  const dx = t.x > s.x ? Math.max(40, (t.x - s.x) / 2) : 120;
  const c1 = { x: s.x + dx, y: s.y }, c2 = { x: t.x - dx, y: t.y };
  return { d: `M${s.x},${s.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${t.x},${t.y}`, mid: { x: (s.x + 3 * c1.x + 3 * c2.x + t.x) / 8, y: (s.y + 3 * c1.y + 3 * c2.y + t.y) / 8 } };
}

function WorkflowEditor({ stored, profiles, providers, meta, onSaved, onProfilesChanged }: {
  stored?: StoredWorkflow; profiles: AgentProfile[]; providers: ProviderInfo[]; meta: WorkflowMeta; onSaved: () => void; onProfilesChanged: () => void;
}) {
  const navigate = useNavigate();
  const chatKey = `workflow:${stored?.name || 'new'}`;
  const { renameSession, removeSession } = useAssistant();
  const draftKey = `builder-draft:workflow:${stored?.name || 'new'}`;
  const baseline = useMemo(() => autoLayout(stored ? structuredClone(stored.definition) : emptyDefinition()), [stored]);
  // The unsaved form survives reloads alongside the planner chat. A draft made against an older saved version is dropped.
  const [draft, setDraft] = useState<GraphDefinition>(() => {
    const saved = readJson<{ version: number | null; definition: GraphDefinition }>(() => localStorage, draftKey);
    return saved && saved.version === (stored?.version ?? null) && saved.definition ? autoLayout(saved.definition) : baseline;
  });
  const fixed = !!stored?.definition.nodes.some(node => node.kind === 'step') || draft.nodes.some(node => node.kind === 'step');
  const dirty = useMemo(() => JSON.stringify(draft) !== JSON.stringify(baseline), [draft, baseline]);
  const [problems, setProblems] = useState<GraphProblem[]>(stored?.errors || []);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [previews, setPreviews] = useState<NodePreview[] | null>(null);
  const [selected, setSelected] = useState<Selection>(null);
  const [link, setLink] = useState<{ from: string; to: Point } | null>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: string; start: Point; origin: Point; moved: boolean } | null>(null);
  const update = (patch: Partial<GraphDefinition>) => setDraft(current => ({ ...current, ...patch }));

  useEffect(() => {
    if (dirty) writeJson(() => localStorage, draftKey, { version: stored?.version ?? null, definition: draft });
    else removeStored(draftKey);
  }, [draft, dirty, draftKey, stored?.version]);

  function clearDraft() {
    removeStored(draftKey);
    setDraft(baseline); setProblems(stored?.errors || []);
    setSelected(null); setPreviews(null); setError('');
  }

  useEffect(() => {
    if (!draft.nodes.length) { setProblems([]); return; }
    const timer = setTimeout(() => {
      post<{ errors: GraphProblem[] }>('/api/workflow-defs/validate', { definition: draft, name: stored?.name })
        .then(result => setProblems(result.errors), () => undefined);
    }, 400);
    return () => clearTimeout(timer);
  }, [draft, stored?.name]);

  const positionOf = (node: GraphNode): Point => ({ x: node.position?.x ?? PAD, y: node.position?.y ?? PAD });
  const width = Math.max(960, ...draft.nodes.map(node => positionOf(node).x + NODE_W + PAD * 3));
  const height = Math.max(440, ...draft.nodes.map(node => positionOf(node).y + NODE_H + PAD * 2));
  const nodeIndex = (id: string) => draft.nodes.findIndex(node => node.id === id);
  const problemsFor = (id: string) => { const index = nodeIndex(id); return problems.filter(item => item.path === `nodes[${index}]` || item.path.startsWith(`nodes[${index}].`) || item.path === `node ${id}` || item.message.includes(`'${id}'`)); };
  const edgeProblems = (id: string) => { const index = draft.edges.findIndex(edge => edge.id === id); return problems.filter(item => item.path === `edges[${index}]` || item.path.startsWith(`edges[${index}].`)); };
  const general = problems.filter(item => !/^nodes\[\d+\]|^node |^edges\[/.test(item.path));
  const labelOf = (id: string) => { const node = draft.nodes.find(item => item.id === id); return node?.label || id; };

  function addNode(kind: GraphNode['kind'], at?: Point) {
    if (fixed) return;
    const taken = new Set(draft.nodes.map(node => node.id));
    const base = kind === 'human' ? 'question' : kind === 'design' ? 'claude-design' : kind === 'capture' ? 'screenshots' : 'agent';
    let index = draft.nodes.length + 1;
    while (taken.has(`${base}-${index}`)) index++;
    const id = `${base}-${index}`;
    const previous = draft.nodes.at(-1);
    const position = at || (previous ? { x: positionOf(previous).x + COL, y: positionOf(previous).y } : { x: PAD, y: PAD });
    const node: GraphNode = { id, label: '', kind, profile: kind === 'agent' ? profiles[0]?.name || null : kind === 'capture' ? 'qa' : null,
      instructions: kind === 'design' ? 'Read {{design_folder}}/INSTRUCTIONS.md and follow it.' : kind === 'capture' ? 'The screens and states the request and the changed UI files concern.' : '', allowed_statuses: [], outputs: [], position };
    const edges = previous && !at ? [...draft.edges, { id: crypto.randomUUID(), from: previous.id, to: id, relation: 'handoff' as const, condition: '*', note: '' }] : draft.edges;
    update({ nodes: [...draft.nodes, node], edges, entry: draft.entry || id });
    setSelected({ type: 'node', id });
  }
  function updateNode(id: string, patch: Partial<GraphNode>) {
    setDraft(current => {
      let { edges, entry } = current;
      if (patch.id !== undefined && patch.id !== id) {
        edges = edges.map(edge => ({ ...edge, from: edge.from === id ? patch.id! : edge.from, to: edge.to === id ? patch.id! : edge.to }));
        if (entry === id) entry = patch.id;
      }
      return { ...current, nodes: current.nodes.map(node => node.id === id ? { ...node, ...patch } : node), edges, entry };
    });
    if (patch.id && patch.id !== id) setSelected({ type: 'node', id: patch.id });
  }
  function removeNode(id: string) {
    if (fixed) return;
    const nodes = draft.nodes.filter(node => node.id !== id);
    update({ nodes, edges: draft.edges.filter(edge => edge.from !== id && edge.to !== id), entry: draft.entry === id ? nodes[0]?.id || '' : draft.entry });
    setSelected(null);
  }
  const updateEdge = (id: string, patch: Partial<GraphEdge>) => update({ edges: draft.edges.map(edge => edge.id === id ? { ...edge, ...patch } : edge) });
  function connect(from: string, to: string) {
    if (from === to) return;
    const existing = draft.edges.find(edge => edge.from === from && edge.to === to);
    if (existing) { setSelected({ type: 'edge', id: existing.id }); return; }
    const id = crypto.randomUUID();
    update({ edges: [...draft.edges, { id, from, to, relation: 'handoff', condition: '*', note: '' }] });
    setSelected({ type: 'edge', id });
  }
  function removeSelected() {
    if (fixed) return;
    if (!selected) return;
    if (selected.type === 'node') removeNode(selected.id);
    else { update({ edges: draft.edges.filter(edge => edge.id !== selected.id) }); setSelected(null); }
  }

  const local = (event: { clientX: number; clientY: number }): Point => {
    const rect = canvas.current!.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  };
  function startDrag(event: ReactPointerEvent<HTMLDivElement>, node: GraphNode) {
    if (event.button !== 0 || (event.target as HTMLElement).closest('.wf-port')) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { id: node.id, start: local(event), origin: positionOf(node), moved: false };
    setSelected({ type: 'node', id: node.id });
  }
  function moveDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const state = drag.current;
    if (!state) return;
    const point = local(event);
    const dx = point.x - state.start.x, dy = point.y - state.start.y;
    if (!state.moved && Math.hypot(dx, dy) < 4) return;
    state.moved = true;
    updateNode(state.id, { position: { x: Math.max(8, Math.round((state.origin.x + dx) / 8) * 8), y: Math.max(8, Math.round((state.origin.y + dy) / 8) * 8) } });
  }
  function startLink(event: ReactPointerEvent<HTMLButtonElement>, from: string) {
    if (fixed) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setLink({ from, to: local(event) });
  }
  function endLink(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!link) return;
    const target = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('[data-node-id]')?.dataset.nodeId;
    if (target) connect(link.from, target);
    setLink(null);
  }
  function onKey(event: React.KeyboardEvent) {
    if ((event.target as HTMLElement).closest('input, textarea, select')) return;
    if ((event.key === 'Delete' || event.key === 'Backspace') && selected) { event.preventDefault(); removeSelected(); }
    if (selected?.type === 'node' && event.key.startsWith('Arrow')) {
      const node = draft.nodes.find(item => item.id === selected.id);
      if (!node) return;
      event.preventDefault();
      const step = event.shiftKey ? 40 : 8, p = positionOf(node);
      const delta = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key] || [0, 0];
      updateNode(node.id, { position: { x: Math.max(8, p.x + delta[0]), y: Math.max(8, p.y + delta[1]) } });
    }
    if (event.key === 'Escape') { setSelected(null); setLink(null); }
  }

  async function save() {
    setBusy(true); setError('');
    const definition = stored ? draft : { ...draft, name: slug(draft.name) };
    try {
      if (stored) await send('PUT', `/api/workflow-defs/${stored.name}`, { definition, version: stored.version });
      else await post('/api/workflow-defs', { definition });
      removeStored(draftKey);
      if (!stored) renameSession(chatKey, `workflow:${definition.name}`);
      onSaved();
      if (!stored) navigate(`/workflows/${definition.name}`);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 422) setProblems((reason.details as { errors: GraphProblem[] }).errors);
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }
  async function remove() {
    if (!stored || !window.confirm(`Delete workflow ${stored.name}? ${stored.used_by ? `${stored.used_by} needs it and will stop working until you recreate it. ` : ''}Running tasks keep going.`)) return;
    await send('DELETE', `/api/workflow-defs/${stored.name}`).then(() => { removeStored(draftKey); removeSession(chatKey); onSaved(); navigate('/workflows'); }, reason => setError(String(reason)));
  }
  async function preview() {
    setError('');
    try { setPreviews((await post<{ previews: NodePreview[] }>('/api/workflow-defs/preview', { definition: draft })).previews); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  async function applyProposal(proposal: BuilderProposal) {
    if (fixed) {
      const next = fixedWorkflowProposal(baseline, proposal, draft);
      setDraft(autoLayout(next));
      setSelected(null); setPreviews(null);
      return;
    }
    if (!proposal.workflow) throw new Error('This proposal has no workflow');
    if (proposal.workflow.settings !== undefined || proposal.workflow.nodes.some(node => node.kind === 'step')) {
      throw new Error('This proposal belongs to a fixed workflow. Open that workflow before applying it.');
    }
    const created: string[] = [];
    for (const config of proposal.profiles || []) {
      if (profiles.some(item => item.name === config.name)) continue;
      await post('/api/profiles', { config });
      created.push(config.name);
    }
    if (created.length) onProfilesChanged();
    const workflow = proposal.workflow;
    setDraft(autoLayout({
      ...emptyDefinition(), ...workflow, name: stored ? stored.name : slug(workflow.name || draft.name),
      nodes: workflow.nodes.map(node => ({ ...node, position: undefined })),
      edges: workflow.edges.map(edge => ({ ...edge, id: crypto.randomUUID() })),
    }, true));
    setSelected(null); setPreviews(null);
  }

  const selectedNode = selected?.type === 'node' ? draft.nodes.find(node => node.id === selected.id) : undefined;
  const selectedEdge = selected?.type === 'edge' ? draft.edges.find(edge => edge.id === selected.id) : undefined;
  const linkFrom = link && draft.nodes.find(node => node.id === link.from);
  const nodeCount = draft.nodes.length;

  const assistant = useBuilderMode({ kind: 'workflow', name: stored?.name, draft, onApply: applyProposal, renderPreview: proposal => <WorkflowProposal proposal={proposal} />, suggestions: fixed ? ['Improve the workflow description', 'Adjust the step limit', 'Arrange the existing cards'] : ['Plan, implement, then review until approved', 'Implement with a security advisor and a test-focused reviewer', 'Ask me clarifying questions, then build and review'], beforeClear: () => !dirty || window.confirm('Clear the chat and discard the unsaved draft in the form?'), onClear: clearDraft });
  return <div className="wf-builder">
    <header className="wf-topbar">
      <div className="wf-title">
        <Link to="/workflows" className="wf-back">Workflows</Link><span aria-hidden>/</span>
        {stored ? <h1>{stored.name}</h1> : <input className="ghost-input title" aria-label="Workflow name" required value={draft.name} onChange={event => update({ name: typingSlug(event.target.value) })}
          onBlur={() => update({ name: slug(draft.name) })} placeholder="workflow-name" />}
        {problems.length === 0 && nodeCount > 0 ? <Badge variant="done">Ready</Badge> : nodeCount > 0 && <Badge variant="waiting">{problems.length} to fix</Badge>}
      </div>
      <input className="ghost-input wf-description" aria-label="Description" value={draft.description} onChange={event => update({ description: event.target.value })} placeholder="Add a description for the task composer" />
      <div className="wf-actions">
        <Button disabled={!nodeCount} onClick={() => void preview()}><Eye size={14} aria-hidden /> Preview prompts</Button>
        <Button variant="primary" disabled={busy || !nodeCount || (!stored && !draft.name)} onClick={() => void save()}>{busy ? <LoaderCircle size={14} className="spin" aria-hidden /> : <Save size={14} aria-hidden />} {stored ? 'Save' : 'Create'}</Button>
      </div>
    </header>
    {error && <p role="alert" className="error">{error}</p>}

    <div className="wf-main">
      <div className="wf-stage" onKeyDown={onKey}>
        <div className="wf-toolbar">
          {!fixed && <><button type="button" className="tool-button" onClick={() => addNode('agent')}><Bot size={15} aria-hidden /> Agent</button>
          <button type="button" className="tool-button" onClick={() => addNode('human')}><UserRound size={15} aria-hidden /> Ask me</button>
          <button type="button" className="tool-button" onClick={() => addNode('design')}><Palette size={15} aria-hidden /> Claude Design</button>
          <button type="button" className="tool-button" onClick={() => addNode('capture')}><Camera size={15} aria-hidden /> Screenshots</button></>}
          <button type="button" className="tool-button" disabled={nodeCount < 2} onClick={() => setDraft(autoLayout(draft, true))}><WorkflowIcon size={15} aria-hidden /> Tidy up</button>
          <span className="wf-tip">{fixed ? 'Drag cards to move. Steps and connections are fixed.' : <>Drag cards to move · drag <span className="wf-port-sample" aria-hidden /> to connect · double-click to add</>}</span>
        </div>
        <div className="wf-scroll">
          <div className="wf-canvas" ref={canvas} style={{ width, height }}
            onPointerDown={event => { if (event.target === event.currentTarget) setSelected(null); }}
            onDoubleClick={event => { if (!fixed && event.target === event.currentTarget) { const p = local(event); addNode('agent', { x: Math.max(8, p.x - NODE_W / 2), y: Math.max(8, p.y - NODE_H / 2) }); } }}
            onPointerMove={event => { if (link) setLink({ ...link, to: local(event) }); }}>
            <svg className="wf-edges" width={width} height={height} aria-hidden>
              <defs>{(['handoff', 'review', 'consult'] as const).map(relation => <marker key={relation} id={`arrow-${relation}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" className={`rel-${relation}`} /></marker>)}</defs>
              {draft.edges.map(edge => {
                const from = draft.nodes.find(node => node.id === edge.from), to = draft.nodes.find(node => node.id === edge.to);
                if (!from || !to) return null;
                const { d } = edgeGeometry(edge, positionOf(from), positionOf(to));
                return <g key={edge.id} className={`wf-edge rel-${edge.relation}${selected?.id === edge.id ? ' is-selected' : ''}${edgeProblems(edge.id).length ? ' has-problem' : ''}`}>
                  <path d={d} className="wf-edge-hit" onPointerDown={event => { event.stopPropagation(); setSelected({ type: 'edge', id: edge.id }); }} />
                  <path d={d} className="wf-edge-line" markerEnd={`url(#arrow-${edge.relation})`} />
                </g>;
              })}
              {linkFrom && link && <path className="wf-edge-draft" d={`M${positionOf(linkFrom).x + NODE_W},${positionOf(linkFrom).y + NODE_H / 2} L${link.to.x},${link.to.y}`} />}
            </svg>
            {draft.edges.map(edge => {
              const from = draft.nodes.find(node => node.id === edge.from), to = draft.nodes.find(node => node.id === edge.to);
              if (!from || !to) return null;
              const { mid } = edgeGeometry(edge, positionOf(from), positionOf(to));
              return <button type="button" key={edge.id} className={`wf-edge-label rel-${edge.relation}${selected?.id === edge.id ? ' is-selected' : ''}`} style={{ left: mid.x, top: mid.y }}
                onClick={() => setSelected({ type: 'edge', id: edge.id })} aria-label={`${labelOf(edge.from)} ${relationVerb[edge.relation]} ${labelOf(edge.to)}`}>
                {edge.relation === 'review' ? 'review ↺' : edge.relation === 'consult' ? 'consult' : edge.condition === '*' ? 'then' : `if ${statusLabels[edge.condition] || edge.condition}`}
              </button>;
            })}
            {draft.nodes.map(node => {
              const p = positionOf(node), issues = problemsFor(node.id).length;
              const profile = profiles.find(item => item.name === node.profile);
              return <div key={node.id} data-node-id={node.id} role="button" tabIndex={0} aria-pressed={selected?.id === node.id}
                aria-label={`${node.label || node.id}${draft.entry === node.id ? ', start' : ''}${issues ? `, ${issues} problems` : ''}`}
                className={`wf-node is-${node.kind}${selected?.id === node.id ? ' is-selected' : ''}${issues ? ' has-problem' : ''}${link && link.from !== node.id ? ' is-target' : ''}`}
                style={{ left: p.x, top: p.y, width: NODE_W, height: NODE_H }}
                onPointerDown={event => startDrag(event, node)} onPointerMove={moveDrag} onPointerUp={() => { drag.current = null; }}
                onFocus={() => setSelected({ type: 'node', id: node.id })}>
                {draft.entry === node.id && <span className="wf-start">Start</span>}
                <div className="wf-node-head">{node.kind === 'human' ? <UserRound size={15} aria-hidden /> : node.kind === 'design' ? <Palette size={15} aria-hidden /> : node.kind === 'capture' ? <Camera size={15} aria-hidden /> : <Bot size={15} aria-hidden />}<strong>{node.label || <em>Untitled</em>}</strong>{issues > 0 && <span className="wf-dot" title={`${issues} problem${issues === 1 ? '' : 's'}`} />}</div>
                <small>{node.kind === 'human' ? 'Asks you a question' : node.kind === 'design' ? 'Runs Claude Design in a terminal' : node.kind === 'capture' ? 'Takes screenshots of UI changes' : profile ? `${profile.name} · ${profile.config.model || profile.provider}` : node.profile ? `${node.profile} (missing)` : 'Choose an agent'}</small>
                <p>{node.kind === 'step' ? meta.step_types.find(type => type.id === node.step)?.label || node.step : node.instructions || (node.kind === 'human' ? 'No question yet' : 'No instructions yet')}</p>
                {!fixed && <button type="button" className="wf-port" aria-label={`Connect ${node.label || node.id} to another node`}
                  onPointerDown={event => startLink(event, node.id)} onPointerMove={event => { if (link) setLink({ ...link, to: local(event) }); }} onPointerUp={endLink} />}
              </div>;
            })}
            {nodeCount === 0 && <div className="wf-canvas-empty"><Sparkles size={22} aria-hidden /><p>Empty canvas. Add an agent from the toolbar, double-click here, or ask the assistant below to draft the whole flow.</p></div>}
          </div>
        </div>
      </div>

      <aside className="wf-inspector" aria-label="Inspector">
        {selectedNode?.kind === 'step' ? <StepInspector node={selectedNode} meta={meta} problems={problemsFor(selectedNode.id)} /> : selectedNode ? <NodeInspector key={`node-${nodeIndex(selectedNode.id)}`} node={selectedNode} draft={draft} profiles={profiles} providers={providers} meta={meta} problems={problemsFor(selectedNode.id)}
          onChange={patch => updateNode(selectedNode.id, patch)} onStart={() => update({ entry: selectedNode.id })} onRemove={() => removeNode(selectedNode.id)}
          onSelectEdge={id => setSelected({ type: 'edge', id })} labelOf={labelOf} />
          : selectedEdge && fixed ? <div className="inspector-body"><h2>Connection</h2><p>{labelOf(selectedEdge.from)} → {labelOf(selectedEdge.to)}</p><p>{selectedEdge.condition}</p><small>Routing is fixed by the step configuration.</small></div>
          : selectedEdge ? <EdgeInspector edge={selectedEdge} draft={draft} meta={meta} problems={edgeProblems(selectedEdge.id)} labelOf={labelOf}
            onChange={patch => updateEdge(selectedEdge.id, patch)} onRemove={removeSelected} onSelectNode={id => setSelected({ type: 'node', id })} />
            : <div className="inspector-body">
              <h2>Workflow</h2>
              <label>Step limit<input type="number" min={1} max={500} value={draft.max_iterations} onChange={event => update({ max_iterations: Math.min(500, Math.max(1, Number(event.target.value) || 1)) })} />
                <small>Stops loops that never finish.</small></label>
              {!fixed && <label className="inline-check"><input type="checkbox" checked={draft.prepare_worktree} onChange={event => update({ prepare_worktree: event.target.checked })} />Create a task branch and checkout first</label>}
              {!!stored?.fixed_settings?.length && <section className="workflow-summary"><h3>Fixed settings</h3><p>Kept when you save. Not editable here.</p><ul>{stored.fixed_settings.map(item => <li key={item}>{item}</li>)}</ul></section>}
              {(fixed ? problems : general).length > 0 && <ProblemList problems={fixed ? problems : general} />}
              <FlowSummary draft={draft} />
              <p className="inspector-hint">Select a card or a connection to edit it.</p>
              {stored && <Button variant="danger" onClick={() => void remove()}><Trash2 size={14} aria-hidden /> Delete workflow</Button>}
            </div>}
      </aside>
    </div>

    <Button onClick={assistant.open}>Plan with assistant</Button>

    {previews && <section aria-label="Prompt preview" className="wf-previews"><h2>Prompt preview</h2><p className="workflow-hint">The first message each agent receives, with sample values. No agents are started.</p>
      {previews.map(item => <Disclosure key={item.node} title={`${labelOf(item.node)} · ${item.profile || 'you'}${item.fallback ? ` (fallback ${describeFallback(item.fallback, providers)})` : ''} · ${Object.entries(item.routes).map(([status, target]) => `${statusLabels[status] || status} → ${labelOf(target)}`).join(', ') || 'ends the workflow'}`}>
        <pre className="workflow-preview">{item.message}</pre>
      </Disclosure>)}
    </section>}
    {stored && <WorkflowHistory name={stored.name} />}
  </div>;
}

function StepInspector({ node, meta, problems }: { node: GraphNode; meta: WorkflowMeta; problems: GraphProblem[] }) {
  const type = meta.step_types.find(item => item.id === node.step);
  const args = node.config?.args || {};
  const attrs = node.config?.attrs || {};
  const instructions = attrs.message_template ?? attrs.review_template ?? args.message_template ?? args.review_template;
  return <div className="inspector-body"><h2>{node.label || node.id}</h2><p>{type?.label || node.step}</p><p>{type?.description}</p>
    <p>Agent: {node.profile || 'System'}</p><small>Steps and their settings are kept when you save.</small>
    {typeof instructions === 'string' && <Disclosure title="Instructions"><pre className="workflow-preview">{instructions}</pre></Disclosure>}
    {problems.length > 0 && <ProblemList problems={problems} />}</div>;
}

function insertAtCursor(area: HTMLTextAreaElement | null, value: string, text: string, onChange: (next: string) => void) {
  const start = area?.selectionStart ?? value.length, end = area?.selectionEnd ?? value.length;
  onChange(value.slice(0, start) + text + value.slice(end));
  requestAnimationFrame(() => { area?.focus(); area?.setSelectionRange(start + text.length, start + text.length); });
}

function NodeInspector({ node, draft, profiles, providers, meta, problems, onChange, onStart, onRemove, onSelectEdge, labelOf }: {
  node: GraphNode; draft: GraphDefinition; profiles: AgentProfile[]; providers: ProviderInfo[]; meta: WorkflowMeta; problems: GraphProblem[];
  onChange: (patch: Partial<GraphNode>) => void; onStart: () => void; onRemove: () => void; onSelectEdge: (id: string) => void; labelOf: (id: string) => string;
}) {
  const area = useRef<HTMLTextAreaElement>(null);
  const profile = profiles.find(item => item.name === node.profile);
  const upstream = draft.edges.filter(edge => edge.to === node.id && edge.relation !== 'consult').map(edge => edge.from);
  const variables = ['{{task}}', '{{cwd}}', ...upstream.map(id => `{{${id}.summary}}`), ...upstream.flatMap(id => (draft.nodes.find(item => item.id === id)?.outputs || []).map(key => `{{${id}.outputs.${key}}}`))];
  const connections = draft.edges.filter(edge => edge.from === node.id || edge.to === node.id);
  return <div className="inspector-body">
    <div className="segmented full" role="radiogroup" aria-label="Node type">
      <button type="button" role="radio" aria-checked={node.kind === 'agent'} onClick={() => onChange({ kind: 'agent', profile: node.profile || profiles[0]?.name || null })}><Bot size={14} aria-hidden /> Agent</button>
      <button type="button" role="radio" aria-checked={node.kind === 'human'} onClick={() => onChange({ kind: 'human', profile: null, fallback: undefined })}><UserRound size={14} aria-hidden /> Ask me</button>
      <button type="button" role="radio" aria-checked={node.kind === 'design'} onClick={() => onChange({ kind: 'design', profile: null, fallback: undefined, effort: undefined })}><Palette size={14} aria-hidden /> Claude Design</button>
      <button type="button" role="radio" aria-checked={node.kind === 'capture'} onClick={() => onChange({ kind: 'capture', profile: 'qa', fallback: undefined, effort: undefined })}><Camera size={14} aria-hidden /> Screenshots</button>
    </div>
    {node.kind === 'capture' && <p className="muted">The QA agent screenshots the changed screens at 400px and 1280px wide, in light and dark themes, using a running test instance of the worktree when there is one. The next agent gets the images and your next review shows them. It is skipped when no UI files changed. Without Playwright it reports setup steps once and the workflow continues.</p>}
    {node.kind === 'design' && <p className="muted">Starts an interactive Claude Code session that runs <code>/design</code> on the task's prepared design folder, in a terminal tab you can watch. It finishes when design.json and canvas-url.txt are written. Put a human review after it to approve the screens. <code>{'{{design_folder}}'}</code> is the folder, relative to the checkout.</p>}
    <label>Name<input value={node.label} placeholder={node.kind === 'human' ? 'e.g. Confirm scope' : 'e.g. Planner'} autoFocus={!node.label} onChange={event => {
      const label = event.target.value;
      const autoId = !node.label || slug(node.label) === node.id;
      const id = slug(label);
      onChange(autoId && id && !draft.nodes.some(other => other.id === id && other.id !== node.id) ? { label, id } : { label });
    }} /><small>id: <code>{node.id}</code></small></label>
    {node.kind === 'agent' && <label>Agent<NativeSelect value={node.profile || ''} onChange={event => onChange({ profile: event.target.value })}>
      <option value="" disabled>Choose an agent</option>
      {profiles.map(item => <option key={item.name} value={item.name}>{item.name}</option>)}
    </NativeSelect>
      {profile ? <small>{profile.provider} · {profile.config.model || 'default model'} · {profile.config.sandbox} · <Link to={`/profiles/${profile.name}`}>edit</Link></small>
        : <small><Link to="/profiles/new">Create a new agent</Link></small>}</label>}
    {node.kind === 'agent' && <NodeFallback node={node} profile={profile} providers={providers} onChange={fallback => onChange({ fallback })} />}
    {node.kind === 'agent' && <label>Reasoning effort<NativeSelect value={node.effort || ''} onChange={event => onChange({ effort: event.target.value || undefined })}>
      <option value="">Agent default{profile?.config.effort ? ` (${profile.config.effort})` : ''}</option>
      {(providers.find(item => item.id === profile?.provider)?.capabilities.reasoning_effort_levels || []).map(level => <option key={level} value={level}>{level}</option>)}
    </NativeSelect><small>Overrides the agent's effort for this step only.</small></label>}
    <label>{node.kind === 'human' ? 'Question for you' : node.kind === 'design' ? 'Prompt after /design' : node.kind === 'capture' ? 'What to capture' : 'Instructions for this step'}
      <textarea ref={area} className="workflow-instructions" value={node.instructions} onChange={event => onChange({ instructions: event.target.value })}
        placeholder={node.kind === 'human' ? 'What should the workflow ask you here?' : 'What this agent must do in this workflow.'} /></label>
    {node.kind === 'agent' && <div className="chip-row" aria-label="Insert a variable">
      {variables.map(variable => <button type="button" key={variable} className="chip is-code" onClick={() => insertAtCursor(area.current, node.instructions, variable, instructions => onChange({ instructions }))}>{variable}</button>)}
    </div>}
    {node.kind === 'agent' && <Disclosure title="Outputs and statuses">
      <label>Named outputs<input value={node.outputs.join(', ')} placeholder="e.g. plan, test_notes" onChange={event => onChange({ outputs: event.target.value.split(',').map(item => item.trim()).filter(Boolean) })} />
        <small>Later steps can use {'{{'}{node.id}.outputs.&lt;key&gt;{'}}'}.</small></label>
      <fieldset className="workflow-statuses"><legend>Allowed statuses (none checked = default)</legend>
        {meta.statuses.map(status => <label key={status} className="inline-check"><input type="checkbox" checked={node.allowed_statuses.includes(status)}
          onChange={event => onChange({ allowed_statuses: event.target.checked ? [...node.allowed_statuses, status] : node.allowed_statuses.filter(item => item !== status) })} />{statusLabels[status]}</label>)}
      </fieldset>
    </Disclosure>}
    {connections.length > 0 && <div className="inspector-connections"><h3>Connections</h3>
      {connections.map(edge => <button type="button" key={edge.id} className={`connection-pill rel-${edge.relation}`} onClick={() => onSelectEdge(edge.id)}>
        {labelOf(edge.from)} <span>{relationVerb[edge.relation]}</span> {labelOf(edge.to)}
      </button>)}
    </div>}
    {problems.length > 0 && <ProblemList problems={problems} />}
    <div className="inspector-actions">
      <Button disabled={draft.entry === node.id} onClick={onStart}>{draft.entry === node.id ? 'Starts here' : 'Start here'}</Button>
      <Button variant="danger" onClick={onRemove}><Trash2 size={14} aria-hidden /> Remove</Button>
    </div>
  </div>;
}

function NodeFallback({ node, profile, providers, onChange }: {
  node: GraphNode; profile?: AgentProfile; providers: ProviderInfo[]; onChange: (fallback: FallbackConfig | null | undefined) => void;
}) {
  const mode = node.fallback === undefined ? 'agent' : node.fallback === null ? 'off' : 'custom';
  const inherited = profile ? profileFallback(profile.config, providers) : null;
  return <div className="inspector-fallback">
    <span className="field-label">Fallback on usage limits</span>
    <div className="segmented full" role="radiogroup" aria-label="Fallback on usage limits">
      <button type="button" role="radio" aria-checked={mode === 'agent'} onClick={() => onChange(undefined)}>Agent's</button>
      <button type="button" role="radio" aria-checked={mode === 'custom'} onClick={() => mode !== 'custom' && onChange(inherited ? { ...inherited } : initialFallback(profile?.provider || '', providers))}>Custom</button>
      <button type="button" role="radio" aria-checked={mode === 'off'} onClick={() => onChange(null)}>Off</button>
    </div>
    {mode === 'agent' && <small>{profile ? <>Uses {describeFallback(inherited, providers)}. <Link to={`/profiles/${profile.name}`}>Change on the agent</Link></> : 'Choose an agent first.'}</small>}
    {mode === 'off' && <small>A usage limit stops this step.</small>}
    {mode === 'custom' && node.fallback && <FallbackFields idPrefix={`node-${node.id}`} value={node.fallback} providers={providers} onChange={onChange} />}
  </div>;
}

function EdgeInspector({ edge, draft, meta, problems, labelOf, onChange, onRemove, onSelectNode }: {
  edge: GraphEdge; draft: GraphDefinition; meta: WorkflowMeta; problems: GraphProblem[]; labelOf: (id: string) => string;
  onChange: (patch: Partial<GraphEdge>) => void; onRemove: () => void; onSelectNode: (id: string) => void;
}) {
  return <div className="inspector-body">
    <h2>Connection</h2>
    <p className="edge-route"><button type="button" className="link-button" onClick={() => onSelectNode(edge.from)}>{labelOf(edge.from)}</button>
      <ArrowRight size={14} aria-hidden /><button type="button" className="link-button" onClick={() => onSelectNode(edge.to)}>{labelOf(edge.to)}</button>
      <button type="button" className="chip" onClick={() => onChange({ from: edge.to, to: edge.from })}>Swap</button></p>
    <div className="relation-cards" role="radiogroup" aria-label="Relation">
      {meta.relations.map(item => <button type="button" role="radio" aria-checked={edge.relation === item.id} key={item.id} className={`choice-card rel-${item.id}`}
        onClick={() => onChange({ relation: item.id as GraphEdge['relation'], condition: '*' })}>
        <strong>{item.id === 'consult' ? <MessageSquareText size={14} aria-hidden /> : item.id === 'review' ? <Eye size={14} aria-hidden /> : <ArrowRight size={14} aria-hidden />} {item.label}</strong><small>{item.description}</small>
      </button>)}
    </div>
    {edge.relation === 'handoff' && <label>When<NativeSelect value={edge.condition} onChange={event => onChange({ condition: event.target.value })}>
      <option value="*">when finished</option>
      {meta.statuses.map(status => <option key={status} value={status}>when {statusLabels[status]}</option>)}
    </NativeSelect></label>}
    <label>Why they are connected<input value={edge.note} placeholder="e.g. focus on API compatibility" onChange={event => onChange({ note: event.target.value })} />
      <small>Passed to both agents as context.</small></label>
    <label>From<NativeSelect value={edge.from} onChange={event => onChange({ from: event.target.value })}>{draft.nodes.map(node => <option key={node.id} value={node.id}>{node.label || node.id}</option>)}</NativeSelect></label>
    <label>To<NativeSelect value={edge.to} onChange={event => onChange({ to: event.target.value })}>{draft.nodes.map(node => <option key={node.id} value={node.id}>{node.label || node.id}</option>)}</NativeSelect></label>
    {problems.length > 0 && <ProblemList problems={problems} />}
    <div className="inspector-actions"><Button variant="danger" onClick={onRemove}><Trash2 size={14} aria-hidden /> Remove connection</Button></div>
  </div>;
}

function WorkflowProposal({ proposal }: { proposal: BuilderProposal }) {
  const workflow = proposal.workflow;
  if (!workflow) return null;
  const label = (id: string) => workflow.nodes.find(node => node.id === id)?.label || id;
  return <div className="proposal-body">
    <p><strong>{workflow.name}</strong>{workflow.description && <> · {workflow.description}</>}</p>
    <div className="mini-flow">{workflow.nodes.map((node, index) => <span key={node.id}>{index > 0 && <ArrowRight size={12} aria-hidden />}<span className={`mini-node is-${node.kind}`}>{node.label || node.id}{node.profile && <small> {node.profile}</small>}</span></span>)}</div>
    <ul className="proposal-edges">{workflow.edges.map((edge, index) => <li key={index}>{label(edge.from)} <span className={`rel-text rel-${edge.relation}`}>{relationVerb[edge.relation] || edge.relation}</span> {label(edge.to)}{edge.relation === 'handoff' && edge.condition !== '*' ? ` when ${statusLabels[edge.condition] || edge.condition}` : ''}</li>)}</ul>
    {!!proposal.profiles?.length && <p className="proposal-new"><Plus size={13} aria-hidden /> Creates {proposal.profiles.length === 1 ? 'a new agent' : `${proposal.profiles.length} new agents`}: {proposal.profiles.map(item => `${item.name} (${item.backend}${item.model ? ` · ${item.model}` : ''})`).join(', ')}</p>}
  </div>;
}

function FlowSummary({ draft }: { draft: GraphDefinition }) {
  const lines = useMemo(() => draft.edges.filter(edge => draft.nodes.some(node => node.id === edge.from) && draft.nodes.some(node => node.id === edge.to)).map(edge => {
    const name = (id: string) => draft.nodes.find(node => node.id === id)?.label || id;
    if (edge.relation === 'review') return `${name(edge.from)} is reviewed by ${name(edge.to)}; changes go back to ${name(edge.from)}`;
    if (edge.relation === 'consult') return `${name(edge.from)} consults ${name(edge.to)} before working`;
    return `${name(edge.from)} hands off to ${name(edge.to)}${edge.condition === '*' ? '' : ` when ${statusLabels[edge.condition] || edge.condition}`}`;
  }), [draft]);
  if (!draft.nodes.length) return null;
  const first = draft.nodes.find(node => node.id === draft.entry);
  return <section className="workflow-summary" aria-label="Flow summary"><h3>Flow in words</h3>
    <p>Starts with {first?.label || first?.id || 'nobody yet'}.</p>
    {lines.length ? <ul>{lines.map((line, index) => <li key={index}>{line}</li>)}</ul> : <p>No connections yet.</p>}
  </section>;
}

function ProblemList({ problems }: { problems: GraphProblem[] }) {
  return <ul className="workflow-problems" role="alert">{problems.map((item, index) => <li key={index}>{item.message}</li>)}</ul>;
}

function WorkflowHistory({ name }: { name: string }) {
  const [revisions, setRevisions] = useState<{ version: number; created_at: string; definition: GraphDefinition }[] | null>(null);
  return <Disclosure title="History">
    {revisions === null ? <Button onClick={() => void get<{ revisions: { version: number; created_at: string; definition: GraphDefinition }[] }>(`/api/workflow-defs/${name}/revisions`).then(result => setRevisions(result.revisions))}>Load history</Button>
      : <ol className="profile-revisions">{revisions.map(item => <li key={item.version}>Version {item.version} · {new Date(item.created_at).toLocaleString()} · {item.definition.nodes.length} agents</li>)}</ol>}
  </Disclosure>;
}
