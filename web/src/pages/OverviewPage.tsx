import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';
import { ArrowUp, CircleAlert, CircleCheck, CircleMinus, CircleQuestionMark, FolderGit2, ListChecks, LoaderCircle, Plus, Search } from 'lucide-react';
import { useNavigation } from '../navigation';
import type { ActiveMissionSummary, TaskRecord } from '../types';
import { useResource } from '../useResource';
import { TaskRow, taskStatus, taskTone } from '../components/TaskRow';
import { taskContextLabel } from '../components/TaskList';
import { taskListUrl } from '../taskUrls';
import { relativeTime } from '../relativeTime';
import { EmptyState } from '../components/ui/EmptyState';
import { ResourceState } from '../components/ui/ResourceState';
import { Notice } from '../components/ui/Notice';
import { Input } from '../components/ui/primitives/input';
import { NativeSelect } from '../components/ui/primitives/native-select';
import type { BadgeStatus } from '../components/ui/Badge';
import { usePullRequestIndex } from '../usePullRequestIndex';
import { Button } from '../components/ui/Button';
import { buttonVariants } from '../components/ui/primitives/button';

const views = [
  { id: 'active', label: 'Active' },
  { id: 'waiting', label: 'Needs you' },
  { id: 'running', label: 'Running' },
  { id: 'failed', label: 'Failed' },
  { id: 'finished', label: 'Finished' },
] as const;
type View = typeof views[number]['id'];
const groups: { tone: BadgeStatus | 'recent'; label: string }[] = [
  { tone: 'waiting', label: 'Needs you' }, { tone: 'danger', label: 'Failed' }, { tone: 'running', label: 'Running' }, { tone: 'recent', label: 'Recent' },
];
const toneIcons = { waiting: CircleQuestionMark, danger: CircleAlert, running: LoaderCircle, done: CircleCheck, idle: CircleMinus };
const DAY = 86_400_000;

const touched = (task: TaskRecord) => task.updated_at || task.completed_at || task.created_at;
const byRecent = (a: TaskRecord, b: TaskRecord) => touched(b).localeCompare(touched(a));
function inView(task: TaskRecord, view: View) {
  const tone = taskTone(task);
  if (view === 'waiting') return tone === 'waiting';
  if (view === 'running') return tone === 'running';
  if (view === 'failed') return tone === 'danger';
  if (view === 'finished') return task.status === 'completed';
  return true;
}
function groupOf(task: TaskRecord) {
  const tone = taskTone(task);
  return tone === 'waiting' || tone === 'danger' || tone === 'running' ? tone : 'recent';
}

