import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { Check, LoaderCircle, MessageSquare, Play, RotateCcw } from 'lucide-react';
import { post } from '../api';
import { useResource } from '../useResource';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { TaskPlanDraft } from '../components/TaskPlanDraft';
import type { PlanBoxStatus } from '../components/TaskPlanDraft';
import { Disclosure } from '../components/ui/Disclosure';
import type { Mission, MissionCandidate, MissionItem } from '../types';

/** What a mission item's box says about it right now. */
export function missionStatus(item: MissionItem): PlanBoxStatus {
  if (item.status === 'done') return { label: 'Done', tone: 'done' };
  if (item.status === 'blocked') return { label: item.task?.status === 'cancelled' ? 'Cancelled' : 'Failed', tone: 'danger' };
  if (item.status === 'waiting') return { label: 'Locked', tone: 'idle' };
  if (item.status === 'ready' && item.design_check) return { label: item.design_check.state === 'pending' ? 'Waiting for design' : 'Design incomplete', tone: 'waiting' };
  if (item.status === 'ready') return item.kind === 'human' ? { label: 'Waiting for you', tone: 'waiting' } : { label: 'Ready', tone: 'idle' };
  return item.task?.status === 'waiting_input' ? { label: 'Waiting for you', tone: 'waiting' } : { label: 'Running', tone: 'running' };
}

/**
 * Swap the task behind a mission step: link a task you started (for example the
 * one a scope split created), or start the step over from the mission plan.
 * Dependants follow the new task, so the rest of the mission stays intact.
 */
