import { useState } from 'react';
import { Menu } from '@base-ui/react/menu';
import { matchPath, useLocation } from 'react-router';
import { EllipsisVertical } from 'lucide-react';
import { post } from '../api';
import { useAppearance } from '../appearance';
import { useNavigation } from '../navigation';
import { useBackend } from './BackendControls';
import { Button } from './ui/Button';

/** The worktree the current page is about: a workspace page, or a task or agent page's task workspace. */
function useCurrentWorktree() {
  const { pathname } = useLocation();
  const navigation = useNavigation();
  const workspaceId = matchPath('/workspaces/:workspaceId', pathname)?.params.workspaceId
    ?? (navigation.selectedId ? navigation.selected.data?.task.workspace_id : undefined);
  const workspace = navigation.data?.workspaces.find(item => item.workspace_id === workspaceId);
  return workspace?.kind === 'worktree' && workspace.status !== 'archived' ? workspace : undefined;
}

export function ShellMenu() {
  const { theme, toggleTheme } = useAppearance();
  const backend = useBackend();
  const worktree = useCurrentWorktree();
  const [terminalBusy, setTerminalBusy] = useState(false);
  const [terminalError, setTerminalError] = useState('');
  async function openTerminal() {
    if (!worktree) return;
    setTerminalBusy(true);
    setTerminalError('');
    try { await post(`/api/workspaces/${encodeURIComponent(worktree.workspace_id)}/terminal`, {}, 20000); }
    catch (reason) { setTerminalError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setTerminalBusy(false); }
  }
  const { state, busy } = backend;
  const error = terminalError || backend.error || backend.connectionError;
  // Failed startup checks put their output after the first line.
  const [headline, ...details] = error.split('\n');
  return <div className="shell-menu">
    {error && <div className="shell-menu-error" role="alert">{headline}
      {details.length > 0 && <details><summary>Details</summary><pre className="shell-menu-error-details">{details.join('\n')}</pre></details>}
    </div>}
    <Menu.Root>
      <Menu.Trigger render={<Button aria-label="Open menu" aria-busy={!!busy || terminalBusy} />}>
        <span className={`backend-dot ${state || 'unavailable'}`} aria-hidden="true" /><EllipsisVertical aria-hidden="true" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner align="end" sideOffset={6} className="shell-menu-positioner">
          <Menu.Popup className="shell-menu-popup">
            {worktree && <>
              <Menu.Item className="shell-menu-item" disabled={terminalBusy || worktree.available === false} onClick={() => void openTerminal()}>
                {terminalBusy ? 'Opening iTerm2…' : 'Open worktree in iTerm2'}
              </Menu.Item>
              <Menu.Separator className="shell-menu-separator" />
            </>}
            <Menu.Group>
              <Menu.GroupLabel className="shell-menu-label" role="status">Backend: {backend.label}</Menu.GroupLabel>
              <Menu.Item className="shell-menu-item" disabled={!!busy || !state} onClick={() => void backend.act(state === 'stopped' ? 'start' : 'stop')}
                title={state === 'stopped' ? 'Run startup checks, then start the backend' : 'Stop the backend after running agent turns finish'}>
                {state === 'stopped' ? 'Start backend' : 'Stop backend'}
              </Menu.Item>
              <Menu.Item className="shell-menu-item" disabled={!!busy || !state || state === 'stopped'} onClick={() => void backend.act('restart')}
                title="Run startup checks, wait for running agent turns, then restart the backend">Restart backend</Menu.Item>
              {backend.forceable && state !== 'stopped' && <Menu.Item className="shell-menu-item" disabled={!!busy}
                onClick={() => void backend.act(backend.forceable!, true)} title="Interrupt running agent turns now">
                {backend.forceable === 'restart' ? 'Force restart (interrupts tasks)' : 'Force stop (interrupts tasks)'}
              </Menu.Item>}
            </Menu.Group>
            <Menu.Separator className="shell-menu-separator" />
            <Menu.Item className="shell-menu-item" onClick={toggleTheme}>{theme === 'dark' ? 'Light mode' : 'Dark mode'}</Menu.Item>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  </div>;
}
