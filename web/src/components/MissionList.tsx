import { Link } from 'react-router';
import { useResource } from '../useResource';
import { Badge } from './ui/Badge';
import type { BadgeStatus } from './ui/Badge';
import type { MissionSummary } from '../types';

/** What a mission needs from you at a glance: failed steps first, then progress. */
function missionBadge(mission: MissionSummary): { label: string; tone: BadgeStatus } {
  const { done = 0, blocked = 0, running = 0 } = mission.counts;
  if (mission.status === 'done') return { label: 'Done', tone: 'done' };
  if (blocked) return { label: `${blocked} failed`, tone: 'danger' };
  if (running) return { label: 'Running', tone: 'running' };
  return { label: `${done} of ${mission.steps}`, tone: 'idle' };
}

/** The repository's missions, shown on the main checkout page. */
export function MissionList({ repositoryId }: { repositoryId: string }) {
  const { data, error } = useResource<MissionSummary[]>(`/api/repositories/${encodeURIComponent(repositoryId)}/missions`, 15000);
  const active = data?.filter(mission => mission.status !== 'done') || [];
  const done = data?.filter(mission => mission.status === 'done') || [];
  const row = (mission: MissionSummary) => {
    const badge = missionBadge(mission);
    return <Link className="workspace-link" key={mission.mission_id} to={`/missions/${encodeURIComponent(mission.mission_id)}`}>
      <span>{mission.title}<small className="muted">{mission.counts.done || 0} of {mission.steps} steps done</small></span>
      <Badge variant={badge.tone}>{badge.label}</Badge>
    </Link>;
  };
  return <section className="mission-list"><h2>Missions</h2>
    {error && <p role="alert" className="error">{error}</p>}
    {!data && !error && <p className="muted">Loading missions…</p>}
    {data && !data.length && <p className="muted">No missions. Start one from the Interviewer chat.</p>}
    {active.map(row)}
    {!!done.length && <details><summary className="muted">{done.length} done</summary>{done.map(row)}</details>}
  </section>;
}
