import { Activity, Archive, LayoutDashboard, Bot, ChevronRight, FolderGit2, GitBranch, ListTodo, MessageSquareText, ThumbsUp, Workflow } from 'lucide-react';
import { taskListUrl } from '../taskUrls';
import { Link, useLocation } from 'react-router';
import { useNavigation } from '../navigation';
import { TaskRow } from './TaskRow';
import { workspaceLabel } from '../workspaceLabel';
import { pullStateClass, usePullRequestIndex } from '../usePullRequestIndex';
import { pullRequestSummary } from '../pullRequestStatus';

const isWaiting = (task: { status: string; archived_at?: string | null }) => task.status === 'waiting_input' && !task.archived_at;

export function RepositorySidebar() {
  const { data, error, expanded, toggle, selected, selectedId } = useNavigation();
  const { pathname, search } = useLocation();
  const pullIndex = usePullRequestIndex((data?.repositories || []).map(repository => repository.repository_id));
  const tasks = [...(data?.tasks || [])];
  if (selectedId && selected.data?.task.task_id === selectedId && !selected.data.task.archived_at
    && data?.workspaces.some(workspace => workspace.workspace_id === selected.data?.task.workspace_id)
    && !tasks.some(t => t.task_id === selectedId)) tasks.unshift(selected.data.task);
  const selectedTask = tasks.find(task => task.task_id === selectedId);
  const contextWorkspace = data?.workspaces.find(workspace => workspace.workspace_id === selectedTask?.workspace_id || pathname === `/workspaces/${workspace.workspace_id}`);
  const repositoryId = pathname.startsWith('/repositories/') ? pathname.slice('/repositories/'.length) : contextWorkspace?.repository_id || new URLSearchParams(search).get('repository_id');
  const waiting = tasks.filter(isWaiting);
  const archive = search.includes('tab=archive');
  const current = (path: string) => pathname === path || (path !== '/' && pathname.startsWith(`${path}/`)) ? 'page' as const : undefined;

  return <aside className="repository-sidebar">
    <Link className="brand" to="/"><span className="brand-mark" aria-hidden="true">O</span>Orchestrator</Link>
    <nav aria-label="Task navigation" className="sidebar-scroll">
      <div className="task-tabs" role="group" aria-label="Task lists">
        <Link to={taskListUrl(repositoryId)} aria-current={pathname === '/tasks' && !archive ? 'page' : undefined}><ListTodo aria-hidden="true" />Tasks</Link>
        <Link to={taskListUrl(repositoryId, true)} aria-current={archive ? 'page' : undefined}><Archive aria-hidden="true" />Archive</Link>
      </div>

      {!!waiting.length && <section className="sidebar-section" aria-labelledby="sidebar-waiting">
        <h2 id="sidebar-waiting" className="sidebar-label">Waiting for you <span className="sidebar-count attention">{waiting.length}</span></h2>
        {waiting.map(task => <TaskRow key={task.task_id} task={task} selected={task.task_id === selectedId} compact />)}
      </section>}

      <section className="sidebar-section" aria-labelledby="sidebar-repositories">
        <h2 id="sidebar-repositories" className="sidebar-label">Repositories</h2>
        {!data && !error && <p role="status" className="sidebar-note">Loading repositories…</p>}
        {data?.repositories.length === 0 && <p className="sidebar-note">No repositories yet. <Link to="/repositories">Add one</Link></p>}
        {data?.repositories.map(repository => {
          const workspaces = data.workspaces.filter(w => w.repository_id === repository.repository_id);
          const repoTasks = tasks.filter(t => workspaces.some(w => w.workspace_id === t.workspace_id));
          const active = repoTasks.some(t => t.task_id === selectedId);
          const open = expanded[repository.repository_id] !== false;
          const repoWaiting = repoTasks.filter(isWaiting).length;
          return <section className={`repository-group ${active ? 'has-selection' : ''}`} key={repository.repository_id} aria-label={repository.name}>
            <div className="tree-row repository-row">
              <button type="button" className="tree-toggle" aria-expanded={open} aria-label={`${open ? 'Collapse' : 'Expand'} ${repository.name}`} onClick={() => toggle(repository.repository_id)}><ChevronRight aria-hidden="true" /></button>
              <Link to={`/repositories/${repository.repository_id}`} aria-current={current(`/repositories/${repository.repository_id}`)} title={repository.name}>
                <FolderGit2 aria-hidden="true" className="tree-icon" /><span className="tree-label">{repository.name}</span>
                {!open && repoWaiting > 0 && <span className="sidebar-count attention" aria-label={`${repoWaiting} waiting`}>{repoWaiting}</span>}
              </Link>
            </div>
            {workspaces.map(workspace => {
              const group = tasks.filter(t => t.workspace_id === workspace.workspace_id);
              const hasSelected = group.some(t => t.task_id === selectedId);
              if (!open && !hasSelected) return null;
              const key = `workspace:${workspace.workspace_id}`;
              const workspaceOpen = open && expanded[key] !== false;
              const label = workspaceLabel(workspace);
              const branch = workspace.branch || 'Detached HEAD';
              const detail = [label !== branch && branch, workspace.status !== 'active' && workspace.status].filter(Boolean).join(' · ');
              const visible = workspaceOpen ? group : group.filter(t => t.task_id === selectedId);
              const wsWaiting = group.filter(isWaiting).length;
              return <section className="workspace-group" key={workspace.workspace_id} aria-label={label}>
                <div className="tree-row workspace-row">
                  <button type="button" className="tree-toggle" aria-expanded={workspaceOpen} aria-label={`${workspaceOpen ? 'Collapse' : 'Expand'} ${label}`} onClick={() => toggle(key)}><ChevronRight aria-hidden="true" /></button>
                  <Link to={`/workspaces/${workspace.workspace_id}`} aria-current={current(`/workspaces/${workspace.workspace_id}`)} title={`${label} · ${branch} · ${workspace.path}`}>
                    <GitBranch aria-hidden="true" className="tree-icon" />
                    <span className="tree-label">{label}{detail && <small>{detail}</small>}</span>
                    {(() => {
                      const pull = workspace.branch ? pullIndex[repository.repository_id]?.find(item => item.head === workspace.branch && !item.cross_repository) : undefined;
                      return pull && <span className={`pr-dot is-${pullStateClass(pull)}`} title={pullRequestSummary(pull)} role="img" aria-label={pullRequestSummary(pull)} />;
                    })()}
                    {!workspaceOpen && wsWaiting > 0 && <span className="sidebar-count attention" aria-label={`${wsWaiting} waiting`}>{wsWaiting}</span>}
                    {!workspaceOpen && !wsWaiting && group.length > 0 && <span className="sidebar-count" aria-label={`${group.length} tasks`}>{group.length}</span>}
                  </Link>
                </div>
                {visible.length > 0 && <div className="tree-children">{visible.map(task => <TaskRow key={task.task_id} task={task} selected={task.task_id === selectedId} compact />)}</div>}
                {workspaceOpen && group.length === 0 && <p className="tree-children sidebar-note">{workspace.status === 'active' ? 'No tasks yet' : 'No recent tasks'}</p>}
              </section>;
            })}
            {open && workspaces.length === 0 && <p className="tree-children sidebar-note">No worktrees yet</p>}
          </section>;
        })}
      </section>

      {error && <p role="alert" className="error sidebar-note">{error} · {data ? 'Showing saved navigation. Retrying automatically.' : 'Retrying automatically.'}</p>}
      {selected.error && <p role="alert" className="error sidebar-note">Selected task: {selected.error} · Retrying automatically.</p>}
    </nav>
    <nav aria-label="Application" className="secondary-navigation">
      <Link to="/" aria-current={current('/')}><LayoutDashboard aria-hidden="true" />Overview</Link>
      <Link to="/repositories" aria-current={current('/repositories')}><FolderGit2 aria-hidden="true" />Repositories</Link>
      <Link to="/profiles" aria-current={current('/profiles')}><Bot aria-hidden="true" />Agents</Link>
      <Link to="/workflows" aria-current={current('/workflows')}><Workflow aria-hidden="true" />Workflows</Link>
      <Link to="/rated-workflows" aria-current={current('/rated-workflows')}><ThumbsUp aria-hidden="true" />Rated workflows</Link>
      <Link to="/feedback" aria-current={current('/feedback')}><MessageSquareText aria-hidden="true" />Feedback loop</Link>
      <Link to="/monitor" aria-current={current('/monitor')}><Activity aria-hidden="true" />Service monitor</Link>
    </nav>
  </aside>;
}
