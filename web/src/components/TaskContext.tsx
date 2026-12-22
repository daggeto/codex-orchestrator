import type { ReactNode } from 'react';
import { Breadcrumb, BreadcrumbList, BreadcrumbItem, BreadcrumbLink, BreadcrumbSeparator } from './ui/primitives/breadcrumb';
import { Button } from './ui/Button';
import { workspaceLabel } from '../workspaceLabel';
import { Link } from 'react-router';
import { useNavigation } from '../navigation';
import type { OwnedAgent, TaskRecord } from '../types';
import { Badge, statusVariant } from './ui/Badge';
import { Disclosure } from './ui/Disclosure';
import { MessageContent } from './MessageContent';
import { problemStatus, taskStatus } from './TaskRow';
import { TaskPullRequest } from './TaskPullRequest';
export function TaskBreadcrumb({ task, title }: { task: TaskRecord; title?: string }) {
  const { data } = useNavigation();
  const workspace = data?.workspaces.find(w => w.workspace_id === task.workspace_id);
  const repository = data?.repositories.find(r => r.repository_id === workspace?.repository_id);
  return <Breadcrumb className="context-breadcrumb"><BreadcrumbList>{repository && <><BreadcrumbItem><BreadcrumbLink render={<Link to={`/repositories/${repository.repository_id}`} />}>{repository.name}</BreadcrumbLink></BreadcrumbItem><BreadcrumbSeparator /></>}<BreadcrumbItem><BreadcrumbLink render={<Link to={`/workspaces/${task.workspace_id}`} />}>{workspace ? workspaceLabel(workspace) : 'Worktree'}</BreadcrumbLink></BreadcrumbItem>{title && <><BreadcrumbSeparator /><BreadcrumbItem><BreadcrumbLink render={<Link to={`/tasks/${encodeURIComponent(task.task_id)}`} />}>{task.title.replace(/^#+\s*/, '')}</BreadcrumbLink></BreadcrumbItem></>}</BreadcrumbList></Breadcrumb>;
}
export function TaskContext({ task, title, stage, obligation, actions, status = taskStatus(task), next, reason, progress, cause, primary }: { task: TaskRecord; title?: string; stage?: string; obligation?: string; actions?: ReactNode; status?: string; next?: string; reason?: string; progress?: string; cause?: { line: string; full?: string; fix: string }; primary?: ReactNode }) {
  const short = reason && reason.length > 240 ? `${reason.slice(0, 239)}…` : reason;
  const { data } = useNavigation();
  const workspace = data?.workspaces.find(w => w.workspace_id === task.workspace_id);
  return <header className="task-context"><TaskBreadcrumb task={task} title={title} /><h1>{(title || task.title).replace(/^#+\s*/, '')}</h1><TaskPullRequest task={task} workspace={workspace} />{obligation ? <div className="task-status-block" id="task-status" tabIndex={-1}>
    <div className="task-state" role="status" aria-live="polite" aria-atomic="true">
      <Badge variant={problemStatus(status) ? 'danger' : statusVariant(task.status)}>{status}</Badge>
      <span>{stage ?? task.phase}</span>{task.archived_at && <Badge variant="idle">Archived</Badge>}
      <p className="task-obligation">{obligation}</p>{short && <p className="task-reason"><strong>Why:</strong> {short}</p>}{next && <p className="task-next">{next}</p>}
    </div>
    {(cause || progress) && <Disclosure title="Failure details">
      {cause && <><p><strong>Recorded cause:</strong></p><MessageContent text={cause.full ?? cause.line} /></>}
      {progress && <p><strong>Progress kept:</strong> {progress}</p>}
      {cause && <p><strong>Recommended fix:</strong> {cause.fix}</p>}
      {reason && short !== reason && <><p><strong>Full reason:</strong></p><MessageContent text={reason} /></>}
    </Disclosure>}
    {primary}{actions}
  </div> : <><div className="task-state" role="status" aria-live="polite" aria-atomic="true"><Badge variant={problemStatus(status) ? 'danger' : statusVariant(task.status)}>{status}</Badge><span>{stage ?? task.phase}</span>{task.archived_at && <Badge variant="idle">Archived</Badge>}</div>{actions}</>}</header>;
}
export function ParticipantStrip({ agents, taskId, selected, onSelect }: { agents: OwnedAgent[]; taskId: string; selected?: string; onSelect?: (id: string) => void }) {
  return <nav className="participant-strip" aria-label="Task participants">{agents.map(agent => <div className="participant" key={agent.agent_id}>{onSelect ? <Button aria-pressed={selected === agent.agent_id} onClick={() => onSelect(agent.agent_id)}><span aria-hidden="true">◉</span> {agent.role}<small>{agent.activity?.state === 'working' ? 'Working' : agent.status}</small></Button> : <Link aria-current={selected === agent.agent_id ? 'page' : undefined} to={`/agents/${agent.agent_id}?task_id=${encodeURIComponent(taskId)}`}>{agent.role}</Link>}{onSelect && <Link className="participant-detail" aria-label={`Open ${agent.role} agent details`} to={`/agents/${agent.agent_id}?task_id=${encodeURIComponent(taskId)}`}>↗</Link>}</div>)}</nav>;
}
