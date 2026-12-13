import { useEffect, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { Menu } from '@base-ui/react/menu';
import { History, PanelRightClose, Plus, Skull, SquareTerminal, X } from 'lucide-react';
import { useNavigation } from '../navigation';
import { workspaceLabel } from '../workspaceLabel';
import { Button } from '../components/ui/Button';
import { WorktreeTerminal } from './WorktreeTerminal';
import type { TerminalReady, TerminalStatus } from './WorktreeTerminal';
import { listTerminalSessions, MIN_WIDTH, useTerminalTabs } from './terminalTabs';
import type { TerminalSessionInfo, TerminalTab } from './terminalTabs';

/** Toolbar control that shows or hides the panel while tabs exist. */
export function TerminalToggle() {
  const terminals = useTerminalTabs();
  const navigation = useNavigation();
  const reconciled = !!navigation.data || !!navigation.error;
  if (!reconciled || (!terminals.tabs.length && !terminals.closed.length)) return null;
  return <Button className="terminal-toggle" aria-pressed={terminals.open} title={terminals.open ? 'Hide terminals' : 'Show terminals'}
    onClick={() => terminals.tabs.length ? terminals.setOpen(!terminals.open) : terminals.reopen()}>
    <SquareTerminal aria-hidden="true" /> Terminals{terminals.tabs.length ? ` (${terminals.tabs.length})` : ''}
  </Button>;
}

/** Opens (or focuses) the terminal tab for a workspace. */
export function OpenTerminalButton({ workspaceId, title, disabled }: { workspaceId: string; title: string; disabled?: boolean }) {
  const terminals = useTerminalTabs();
  return <Button disabled={disabled} title="Open a shell in this checkout in the terminal panel" onClick={() => terminals.openFor(workspaceId, title)}>
    <SquareTerminal aria-hidden="true" /> Open terminal
  </Button>;
}

interface TabState { status: TerminalStatus; info?: TerminalReady; shellTitle?: string }

export function TerminalPanel() {
  const terminals = useTerminalTabs();
  const navigation = useNavigation();
  const reconciled = !!navigation.data || !!navigation.error;
  const [states, setStates] = useState<Record<string, TabState>>({});
  const [confirmKill, setConfirmKill] = useState(false);
  const [error, setError] = useState('');
  const [sessions, setSessions] = useState<TerminalSessionInfo[] | null>(null);
  const active = terminals.tabs.find(tab => tab.id === terminals.activeId);
  const activeState = active ? states[active.id] : undefined;
  useEffect(() => { setConfirmKill(false); setError(''); }, [terminals.activeId]);
  useEffect(() => {
    if (!confirmKill) return;
    const timer = setTimeout(() => setConfirmKill(false), 4000);
    return () => clearTimeout(timer);
  }, [confirmKill]);

  const update = (id: string, patch: Partial<TabState>) =>
    setStates(previous => ({ ...previous, [id]: { ...(previous[id] ?? { status: 'connecting' }), ...patch } }));
  const labelFor = (workspaceId: string) => {
    const workspace = navigation.data?.workspaces.find(item => item.workspace_id === workspaceId);
    return workspace ? workspaceLabel(workspace) : 'Terminal';
  };

  async function kill() {
    if (!active) return;
    if (!confirmKill) { setConfirmKill(true); return; }
    setConfirmKill(false);
    try { await terminals.kill(active.id); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  function startResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const target = event.currentTarget;
    target.setPointerCapture(event.pointerId);
    const move = (moveEvent: PointerEvent) => terminals.setWidth(Math.min(window.innerWidth - 360, Math.max(MIN_WIDTH, window.innerWidth - moveEvent.clientX)));
    const end = () => { target.removeEventListener('pointermove', move); target.removeEventListener('pointerup', end); target.removeEventListener('pointercancel', end); };
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', end);
    target.addEventListener('pointercancel', end);
  }

  const known = new Set([...terminals.tabs, ...terminals.closed].map(tab => tab.id));
  const detached = (sessions || []).filter(session => !known.has(session.session_id));
  const alive = new Set((sessions || []).map(session => session.session_id));
  const hasHistory = terminals.closed.length > 0 || detached.length > 0;

  if (!terminals.tabs.length || !reconciled) return null;
  return <aside className="terminal-panel" hidden={!terminals.open} aria-label="Terminals">
    <div className="terminal-resizer" role="separator" aria-orientation="vertical" aria-label="Resize terminal panel" onPointerDown={startResize} />
    <div className="terminal-tabbar">
      <div className="terminal-tabs" role="tablist" aria-label="Terminal tabs">
        {terminals.tabs.map((tab: TerminalTab) => {
          const state = states[tab.id];
          const selected = tab.id === terminals.activeId;
          // Prefer the title the running program sets (Claude Code sets its session summary).
          const label = state?.shellTitle?.trim() || tab.title;
          return <div key={tab.id} className={`terminal-tab${selected ? ' active' : ''}`} title={`${label}${label !== tab.title ? `\n${tab.title}` : ''}${state?.info?.path ? `\n${state.info.path}` : ''}`}>
            <button type="button" role="tab" aria-selected={selected} className="terminal-tab-label" onClick={() => terminals.activate(tab.id)}
              onAuxClick={event => { if (event.button === 1) terminals.close(tab.id); }}>
              <span className={`terminal-dot ${state?.status || 'connecting'}`} aria-hidden="true" /><span className="terminal-tab-text">{label}</span>
            </button>
            <button type="button" className="terminal-tab-close" aria-label={`Close ${label}. The shell keeps running.`} title="Close tab (shell keeps running)" onClick={() => terminals.close(tab.id)}><X aria-hidden="true" /></button>
          </div>;
        })}
      </div>
      <div className="terminal-tools">
        {active && <button type="button" className="terminal-icon" title="New tab in this checkout" aria-label="New terminal tab in this checkout"
          onClick={() => terminals.openFor(active.workspaceId, active.title, { newTab: true })}><Plus aria-hidden="true" /></button>}
        <Menu.Root onOpenChange={open => { if (open) listTerminalSessions().then(result => setSessions(result.sessions)).catch(() => setSessions([])); }}>
          <Menu.Trigger render={<button type="button" className="terminal-icon" title="Reopen a closed tab (Ctrl+Shift+T)" aria-label="Reopen closed terminal tabs" />}>
            <History aria-hidden="true" />{terminals.closed.length > 0 && <span className="terminal-count">{terminals.closed.length}</span>}
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Positioner align="end" sideOffset={6} className="shell-menu-positioner">
              <Menu.Popup className="shell-menu-popup terminal-menu">
                {!hasHistory && <Menu.GroupLabel className="shell-menu-label">No closed tabs.</Menu.GroupLabel>}
                {terminals.closed.length > 0 && <Menu.Group>
                  <Menu.GroupLabel className="shell-menu-label">Closed tabs · Ctrl+Shift+T</Menu.GroupLabel>
                  {terminals.closed.map(tab => <Menu.Item key={tab.id} className="shell-menu-item" onClick={() => terminals.reopen(tab.id)}>
                    {tab.title}{sessions && <span className="muted"> · {alive.has(tab.id) ? 'running' : 'ended, starts a new shell'}</span>}
                  </Menu.Item>)}
                </Menu.Group>}
                {detached.length > 0 && <Menu.Group>
                  <Menu.Separator className="shell-menu-separator" />
                  <Menu.GroupLabel className="shell-menu-label">Other running sessions</Menu.GroupLabel>
                  {detached.map(session => <Menu.Item key={session.session_id} className="shell-menu-item" onClick={() => terminals.adopt(session, labelFor(session.workspace_id))}>
                    {labelFor(session.workspace_id)} <span className="muted">· {session.session_id.slice(0, 8)}</span>
                  </Menu.Item>)}
                </Menu.Group>}
              </Menu.Popup>
            </Menu.Positioner>
          </Menu.Portal>
        </Menu.Root>
        {active && <button type="button" className={`terminal-icon terminal-kill${confirmKill ? ' confirm' : ''}`} onClick={() => void kill()}
          title="Kill this tab and every process running in it" aria-label={confirmKill ? 'Confirm: kill the shell and all its processes' : 'Kill this tab and all its processes'}>
          <Skull aria-hidden="true" />{confirmKill && <span>Kill all processes?</span>}
        </button>}
        <button type="button" className="terminal-icon" title="Hide terminals (they keep running)" aria-label="Hide terminal panel" onClick={() => terminals.setOpen(false)}><PanelRightClose aria-hidden="true" /></button>
      </div>
    </div>
    {error && <p className="terminal-error" role="alert">{error}</p>}
    <div className="terminal-body">
      {terminals.tabs.map(tab => <div key={tab.id} className="terminal-pane" role="tabpanel" hidden={tab.id !== terminals.activeId}>
        <WorktreeTerminal worktreeId={tab.workspaceId} sessionId={tab.id} visible={terminals.open && tab.id === terminals.activeId}
          onDismiss={() => {
            terminals.forget(tab.id);
            if (terminals.tabs.length === 1) requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('.terminal-toggle')?.focus());
          }}
          onStatus={status => update(tab.id, { status })} onReady={info => update(tab.id, { info })} onTitle={shellTitle => update(tab.id, { shellTitle })} />
      </div>)}
    </div>
    {active && <div className="terminal-statusbar">
      <code>{activeState?.info?.path || active.title}</code>
      <span>{activeState?.shellTitle ? `${activeState.shellTitle} · ` : ''}{activeState?.info ? activeState.info.persistent ? 'tmux, survives backend restarts' : 'lives while the backend runs' : activeState?.status || 'connecting'}</span>
    </div>}
  </aside>;
}