function ReplaceTask({ path, item, onChanged }: { path: string; item: MissionItem; onChanged: () => void }) {
  const [open, setOpen] = useState(item.status === 'blocked');
  const itemPath = `${path}/items/${encodeURIComponent(item.item_id)}`;
  const { data: candidates, error } = useResource<MissionCandidate[]>(open ? `${itemPath}/candidates` : null, 0);
  const [choice, setChoice] = useState('');
  const [confirmRestart, setConfirmRestart] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const split = candidates?.filter(task => task.from_item) || [];
  const others = candidates?.filter(task => !task.from_item) || [];
  const selected = choice || split[0]?.task_id || '';

  async function replace(taskId: string | null) {
    setBusy(true); setFailure('');
    try {
      await post(`${itemPath}/replace`, { task_id: taskId }, 120_000);
      setChoice(''); setConfirmRestart(false); onChanged();
    } catch (reason) {
      setFailure(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  const label = (task: MissionCandidate) => `${task.title.slice(0, 70)}${task.title.length > 70 ? '…' : ''} · ${task.status}`;
  const current = item.task ? (item.status === 'running' ? 'The current task keeps running; stop it yourself if you no longer need it.' : 'The current task stays as it is.') : '';
  return <Disclosure title="Replace task" open={open} onOpenChange={setOpen} className="mission-replace"><div className="mission-replace-body">
    {error && <p role="alert" className="error">{error}</p>}
    {!candidates && !error && <p className="muted">Loading tasks…</p>}
    {candidates && (candidates.length ? <>
      <label>Use another task
        <select value={selected} disabled={busy} onChange={event => setChoice(event.target.value)}>
          {!selected && <option value="">Choose a task</option>}
          {!!split.length && <optgroup label="Split from this step">{split.map(task => <option key={task.task_id} value={task.task_id}>{label(task)}</option>)}</optgroup>}
          {!!others.length && <optgroup label="Other tasks in this repository">{others.map(task => <option key={task.task_id} value={task.task_id}>{label(task)}</option>)}</optgroup>}
        </select>
      </label>
      <Button size="sm" variant="primary" disabled={busy || !selected} onClick={() => void replace(selected)}>Use this task</Button>
    </> : <p className="muted">No other tasks in this repository can take over this step.</p>)}
    {item.task_id && (confirmRestart ? <>
      <p>Start a new task from the mission plan? {current}</p>
      <span className="mission-replace-row">
        <Button size="sm" variant="primary" disabled={busy} onClick={() => void replace(null)}>{busy ? <LoaderCircle size={14} className="spin" aria-hidden /> : <RotateCcw size={14} aria-hidden />} Start over</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirmRestart(false)}>Keep it</Button>
      </span>
    </> : <Button size="sm" disabled={busy} onClick={() => setConfirmRestart(true)}><RotateCcw size={14} aria-hidden /> Start over</Button>)}
    <p className="muted">Steps that wait for this one will build on the new task. {current}</p>
    {failure && <p role="alert" className="error">{failure}</p>}
  </div></Disclosure>;
}

export function MissionPage() {
  const { missionId = '' } = useParams();
  const path = `/api/missions/${encodeURIComponent(missionId)}`;
  const { data: mission, error, refresh } = useResource<Mission>(path);
  const navigate = useNavigate();
  const [acting, setActing] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ item: string; message: string } | null>(null);

  async function act(item: MissionItem, action: 'start' | 'done') {
    if (acting) return;
    setActing(item.item_id); setFailure(null);
    try {
      await post(`${path}/items/${encodeURIComponent(item.item_id)}/${action}`, {}, 120_000);
      refresh();
    } catch (reason) {
      setFailure({ item: item.item_id, message: reason instanceof Error ? reason.message : String(reason) });
    } finally { setActing(null); }
  }

  if (!mission) return <ResourceState error={!!error}>{error || 'Loading mission…'}</ResourceState>;
  const planItems = new Map(mission.plan.items.map(item => [item.id, item]));
  const items = new Map(mission.items.map(item => [item.item_id, item]));
  const statuses = Object.fromEntries(mission.items.map(item => [item.item_id, missionStatus(item)]));
  const workspacePath = `/workspaces/${encodeURIComponent(mission.workspace_id)}`;
  const done = mission.items.filter(item => item.status === 'done').length;

  function actions(id: string) {
    const item = items.get(id);
    if (!item) return null;
    const busy = acting === item.item_id;
    const icon = (fallback: typeof Play) => { const Icon = busy ? LoaderCircle : fallback; return <Icon size={14} className={busy ? 'spin' : undefined} aria-hidden />; };
    return <div className="mission-item-actions">
      {item.task && <p><Link to={`/tasks/${encodeURIComponent(item.task.task_id)}`}>Open task</Link> <span className="muted">{item.task.phase}</span></p>}
      {item.status === 'waiting' && !!item.waits_for.length && <p className="muted">Waits for {item.waits_for.join(', ')}</p>}
      {item.kind !== 'human' && item.status === 'ready' && !item.task_id &&
        <Button size="sm" variant="primary" disabled={!!acting} onClick={() => void act(item, 'start')}>{icon(Play)} Start</Button>}
      {item.kind === 'human' && item.status === 'ready' && <>
        {planItems.get(item.item_id)?.done_when === 'design_folder' &&
          <p><Link to={`${workspacePath}/design`}>Open the design brief interview</Link></p>}
        {item.design_check && <p className="muted">{item.design_check.state === 'pending'
          ? <>Save the design as <code>{item.design_check.label}/</code> in this checkout.</>
          : <><code>{item.design_check.label}/</code>: {item.design_check.problem}</>}</p>}
        <Button size="sm" disabled={!!acting} onClick={() => void act(item, 'done')}>{icon(Check)} Mark done</Button>
      </>}
      {item.kind !== 'human' && item.status !== 'done' && (item.task_id || item.status === 'ready') &&
        <ReplaceTask key={item.task_id || 'none'} path={path} item={item} onChanged={refresh} />}
      {!!item.replaced?.length && <p className="muted">Replaced {item.replaced.map((entry, index) => <span key={entry.task_id}>{index ? ', ' : ''}<Link to={`/tasks/${encodeURIComponent(entry.task_id)}`}>task {index + 1}</Link></span>)}</p>}
      {item.design_folder && <p className="muted">Design: <code>{item.design_folder.split('/').slice(-2).join('/')}</code></p>}
      {item.base_branch && <p className="muted">Branches from <code>{item.base_branch}</code></p>}
      {!!item.also_needs?.length && <p className="muted">Not included yet: {item.also_needs.map(branch => <code key={branch}>{branch}</code>)}. Merge those first if this step needs them.</p>}
      {failure?.item === item.item_id ? <p role="alert" className="error">{failure.message}</p>
        : item.error && !item.task_id && <p role="alert" className="error">Did not start: {item.error}</p>}
    </div>;
  }

  return <>
    <PageHeader eyebrow={<Link to={workspacePath}>Mission</Link>} title={mission.title}
      description={mission.status === 'done' ? 'Every step is done. Merge the branches in the order below.'
        : `${done} of ${mission.items.length} steps done. Steps unlock when everything they wait for is done.`}
      actions={<Button onClick={() => navigate(`/missions/${encodeURIComponent(missionId)}/replan`)}><MessageSquare size={14} aria-hidden /> Change plan</Button>} />
    <div className="task-layout"><div className="task-main">
      <Card className="task-plan-card">
        <TaskPlanDraft plan={mission.plan} statuses={statuses} actions={item => actions(item.id)} />
      </Card>
      {!!mission.interview?.length && <Card>
        <Disclosure title="Interview" className="mission-interview">
          {mission.interview.map(session => <section key={session.at} className="mission-interview-session">
            <h3>{session.kind === 'create' ? 'Planning chat' : 'Change plan chat'} <span className="muted">· {new Date(session.at).toLocaleString()}</span></h3>
            {session.messages.map((message, index) => <div key={index} className={`mission-interview-message ${message.role}`}>
              <strong>{message.role === 'user' ? 'You' : 'Interviewer'}</strong>
              <p>{message.content}</p>
            </div>)}
          </section>)}
        </Disclosure>
      </Card>}
    </div><aside className="task-side">
      <Card>
        <h2>Merge order</h2>
        {mission.merge_order.length ? <ol className="mission-merge-order">{mission.merge_order.map(entry => <li key={entry.item_id}>
          <strong>{entry.title}</strong> <code>{entry.branch}</code>
          {entry.merged ? <span className="muted"> · merged</span> : <> · <Link to={`/workspaces/${encodeURIComponent(entry.workspace_id)}`}>Merge</Link></>}
        </li>)}</ol> : <p className="muted">Branches appear here once their steps start.</p>}
        <p className="muted">Merge upstream branches first. A step that builds on another already contains its commits.</p>
      </Card>
    </aside></div>
  </>;
}
