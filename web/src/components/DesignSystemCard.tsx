import { Link } from 'react-router';
import { useAppearance } from '../appearance';
import { designSystemApi, designSystemPath, isColor, tokenValue } from '../designSystem';
import { useResource } from '../useResource';
import type { DesignSystemResponse } from '../types';
import { Badge, statusVariant } from './ui/Badge';
import { Card } from './ui/Card';
import { buttonVariants } from './ui/primitives/button';

const SWATCHES = 10;

export function formatChange(at?: string) {
  if (!at) return '';
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? at : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

/** Short summary of the repository design system for the repository page. */
export function DesignSystemCard({ repositoryId }: { repositoryId: string }) {
  const { data, error } = useResource<DesignSystemResponse>(designSystemApi(repositoryId), 15000);
  const { theme } = useAppearance();
  const system = data?.design_system;
  const tasks = data?.tasks || [];
  const page = designSystemPath(repositoryId);
  return <Card className="design-system-card" aria-labelledby="design-system-card-title">
    <div className="design-system-card-head">
      <h2 id="design-system-card-title">{system ? system.title : 'Design system'}</h2>
      {system && <Link to={page}>View design system</Link>}
    </div>
    {!data && !error && <p className="muted">Looking for a design system…</p>}
    {error && !data && <p role="alert" className="error">Couldn't load the design system: {error}</p>}
    {data && !system && <>
      <p className="muted">No design system yet. The design interviewer uses the code and general design practice.</p>
      <Link className={buttonVariants()} to={page}>Create design system</Link>
    </>}
    {system && <>
      {system.error && <p role="alert" className="error">{system.error}</p>}
      {system.last_change?.at && <p className="design-system-meta">Updated {formatChange(system.last_change.at)}{system.last_change.by ? ` by ${system.last_change.by}` : ''} · <code>{system.path}/</code></p>}
      {system.summary.text && <p>{system.summary.text}</p>}
      {system.summary.principles.length > 0 && <ol className="design-system-principles">
        {system.summary.principles.slice(0, 3).map(item => <li key={item}>{item.replace(/\*\*/g, '')}</li>)}
      </ol>}
      {!!system.tokens.color?.length && <ul className="design-system-swatches" aria-label="Color tokens">
        {system.tokens.color.map(token => ({ token, value: tokenValue(token, theme) })).filter(item => isColor(item.value)).slice(0, SWATCHES)
          .map(({ token, value }) => <li key={token.name} title={`${token.name} ${value}`} style={{ background: value }} />)}
      </ul>}
      <p className="design-system-meta">{system.counts.colors} colors · {system.counts.type} type styles · {system.counts.components} components</p>
    </>}
    {tasks.map(task => <p key={task.task_id} className="design-system-task">
      <Badge variant={statusVariant(task.status)}>{task.phase || task.status}</Badge>
      <Link to={`/tasks/${encodeURIComponent(task.task_id)}`}>{task.title}</Link>
    </p>)}
  </Card>;
}
