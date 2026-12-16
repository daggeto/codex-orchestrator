import { cloneElement, isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { Link, useLocation } from 'react-router';
import { MessagesSquare } from 'lucide-react';
import { buttonVariants } from './ui/primitives/button';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import type { TaskPreset, WorkspaceRecord } from '../types';

type Mode = 'interview' | 'advanced';
const MODE_KEY = 'start-task-mode';

function storedMode(): Mode {
  try { return localStorage.getItem(MODE_KEY) === 'advanced' ? 'advanced' : 'interview'; } catch { return 'interview'; }
}

/** "Start new task": Interview me (a chat that proposes the plan) or Advanced (the task composer). */
export function StartTask({ workspace, children }: { workspace: WorkspaceRecord; children: ReactNode }) {
  // "Open in Advanced" on the interview page arrives with the plan's first step as a preset.
  const preset = (useLocation().state as { preset?: TaskPreset } | null)?.preset;
  const [mode, setMode] = useState<Mode>(() => preset ? 'advanced' : storedMode());
  const composer = preset && isValidElement(children) ? cloneElement(children as ReactElement<{ preset?: TaskPreset }>, { preset }) : children;
  function choose(next: Mode) {
    setMode(next);
    try { localStorage.setItem(MODE_KEY, next); } catch { /* The choice is kept for this view only. */ }
  }
  let resume = false;
  try { resume = !!localStorage.getItem(`task-interview:${workspace.workspace_id}`); } catch { /* No saved interview. */ }
  return <section className="start-task" aria-label="Start new task">
    <div className="start-task-modes" role="group" aria-label="How to start">
      <Button variant="ghost" size="sm" aria-pressed={mode === 'interview'} onClick={() => choose('interview')}>Interview me</Button>
      <Button variant="ghost" size="sm" aria-pressed={mode === 'advanced'} onClick={() => choose('advanced')}>Advanced</Button>
    </div>
    {mode === 'advanced' ? composer : <Card className="start-task-interview">
      <p>Describe what you want in a chat. The interviewer reads the code, asks only what it can't find out, then proposes the cheapest plan: one workflow, a single chat, or several linked steps.</p>
      <Link className={buttonVariants()} to={`/workspaces/${encodeURIComponent(workspace.workspace_id)}/interview`}><MessagesSquare aria-hidden="true" />{resume ? 'Continue interview' : 'Start interview'}</Link>
    </Card>}
  </section>;
}
