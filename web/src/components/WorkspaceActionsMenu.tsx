import { useRef, useState } from 'react';
import { Menu } from '@base-ui/react/menu';
import { EllipsisVertical } from 'lucide-react';
import { useNavigate } from 'react-router';
import { useTerminalTabs } from '../terminal/terminalTabs';
import { workspaceLabel } from '../workspaceLabel';
import type { WorkspaceRecord } from '../types';
import { Button } from './ui/Button';
import { RemoveWorkspaceDialog, type useWorkspaceRemoval } from './RemoveWorkspace';

export function WorkspaceActionsMenu({ workspace, removal, removalDisabled, dirtyCount }: {
  workspace: WorkspaceRecord; removal: ReturnType<typeof useWorkspaceRemoval>; removalDisabled: boolean; dirtyCount: number;
}) {
  const terminals = useTerminalTabs();
  const navigate = useNavigate();
  const trigger = useRef<HTMLButtonElement>(null);
  const [copyStatus, setCopyStatus] = useState('');
  const removable = workspace.kind === 'worktree' && !['archiving', 'archived'].includes(workspace.status);
  return <><span role="status" className="muted">{copyStatus}</span><Menu.Root>
    <Menu.Trigger ref={trigger} render={<Button variant="ghost" aria-label="Checkout actions" />}><EllipsisVertical aria-hidden="true" /></Menu.Trigger>
    <Menu.Portal><Menu.Positioner align="end" sideOffset={6} className="shell-menu-positioner"><Menu.Popup className="shell-menu-popup">
      <Menu.Item className="shell-menu-item" disabled={workspace.available === false || ['archiving', 'archived'].includes(workspace.status)} onClick={() => terminals.openFor(workspace.workspace_id, workspaceLabel(workspace))}>Open terminal</Menu.Item>
      {workspace.status === 'active' && <Menu.Item className="shell-menu-item" onClick={() => navigate(`/workspaces/${encodeURIComponent(workspace.workspace_id)}/design`)}>Design brief</Menu.Item>}
      <Menu.Item className="shell-menu-item" onClick={async () => { try { await navigator.clipboard.writeText(workspace.path); setCopyStatus('Path copied'); } catch { setCopyStatus("Couldn't copy the path."); } }}>Copy path</Menu.Item>
      {removable && <><Menu.Separator className="shell-menu-separator" /><Menu.Item className="shell-menu-item is-danger" disabled={removalDisabled || removal.blocked} onClick={() => removal.setOpen(true)}>Remove worktree</Menu.Item></>}
    </Menu.Popup></Menu.Positioner></Menu.Portal>
  </Menu.Root>{removable && <RemoveWorkspaceDialog workspace={workspace} disabled={removalDisabled} removal={removal} dirtyCount={dirtyCount} finalFocus={trigger} />}</>;
}
