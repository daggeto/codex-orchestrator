import { useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import type { ITheme } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { WebLinksAddon } from '@xterm/addon-web-links';
import '@xterm/xterm/css/xterm.css';
import { useAppearance } from '../appearance';
import { Button } from '../components/ui/Button';
import { isReopenShortcut } from './terminalTabs';

export type TerminalStatus = 'connecting' | 'connected' | 'reconnecting' | 'exited' | 'error';
export interface TerminalReady { persistent: boolean; created: boolean; path: string; title: string }

export const isPermanentTerminalError = (message: string) =>
  ['The workspace is archived', 'Workspace not found', 'not a registered Git worktree'].some(error => message.includes(error));

const themes: Record<'dark' | 'light', ITheme> = {
  dark: { background: '#0b0d10', foreground: '#d8dee9', cursor: '#d8dee9', selectionBackground: '#3b4252' },
  light: { background: '#fbfbfa', foreground: '#1f2328', cursor: '#1f2328', selectionBackground: '#c8d1dc',
    black: '#24292f', red: '#cf222e', green: '#116329', yellow: '#7d4e00', blue: '#0969da', magenta: '#8250df', cyan: '#1b7c83', white: '#6e7781',
    brightBlack: '#57606a', brightRed: '#a40e26', brightGreen: '#1a7f37', brightYellow: '#633c01', brightBlue: '#218bff', brightMagenta: '#a475f9', brightCyan: '#3192aa', brightWhite: '#8c959f' },
};

/** The ANSI palette stays here; background and text follow the --code-bg and --code-fg tokens. */
function terminalTheme(name: 'dark' | 'light'): ITheme {
  const style = getComputedStyle(document.documentElement);
  const token = (property: string) => style.getPropertyValue(property).trim() || undefined;
  const foreground = token('--code-fg');
  return { ...themes[name], ...(token('--code-bg') ? { background: token('--code-bg') } : {}), ...(foreground ? { foreground, cursor: foreground } : {}) };
}

const socketUrl = (workspaceId: string, sessionId: string) =>
  `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/terminal/ws?workspace=${encodeURIComponent(workspaceId)}&session=${encodeURIComponent(sessionId)}`;

/**
 * An xterm.js view attached to one server PTY session. The session id is
 * stable, so reconnecting (or reloading the page) reattaches the same shell.
 */
export function WorktreeTerminal({ worktreeId, sessionId, visible, onStatus, onReady, onTitle, onOutput, onDismiss }: {
  worktreeId: string; sessionId: string; visible: boolean;
  onStatus?: (status: TerminalStatus, message?: string) => void;
  onReady?: (info: TerminalReady) => void;
  onTitle?: (title: string) => void;
  onDismiss?: () => void;
  /** Raw output tap for client-side result parsing. No actions are attached yet. */
  onOutput?: (chunk: Uint8Array) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const dismiss = useRef<HTMLButtonElement>(null);
  const { theme } = useAppearance();
  const api = useRef<{ term: Terminal; fit: () => void; restart: () => void } | null>(null);
  const callbacks = useRef({ onStatus, onReady, onTitle, onOutput });
  callbacks.current = { onStatus, onReady, onTitle, onOutput };
  const [status, setStatus] = useState<TerminalStatus>('connecting');
  const [message, setMessage] = useState('');
  const canDismiss = status === 'error' && isPermanentTerminalError(message) && !!onDismiss;
  const initialTheme = useRef(theme);

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const term = new Terminal({
      cursorBlink: true, fontSize: 13, scrollback: 5000, allowProposedApi: false,
      fontFamily: 'Menlo, "SF Mono", Monaco, "Cascadia Code", Consolas, monospace',
      macOptionClickForcesSelection: true, theme: terminalTheme(initialTheme.current),
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.loadAddon(new WebLinksAddon((event, uri) => { event.preventDefault(); window.open(uri, '_blank', 'noopener'); }));
    term.open(element);
    // Let the app-level shortcut handler see Ctrl+Shift+T instead of the shell.
    term.attachCustomKeyEventHandler(event => !isReopenShortcut(event));

    const encoder = new TextEncoder();
    let ws: WebSocket | null = null;
    let disposed = false;
    let rejected = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // True while the server's replay is being written. xterm answers queries inside it
    // (cursor position reports and the like); those answers must not reach the live program.
    let replaying = false;
    let awaitingReplay = false;
    const report = (next: TerminalStatus, text = '') => { setStatus(next); setMessage(text); callbacks.current.onStatus?.(next, text); };
    const send = (data: string | Uint8Array) => { if (ws?.readyState === WebSocket.OPEN) ws.send(data); };
    const sendSize = () => send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
    const fit = () => {
      if (replaying || !element.offsetParent || element.clientWidth < 20 || element.clientHeight < 20) return;
      try { fitAddon.fit(); } catch { /* Not measurable yet. */ }
    };

    function connect() {
      clearTimeout(timer);
      report(attempt ? 'reconnecting' : 'connecting');
      const socket = new WebSocket(socketUrl(worktreeId, sessionId));
      socket.binaryType = 'arraybuffer';
      ws = socket;
      socket.onopen = () => { fit(); sendSize(); };
      socket.onmessage = event => {
        if (typeof event.data !== 'string') {
          const chunk = new Uint8Array(event.data as ArrayBuffer);
          if (awaitingReplay) {
            awaitingReplay = false;
            // The first binary message after `ready` is the replay. Fit to the panel only
            // once it is drawn, so a real size change makes the program repaint.
            term.write(chunk, () => { if (ws !== socket) return; replaying = false; fit(); sendSize(); });
            return;
          }
          term.write(chunk);
          callbacks.current.onOutput?.(chunk);
          return;
        }
        let control: { type?: string; message?: string; code?: number; rows?: number; cols?: number; replay?: boolean } & Partial<TerminalReady>;
        try { control = JSON.parse(event.data); } catch { return; }
        if (control.type === 'ready') {
          attempt = 0;
          // The server replays recent output (or tmux redraws), so start clean.
          term.reset();
          if (control.replay) {
            replaying = awaitingReplay = true;
            // Draw the replay at the size the program drew it, not xterm's default 80x24.
            if (control.cols && control.rows && (control.cols !== term.cols || control.rows !== term.rows)) term.resize(control.cols, control.rows);
          }
          report('connected');
          callbacks.current.onReady?.({ persistent: !!control.persistent, created: !!control.created, path: control.path || '', title: control.title || '' });
        } else if (control.type === 'exit') {
          term.write(`\r\n\x1b[2m[process exited${control.code ? ` with code ${control.code}` : ''}]\x1b[0m\r\n`);
        } else if (control.type === 'error') {
          rejected = true;
          term.write(`\r\n\x1b[31m${control.message || 'Terminal error'}\x1b[0m\r\n`);
          report('error', control.message || 'Terminal error');
        }
      };
      socket.onclose = event => {
        if (disposed || ws !== socket) return;
        ws = null;
        if (rejected) return;
        if (event.code === 4000) { report('exited', 'The shell exited.'); return; }
        if (event.code === 4400) return; // Rejected; the error message was already shown.
        attempt += 1;
        replaying = awaitingReplay = false;
        report('reconnecting');
        timer = setTimeout(connect, Math.min(5000, 400 * 2 ** Math.min(attempt, 4)));
      };
    }

    const input = term.onData(data => { if (!replaying) send(encoder.encode(data)); });
    const binary = term.onBinary(data => replaying || send(Uint8Array.from(data, char => char.charCodeAt(0) & 0xff)));
    const resized = term.onResize(() => { if (!replaying) sendSize(); });
    const titled = term.onTitleChange(title => callbacks.current.onTitle?.(title));
    let frame = 0;
    const observer = new ResizeObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(fit); });
    observer.observe(element);
    api.current = { term, fit, restart: () => { attempt = 0; rejected = false; ws?.close(); ws = null; connect(); } };
    connect();
    return () => {
      disposed = true;
      clearTimeout(timer);
      cancelAnimationFrame(frame);
      observer.disconnect();
      input.dispose(); binary.dispose(); resized.dispose(); titled.dispose();
      ws?.close();
      term.dispose();
      api.current = null;
    };
  }, [worktreeId, sessionId]);

  useEffect(() => {
    // Wait a frame so the new data-theme tokens have applied before reading them.
    const frame = requestAnimationFrame(() => { if (api.current) api.current.term.options.theme = terminalTheme(theme); });
    return () => cancelAnimationFrame(frame);
  }, [theme]);
  useEffect(() => {
    if (!visible || !api.current) return;
    const frame = requestAnimationFrame(() => {
      api.current?.fit();
      if (canDismiss) dismiss.current?.focus();
      else api.current?.term.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [visible, canDismiss]);

  return <div className="worktree-terminal">
    <div ref={host} className="worktree-terminal-screen" />
    {(status === 'exited' || status === 'error') && <div className="worktree-terminal-overlay" role="status">
      <span>{message}</span>
      {canDismiss ? <Button ref={dismiss} onClick={onDismiss}>Close tab</Button>
        : <Button onClick={() => api.current?.restart()}>{status === 'exited' ? 'Start a new shell' : 'Retry'}</Button>}
    </div>}
  </div>;
}
