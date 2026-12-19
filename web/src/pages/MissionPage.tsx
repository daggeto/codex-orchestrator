import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { Check, LoaderCircle, Play } from 'lucide-react';
import { post } from '../api';
import { useResource } from '../useResource';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { TaskPlanDraft } from '../components/TaskPlanDraft';
import type { PlanBoxStatus } from '../components/TaskPlanDraft';
import type { Mission, MissionItem } from '../types';

/** What a mission item's box says about it right now. */
export function missionStatus(item: MissionItem): PlanBoxStatus {
  if (item.status === 'done') return { label: 'Done', tone: 'done' };
  if (item.status === 'blocked') return { label: item.task?.status === 'cancelled' ? 'Cancelled' : 'Failed', tone: 'danger' };
  if (item.status === 'waiting') return { label: 'Locked', tone: 'idle' };
  if (item.status === 'ready' && item.design_check) return { label: item.design_check.state === 'pending' ? 'Waiting for design' : 'Design incomplete', tone: 'waiting' };
  if (item.status === 'ready') return item.kind === 'human' ? { label: 'Waiting for you', tone: 'waiting' } : { label: 'Ready', tone: 'idle' };
  return item.task?.status === 'waiting_input' ? { label: 'Waiting for you', tone: 'waiting' } : { label: 'Running', tone: 'running' };
}

export function MissionPage() {
  const { missionId = '' } = useParams();
  const path = `/api/missions/${encodeURIComponent(missionId)}`;
  const { data: mission, error, refresh } = useResource<Mission>(path);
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
        : `${done} of ${mission.items.length} steps done. Steps unlock when everything they wait for is done.`} />
    <div className="task-layout"><div className="task-main">
      <Card className="task-plan-card">
        <TaskPlanDraft plan={mission.plan} statuses={statuses} actions={item => actions(item.id)} />
      </Card>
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
