import { useState } from 'react';
import { ExternalLink, SquareTerminal } from 'lucide-react';
import { Button } from './ui/Button';
import { buttonVariants } from './ui/primitives/button';
import { Notice } from './ui/Notice';
import type { NoticeTone } from './ui/Notice';
import { MessageContent } from './MessageContent';
import { useTerminalTabs } from '../terminal/terminalTabs';
import type { ClaudeDesignState, DesignReviewOption } from '../types';

/** The design_review option the Claude Design approval node attaches to its input request. */
export function designReviewOption(options: unknown[]): DesignReviewOption | undefined {
  return options.find((value): value is DesignReviewOption => !!value && typeof value === 'object'
    && (value as DesignReviewOption).type === 'design_review' && Array.isArray((value as DesignReviewOption).screens));
}

const STATUS: Record<ClaudeDesignState['status'], { label: string; tone: NoticeTone }> = {
  starting: { label: 'Starting Claude Design', tone: 'running' },
  designing: { label: 'Claude Design is working', tone: 'running' },
  idle: { label: 'Claude Design is idle', tone: 'running' },
  needs_you: { label: 'Claude Design needs you', tone: 'waiting' },
  exited: { label: 'Claude exited', tone: 'waiting' },
  waiting_desktop: { label: 'Waiting for Claude Desktop', tone: 'waiting' },
  complete: { label: 'Design ready for review', tone: 'done' },
  failed: { label: 'Claude Design stopped', tone: 'danger' },
  timed_out: { label: 'Claude Design timed out', tone: 'danger' },
};

/** Opens the task's Claude Design session as a terminal tab. */
function TerminalButton({ sessionId, workspaceId }: { sessionId?: string | null; workspaceId?: string | null }) {
  const terminals = useTerminalTabs();
  if (!sessionId || !workspaceId) return null;
  return <Button onClick={() => terminals.adopt({ session_id: sessionId, workspace_id: workspaceId, persistent: false, alive: true,
    attached: 0, created_at: Date.now() / 1000, last_output_at: null }, 'Claude Design')}>
    <SquareTerminal size={14} aria-hidden /> Open Claude Design terminal
  </Button>;
}

function Links({ canvas, desktop, sessionId, workspaceId }: { canvas?: string | null; desktop?: string | null; sessionId?: string | null; workspaceId?: string | null }) {
  return <div className="proposal-actions">
    <TerminalButton sessionId={sessionId} workspaceId={workspaceId} />
    {canvas && <a className={buttonVariants()} href={canvas} target="_blank" rel="noreferrer"><ExternalLink size={14} aria-hidden /> Open canvas</a>}
    {desktop && <a className={buttonVariants()} href={desktop} title="Starts a Claude Desktop Code session on this checkout. The step still finishes when the folder is written.">Open in Claude Desktop</a>}
  </div>;
}

/** Live progress of a task's Claude Design step. */
export function ClaudeDesignStatus({ state }: { state: ClaudeDesignState }) {
  const status = STATUS[state.status] || STATUS.designing;
  const minutes = state.deadline && !['complete', 'failed', 'timed_out'].includes(state.status)
    ? Math.max(0, Math.round((state.deadline * 1000 - Date.now()) / 60000)) : null;
  return <section className="claude-design-status" aria-label="Claude Design">
    <h3>Claude Design · <code>{state.relative || state.folder}</code></h3>
    <Notice tone={status.tone} title={status.label}>{state.message}</Notice>
    <p className="muted">
      {state.activity ? <>Latest: {state.activity}. </> : null}
      {state.artifact_calls ? <>{state.artifact_calls} canvas updates seen. </> : null}
      {minutes !== null ? <>Times out in about {minutes} min.</> : null}
    </p>
    <Links canvas={state.canvas_url} desktop={state.desktop_url} sessionId={state.mode === 'terminal' ? state.session_id : null} workspaceId={state.workspace_id} />
  </section>;
}

/** Screens from design.json, each rendered in a sandboxed frame, with the canvas and decisions. */
export function DesignReview({ option, taskId }: { option: DesignReviewOption; taskId?: string }) {
  const [selected, setSelected] = useState(option.screens[0]?.id || '');
  const screen = option.screens.find(item => item.id === selected) || option.screens[0];
  const src = screen && taskId ? `/api/tasks/${encodeURIComponent(taskId)}/design-files/${screen.file.split('/').map(encodeURIComponent).join('/')}` : '';
  return <div className="design-review">
    <p><strong>{option.name}</strong> · <code>design/{option.slug}</code> · {option.screens.length} {option.screens.length === 1 ? 'screen' : 'screens'}</p>
    {option.error && <Notice tone="danger" title="The design folder is not valid.">{option.error}</Notice>}
    <Links canvas={option.canvas_url} desktop={option.desktop_url} sessionId={option.session_id} workspaceId={option.workspace_id} />
    {option.screens.length > 0 && <div className="design-review-screens">
      <div className="chip-row" role="tablist" aria-label="Screens">
        {option.screens.map(item => <button type="button" role="tab" key={item.id} aria-selected={item.id === screen?.id}
          className="chip" onClick={() => setSelected(item.id)}>{item.title}</button>)}
      </div>
      {src ? <>
        <iframe className="design-review-frame" src={src} sandbox="allow-scripts" loading="lazy" title={`${screen.title} screen`} />
        <p className="muted"><a href={src} target="_blank" rel="noreferrer">Open {screen.title} full size</a>{screen.viewport ? ` · designed at ${screen.viewport}px` : ''}</p>
      </> : <p className="muted">Open the task page to preview screens.</p>}
    </div>}
    <section aria-label="Decisions to confirm"><h3>Decisions to confirm</h3>
      {option.decisions.trim() ? <MessageContent text={option.decisions} headingBase={4} /> : <p className="muted">Claude Design did not write DECISIONS.md.</p>}
    </section>
  </div>;
}
