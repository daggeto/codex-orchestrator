import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { useGeneralChat } from '../assistant/useWorkspaceChat';
import { DevSetupSheet } from '../components/DevSetupSheet';
import { WorkspaceDesignSystem } from '../components/WorkspaceDesignSystem';
import { designSystemApi } from '../designSystem';
import { TaskComposer } from '../components/TaskComposer';
import { StartTask } from '../components/StartTask';
import { TaskRow } from '../components/TaskRow';
import { PullRequestList } from '../components/PullRequestList';
import { WorktreeInstance, useWorktreeInstance } from '../components/WorktreeInstance';
import { WorkspaceActionsMenu } from '../components/WorkspaceActionsMenu';
import { RemovalStatus, useWorkspaceRemoval } from '../components/RemoveWorkspace';
import { MergeNotice } from '../components/MergeNotice';
import { GitDetails } from '../components/GitDetails';
import { PushMain } from '../components/PushMain';
import { MissionList } from '../components/MissionList';
import { workspaceLabel } from '../workspaceLabel';
import { useNavigation } from '../navigation';
import { relativeTime } from '../relativeTime';
import { useResource } from '../useResource';
import { useWorkspaceMerge } from '../useWorkspaceMerge';
import { useWorkspaceTasks } from '../useWorkspaceTasks';
import { dirtySummary, groupTasks, mergeNoticeState, workspaceStatusLabel, workspaceStatusTone } from '../workspaceHub';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { Notice } from '../components/ui/Notice';
import { EmptyState } from '../components/ui/EmptyState';
import { Disclosure } from '../components/ui/Disclosure';
import { Separator } from '../components/ui/primitives/separator';
import type { DesignSystemResponse, WorkspaceRecord } from '../types';

export function WorkspacePage() {
  const { workspaceId } = useParams();
  return <WorkspaceDetails key={workspaceId} workspaceId={workspaceId || ''} />;
}