export function OverviewPage() {
  const { data, error, refresh } = useNavigation();
  const { data: missions } = useResource<ActiveMissionSummary[]>('/api/missions');
  const pullIndex = usePullRequestIndex((data?.repositories || []).map(repository => repository.repository_id));
  const [params, setParams] = useSearchParams();
  const view = (views.find(item => item.id === params.get('view'))?.id ?? 'active') as View;
  const repositoryId = params.get('repository_id') || '';
  const [query, setQuery] = useState('');
  function setParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value && !(key === 'view' && value === 'active')) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  }

  const tasks = data?.tasks || [];
  const now = Date.now();
  const startOfDay = new Date(); startOfDay.setHours(0, 0, 0, 0);
  const counts = {
    waiting: tasks.filter(task => taskTone(task) === 'waiting'),
    running: tasks.filter(task => taskTone(task) === 'running'),
    failed: tasks.filter(task => taskTone(task) === 'danger' && now - new Date(touched(task)).getTime() < DAY),
    finished: tasks.filter(task => task.status === 'completed' && new Date(task.completed_at || touched(task)) >= startOfDay),
  };
  const oldestWaiting = counts.waiting.map(touched).sort()[0];
  const workspaceOf = (task: TaskRecord) => data?.workspaces.find(w => w.workspace_id === task.workspace_id);
  const runningRepositories = new Set(counts.running.map(task => workspaceOf(task)?.repository_id).filter(Boolean)).size;

  const needle = query.trim().toLowerCase();
  const visible = tasks
    .filter(task => inView(task, view))
    .filter(task => !repositoryId || workspaceOf(task)?.repository_id === repositoryId)
    .filter(task => !needle || task.title.toLowerCase().includes(needle) || taskContextLabel(data, task).toLowerCase().includes(needle));
  const sorted = useMemo(() => {
    const rank = (task: TaskRecord) => groups.findIndex(group => group.tone === groupOf(task));
    return [...visible].sort((a, b) => rank(a) - rank(b) || byRecent(a, b))
      .filter((task, index, list) => groupOf(task) !== 'recent' || index - list.findIndex(item => groupOf(item) === 'recent') < 10);
  }, [visible.map(task => `${task.task_id}:${task.status}:${task.phase}:${touched(task)}`).join('|')]);

  // Never reorder under the pointer. While it is over the list, keep the old order and count the changes.
  const [frozen, setFrozen] = useState<string[] | null>(null);
  const ids = sorted.map(task => task.task_id);
  const updates = frozen ? ids.filter((id, index) => frozen[index] !== id).length + frozen.filter(id => !ids.includes(id)).length : 0;
  const shown = frozen ? frozen.map(id => sorted.find(task => task.task_id === id)).filter((task): task is TaskRecord => !!task) : sorted;

  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement;
      if (target.closest('input, textarea, select, [contenteditable=true]')) return;
      if (event.key === '/') { event.preventDefault(); document.getElementById('overview-search')?.focus(); return; }
      if (event.key !== 'j' && event.key !== 'k') return;
      const rows = [...(list.current?.querySelectorAll<HTMLElement>('a.task-row') || [])];
      if (!rows.length) return;
      const index = rows.indexOf(document.activeElement as HTMLElement);
      const next = event.key === 'j' ? Math.min(rows.length - 1, index + 1) : Math.max(0, index < 0 ? 0 : index - 1);
      event.preventDefault(); rows[next].focus();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  if (!data) return <ResourceState error={!!error}>{error || 'Loading overview…'}</ResourceState>;
  const summary = [
    counts.waiting.length ? `${counts.waiting.length} ${counts.waiting.length === 1 ? 'task needs' : 'tasks need'} you.` : 'Nothing needs you right now.',
    counts.running.length ? `${counts.running.length} running across ${runningRepositories} ${runningRepositories === 1 ? 'repository' : 'repositories'}.` : '',
  ].filter(Boolean).join(' ');
  const recentChanges = [...tasks].sort(byRecent).slice(0, 6);

  return <section className="overview-page">
    <header className="page-header">
      <div><div className="eyebrow">Overview</div><h1>Your work</h1><div className="page-description">{summary}</div></div>
      <div className="page-actions"><Link className={buttonVariants()} to={data.repositories.length === 1 ? `/repositories/${data.repositories[0].repository_id}` : '/repositories'}><Plus aria-hidden="true" />New task</Link></div>
    </header>
    {error && <Notice tone="danger" title="Couldn't refresh." action={<Button onClick={refresh}>Retry</Button>}>Showing the last loaded state.</Notice>}

    <nav className="stat-tiles" aria-label="Task summary">
      <StatTile tone="waiting" label="Needs you" value={counts.waiting.length} view="waiting" note={oldestWaiting ? `oldest waiting ${relativeTime(oldestWaiting)}` : 'all clear'} />
      <StatTile tone="running" label="Running" value={counts.running.length} view="running" note={counts.running.length ? `across ${runningRepositories} ${runningRepositories === 1 ? 'repository' : 'repositories'}` : 'nothing running'} />
      <StatTile tone="danger" label="Failed, last 24h" value={counts.failed.length} view="failed" note={counts.failed.length ? 'open one to recover' : 'no failures'} />
      <StatTile tone="done" label="Finished today" value={counts.finished.length} view="finished" note="since midnight" />
    </nav>

    <div className="overview-split">
      <section className="overview-queue" aria-labelledby="queue-title">
        <div className="section-head"><h2 id="queue-title">Your queue</h2><span className="keyboard-hint"><kbd>J</kbd> <kbd>K</kbd> to move, <kbd>↵</kbd> to open, <kbd>/</kbd> to search</span></div>
        <div className="filter-bar">
          <div className="segmented" role="group" aria-label="Status">
            {views.map(item => <button key={item.id} type="button" aria-pressed={view === item.id} onClick={() => setParam('view', item.id)}>{item.label}{item.id !== 'active' && item.id !== 'finished' && <span className="segmented-count">{tasks.filter(task => inView(task, item.id)).length}</span>}</button>)}
            <Link to={taskListUrl(repositoryId || null, true)}>Archive</Link>
          </div>
          <label className="filter-search"><Search aria-hidden="true" /><Input id="overview-search" type="search" placeholder="Filter tasks" aria-label="Filter tasks" value={query} onChange={event => setQuery(event.target.value)} /></label>
          <NativeSelect aria-label="Repository" value={repositoryId} onChange={event => setParam('repository_id', event.target.value)}><option value="">All repositories</option>{data.repositories.map(repository => <option key={repository.repository_id} value={repository.repository_id}>{repository.name}</option>)}</NativeSelect>
        </div>
        {updates > 0 && <button type="button" className="updates-pill" onClick={() => setFrozen(ids)}><ArrowUp aria-hidden="true" />{updates} {updates === 1 ? 'update' : 'updates'}</button>}
        <div ref={list} onPointerEnter={() => setFrozen(ids)} onPointerLeave={() => setFrozen(null)}>
          {shown.length ? <div className="queue-list">{groups.map(group => {
            const rows = shown.filter(task => groupOf(task) === group.tone);
            return rows.length ? <section key={group.tone} aria-label={group.label}>
              <h3 className="queue-group">{group.label} · {rows.length}</h3>
              {rows.map(task => <TaskRow key={task.task_id} task={task} workspace={taskContextLabel(data, task)} time={{ label: relativeTime(touched(task)), iso: touched(task) }} />)}
            </section> : null;
          })}</div> : <EmptyState title={needle || repositoryId ? 'No tasks match these filters' : view === 'active' ? 'No tasks yet' : `No ${views.find(item => item.id === view)!.label.toLowerCase()} tasks`}>
            {needle || repositoryId || view !== 'active' ? <Button variant="ghost" onClick={() => { setQuery(''); setParams(new URLSearchParams(), { replace: true }); }}>Show all active tasks</Button> : <Link to="/repositories">Start one from a repository</Link>}
          </EmptyState>}
        </div>
      </section>

      <aside className="overview-side">
        {!!missions?.length && <section className="card overview-card" aria-labelledby="missions-title">
          <div className="section-head"><h2 id="missions-title">Active missions</h2></div>
          <ul className="overview-repositories">{missions.map(mission => {
            const workspace = data.workspaces.find(item => item.workspace_id === mission.workspace_id);
            const repository = data.repositories.find(item => item.repository_id === workspace?.repository_id);
            const facts = [`${mission.done} of ${mission.total} done`, mission.needs_you ? `${mission.needs_you} ${mission.needs_you === 1 ? 'needs' : 'need'} you` : '',
              mission.running ? `${mission.running} running` : '', mission.blocked ? `${mission.blocked} failed` : '', repository?.name || ''].filter(Boolean).join(', ');
            return <li key={mission.mission_id}><ListChecks aria-hidden="true" /><Link to={`/missions/${encodeURIComponent(mission.mission_id)}`}>{mission.title}</Link>
              <span className="muted">{facts}</span></li>;
          })}</ul>
        </section>}
        <section className="card overview-card" aria-labelledby="changes-title">
          <div className="section-head"><h2 id="changes-title">Recent changes</h2><Link to={taskListUrl(null)}>All tasks</Link></div>
          {recentChanges.length ? <ol className="timeline">{recentChanges.map(task => {
            const tone = taskTone(task); const Icon = toneIcons[tone];
            return <li key={task.task_id} className={`timeline-event is-${tone}`}><Icon aria-hidden="true" /><Link to={`/tasks/${encodeURIComponent(task.task_id)}`}>{taskStatus(task)}</Link><time dateTime={touched(task)}>{relativeTime(touched(task))}</time><p>{task.title}</p></li>;
          })}</ol> : <p className="muted">No task activity yet.</p>}
        </section>
        <section className="card overview-card" aria-labelledby="repositories-title">
          <div className="section-head"><h2 id="repositories-title">Repositories</h2><Link to="/repositories"><Plus aria-hidden="true" />Add</Link></div>
          {data.repositories.length ? <ul className="overview-repositories">{data.repositories.map(repository => {
            const workspaces = data.workspaces.filter(workspace => workspace.repository_id === repository.repository_id);
            const waiting = counts.waiting.filter(task => workspaces.some(workspace => workspace.workspace_id === task.workspace_id)).length;
            const pulls = pullIndex[repository.repository_id] || [];
            const briefs = pulls.filter(pull => pull.brief).length;
            const worktrees = workspaces.filter(workspace => workspace.kind === 'worktree').length;
            const facts = [`${worktrees} ${worktrees === 1 ? 'worktree' : 'worktrees'}`, pulls.length ? `${pulls.length} open ${pulls.length === 1 ? 'PR' : 'PRs'}` : '', waiting ? `${waiting} ${waiting === 1 ? 'needs' : 'need'} you` : ''].filter(Boolean).join(', ');
            return <li key={repository.repository_id}><FolderGit2 aria-hidden="true" /><Link to={`/repositories/${repository.repository_id}`}>{repository.name}</Link>
              <span className="muted">{facts}{briefs > 0 && <> · <Link to={`/repositories/${repository.repository_id}`} className="overview-briefs">{briefs} {briefs === 1 ? 'brief' : 'briefs'} to plan</Link></>}</span></li>;
          })}</ul> : <p className="muted">No repositories yet. <Link to="/repositories">Add one</Link></p>}
        </section>
      </aside>
    </div>
  </section>;
}

function StatTile({ tone, label, value, note, view }: { tone: BadgeStatus; label: string; value: number; note: ReactNode; view: View }) {
  const Icon = toneIcons[tone];
  return <Link className={`stat-tile is-${tone} ${value ? '' : 'is-zero'}`} to={`/?view=${view}`}>
    <span className="stat-tile-label"><Icon aria-hidden="true" />{label}</span>
    <span className="stat-tile-value">{value}</span>
    <span className="stat-tile-note">{note}</span>
  </Link>;
}
