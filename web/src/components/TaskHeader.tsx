import { useState } from 'react';
import { Menu } from '@base-ui/react/menu';
import { Ellipsis, MessageSquare } from 'lucide-react';
import type { TaskRecord, WorkspaceRecord } from '../types';
import { useAssistant } from '../assistant/AssistantProvider';
import { OpenTerminalButton } from '../terminal/TerminalPanel';
import { relativeTime } from '../relativeTime';
import { TaskBreadcrumb } from './TaskContext';
import { TaskPullRequest } from './TaskPullRequest';
import { problemStatus } from './TaskRow';
import { Badge, statusVariant } from './ui/Badge';
import { Button } from './ui/Button';

export interface TaskMenuItem { label: string; onClick: () => void; disabled?: boolean; danger?: boolean }
export function TaskHeader({ task, workspace, status, stage, menu }: { task: TaskRecord; workspace?: WorkspaceRecord; status: string; stage: string; menu: TaskMenuItem[] }) {
  const assistant = useAssistant();
  const [copied, setCopied] = useState('');
  const started = relativeTime(task.created_at);
  async function copyId() {
    try { await navigator.clipboard.writeText(task.task_id); setCopied('Task ID copied.'); }
    catch { setCopied(`Couldn't copy. The task ID is ${task.task_id}.`); }
  }
  return <header className="task-header">
    <div className="task-header-main">
      <TaskBreadcrumb task={task} />
      <h1>{task.title.replace(/^#+\s*/, '')}</h1>
      <div className="task-header-status" id="task-status" tabIndex={-1} role="status" aria-live="polite" aria-atomic="true">
        <Badge variant={problemStatus(status) ? 'danger' : statusVariant(task.status)}>{status}</Badge>
        {task.archived_at && <Badge variant="idle">Archived</Badge>}
        {stage && stage !== status && <span>{stage}</span>}
        {started && <time dateTime={task.created_at} title={new Date(task.created_at).toLocaleString()}>Started {started === 'now' ? 'just now' : /^\d+[mhd]$/.test(started) ? `${started} ago` : started}</time>}
      </div>
      <TaskPullRequest task={task} workspace={workspace} />
      {copied && <p className="muted" role="status">{copied}</p>}
    </div>
    <div className="task-header-actions" role="toolbar" aria-label="Task tools">
      <OpenTerminalButton workspaceId={task.workspace_id} title={task.title.length > 40 ? `${task.title.slice(0, 39)}…` : task.title}
        disabled={workspace?.available === false || ['archiving', 'archived'].includes(workspace?.status || '')} />
      <Button onClick={() => assistant.open(`chat:task:${task.task_id}`)}><MessageSquare aria-hidden="true" /> Task chat</Button>
      <Menu.Root>
        <Menu.Trigger render={<Button aria-label="More task actions" size="icon" />}><Ellipsis aria-hidden="true" /></Menu.Trigger>
        <Menu.Portal><Menu.Positioner align="end" sideOffset={6} className="shell-menu-positioner"><Menu.Popup className="shell-menu-popup">
          {menu.map(item => <Menu.Item key={item.label} className={`shell-menu-item ${item.danger ? 'is-danger' : ''}`} disabled={item.disabled} onClick={item.onClick}>{item.label}</Menu.Item>)}
          <Menu.Item className="shell-menu-item" onClick={() => void copyId()}>Copy task ID</Menu.Item>
        </Menu.Popup></Menu.Positioner></Menu.Portal>
      </Menu.Root>
    </div>
  </header>;
}
