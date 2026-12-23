import { cloneElement, isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { Link, useLocation } from 'react-router';
import { MessagesSquare } from 'lucide-react';
import { buttonVariants } from './ui/primitives/button';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import { useResource } from '../useResource';
import type { Interview, TaskPreset, WorkspaceRecord } from '../types';

type Mode = 'interview' | 'advanced';
const MODE_KEY = 'start-task-mode';

function storedMode(): Mode {
  try { return localStorage.getItem(MODE_KEY) === 'advanced' ? 'advanced' : 'interview'; } catch { return 'interview'; }
}

/** "Start new task": Interviewer (an open chat that can also plan and start work) or Advanced (the task composer). */
export function StartTask({ workspace, children }: { workspace: WorkspaceRecord; children: ReactNode }) {
  // "Open in Advanced" on the interview page arrives with the plan's first step as a preset.
  const preset = (useLocation().state as { preset?: TaskPreset } | null)?.preset;
  const [mode, setMode] = useState<Mode>(() => preset ? 'advanced' : storedMode());
  const composer = preset && isValidElement(children) ? cloneElement(children as ReactElement<{ preset?: TaskPreset }>, { preset }) : children;
  function choose(next: Mode) {
    setMode(next);
    try { localStorage.setItem(MODE_KEY, next); } catch { /* The choice is kept for this view only. */ }
  }
  const { data: chat } = useResource<Interview>(`/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/interview`);
  const last = chat?.messages.at(-1);
  const state = chat?.status === 'running' ? 'The interviewer is working on your last message.'
    : last?.error ? 'The last answer did not finish.' : last?.role === 'assistant' ? 'The interviewer has answered.' : '';
  return <section className="start-task" aria-label="Start new task">
    <div className="start-task-modes" role="group" aria-label="How to start">
      <Button variant="ghost" size="sm" aria-pressed={mode === 'interview'} onClick={() => choose('interview')}>Interviewer</Button>
      <Button variant="ghost" size="sm" aria-pressed={mode === 'advanced'} onClick={() => choose('advanced')}>Advanced</Button>
    </div>
    {mode === 'advanced' ? composer : <Card className="start-task-interview">
      <p>Work on an idea, a question or a change in one ongoing chat. The interviewer can read and edit the code, run commands, and plan and start bigger work.</p>
      {state && <p className="muted" role="status">{state}</p>}
      <Link className={buttonVariants()} to={`/workspaces/${encodeURIComponent(workspace.workspace_id)}/interview`}><MessagesSquare aria-hidden="true" />{chat?.messages.length ? 'Continue the chat' : 'Open the chat'}</Link>
    </Card>}
  </section>;
}