function WorkspaceDetails({ workspaceId }: { workspaceId: string }) {
  const merge = useWorkspaceMerge(workspaceId);
  const { data, error } = useResource<{ workspace: WorkspaceRecord }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`);
  const workspace = data?.workspace;
  const designSystem = useResource<DesignSystemResponse>(workspace ? designSystemApi(workspace.repository_id, workspaceId) : null, 15000);
  const navigation = useNavigation();
  const tasks = useWorkspaceTasks(workspace);
  const instance = useWorktreeInstance(workspaceId, workspace?.kind === 'worktree' && workspace.status !== 'archived');
  const removalDisabled = !!error || merge.busy || ['merging', 'merge_recovery_required'].includes(workspace?.status || '');
  const removal = useWorkspaceRemoval(workspace, removalDisabled, workspaceId);
  const [setupSheet, setSetupSheet] = useState(false);
  const [gitOpen, setGitOpen] = useState(false);
  const gitContent = useRef<HTMLDivElement>(null);
  function showDetails() { setGitOpen(true); requestAnimationFrame(() => { gitContent.current?.focus(); gitContent.current?.scrollIntoView({ block: 'nearest' }); }); }
  useGeneralChat(workspace);
  if (!workspace) return <ResourceState error={!!error}>{error || (data ? 'Workspace not found' : 'Loading workspace…')}</ResourceState>;
  const repository = navigation.data?.repositories.find(item => item.repository_id === workspace.repository_id);
  const siblings = navigation.data?.workspaces.filter(item => item.repository_id === workspace.repository_id) || [];
  const main = siblings.find(item => item.kind === 'main');
  const backToMain = main ? `/workspaces/${encodeURIComponent(main.workspace_id)}` : `/repositories/${encodeURIComponent(workspace.repository_id)}`;
  const worktrees = siblings.filter(item => item.kind === 'worktree' && item.status !== 'archived');
  const dirty = dirtySummary(workspace, merge.eligibility.data);
  const notice = mergeNoticeState(workspace, merge);
  const hasRemovalStatus = !!removal.removal || !removal.durable || !!removal.error || !!removal.status.error;
  const label = workspaceLabel(workspace);
  const worktreeLinks = <section><h2>Worktrees</h2>{worktrees.length ? worktrees.slice(0, 5).map(item => <Link className="workspace-link" key={item.workspace_id} to={`/workspaces/${encodeURIComponent(item.workspace_id)}`}><span>{workspaceLabel(item)}</span><Badge variant={workspaceStatusTone(item.status)}>{workspaceStatusLabel(item.status)}</Badge></Link>) : <p className="muted">No worktrees.</p>}{worktrees.length > 5 && <Link to={`/repositories/${encodeURIComponent(workspace.repository_id)}`}>Show all</Link>}</section>;
  return <>
    <PageHeader eyebrow={<><Link to={`/repositories/${encodeURIComponent(workspace.repository_id)}`}>{repository?.name || 'Repository'}</Link> › {workspace.branch || 'main'}</>}
      title={label} titleHint={label} titleClassName={`${workspace.kind === 'worktree' ? 'is-mono ' : ''}page-title-truncate`}
      description={workspace.kind === 'worktree' ? `from main${dirty.count > 0 ? ` · ${dirty.count} uncommitted` : ''}` : workspace.branch || 'main'}
      actions={<><Badge variant={workspaceStatusTone(workspace.status)}>{workspaceStatusLabel(workspace.status)}</Badge><WorkspaceActionsMenu workspace={workspace} removal={removal} removalDisabled={removalDisabled} dirtyCount={dirty.count} /></>} />
    {error && <ResourceState error>{error} · Workspace details may be stale.</ResourceState>}
    {hasRemovalStatus ? <RemovalStatus removal={removal} backToMain={backToMain} /> : <MergeNotice workspace={workspace} merge={merge} stale={!!error} showDetails={showDetails} backToMain={backToMain} testUrl={instance.data?.state === 'running' ? instance.data.url : undefined} />}
    <div className="workspace-hub"><div className="workspace-main">
      {workspace.status === 'active' && <StartTask workspace={workspace}><TaskComposer workspace={workspace} stale={!!error} afterSubmit="stay" onSubmitted={tasks.refresh} submitVariant={!hasRemovalStatus && ['eligible', 'failed'].includes(notice) ? 'secondary' : 'primary'} /></StartTask>}
      {tasks.loading && <ResourceState>Loading tasks…</ResourceState>}
      {tasks.error && <Notice tone="danger" title="Couldn't load tasks." action={<Button onClick={tasks.refresh}>Retry</Button>}>{tasks.error}</Notice>}
      {!tasks.loading && !tasks.error && !tasks.tasks.length && <EmptyState title={workspace.kind === 'worktree' ? 'No tasks in this worktree yet. Describe one above.' : 'No tasks in this checkout yet. Describe one above.'} />}
      {groupTasks(tasks.tasks).map(group => <section key={group.label}><h2 className="task-group-label">{group.label} <span>{group.tasks.length}</span></h2>{group.tasks.map(task => {
        const taskWorkspace = navigation.data?.workspaces.find(item => item.workspace_id === task.workspace_id);
        const touched = task.updated_at || task.completed_at || task.created_at;
        return <TaskRow key={task.task_id} task={task} workspace={workspace.kind === 'main' && taskWorkspace ? workspaceLabel(taskWorkspace) : undefined} time={{ label: relativeTime(touched), iso: touched }} />;
      })}</section>)}
      {tasks.hasMore && <Button disabled={tasks.loadingMore} onClick={() => void tasks.loadMore()}>Show 20 more</Button>}
    </div><aside className="workspace-side" aria-label="Checkout facts">
      {workspace.kind === 'main' ? <><PushMain workspaceId={workspaceId} disabled={!!error} /><Separator /><MissionList repositoryId={workspace.repository_id} /><Separator />{worktreeLinks}<Separator /></> : <><section><h2>Main checkout</h2><Link to={backToMain}>{main ? workspaceLabel(main) : 'Main checkout'}</Link></section><Separator /></>}
      <section><h2>Branch</h2><code>{workspace.branch || 'Detached HEAD'}</code>{workspace.kind === 'worktree' && <p className="muted">Merges into main</p>}</section>
      {workspace.kind === 'worktree' && <><Separator /><section><h2>Changes</h2><p className="muted">{dirty.known ? `${dirty.count} uncommitted files` : 'No change summary available.'}</p>{dirty.paths.slice(0, 3).map((path, index) => <p key={`${index}:${path}`}><code>{path}</code></p>)}{dirty.count > 0 && <Button variant="ghost" onClick={showDetails}>Show all {dirty.count} files</Button>}</section></>}
      {workspace.status !== 'archived' && <><Separator /><PullRequestList repositoryId={workspace.repository_id} branch={workspace.branch || undefined} title="Pull requests" /></>}
      {workspace.kind === 'worktree' && workspace.status !== 'archived' && <><Separator /><section><h2>Test instance</h2><WorktreeInstance workspace={workspace} disabled={!!error || workspace.status !== 'active'} resource={instance} onOpenEditor={() => setSetupSheet(true)} /></section></>}
      <WorkspaceDesignSystem kind={workspace.kind} repositoryId={workspace.repository_id} workspaceId={workspaceId} response={designSystem.data} />
      {workspace.kind === 'worktree' && <><Separator />{worktreeLinks}</>}
      <Separator /><Disclosure title="Git details" open={gitOpen} onOpenChange={setGitOpen} contentRef={gitContent}><GitDetails workspace={workspace} merge={merge} stale={!!error} /></Disclosure>
    </aside></div>
    {setupSheet && workspace.kind === 'worktree' && workspace.status === 'active' && <DevSetupSheet workspaceId={workspaceId} checkout={workspace.path} running={instance.data?.state === 'running'} onClose={() => setSetupSheet(false)} onSaved={instance.refresh} />}
  </>;
}
