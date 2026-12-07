import { Link } from 'react-router';
import { useEffect, useRef, useState } from 'react';
import type { OwnedAgent, WorkflowProgress as Progress } from '../types';
import { Button } from './ui/Button';
import { ParticipantStrip } from './TaskContext';

const statusGlyphs: Record<string, string> = { completed: '✓', active: '●', waiting_input: '?', failed: '✕', interrupted: '!', paused: '‖', cancelled: '–', pending: '○' };
const statusLabels: Record<string, string> = {
  pending: 'Not reached', active: 'Working', completed: 'Complete',
  waiting_input: 'Needs your input', failed: 'Failed', interrupted: 'Interrupted',
  cancelled: 'Cancelled', paused: 'Paused',
};

export function foldCompleted(steps: Progress['steps'], width: number): number[] {
  if (width >= steps.length * 128) return [];
  const current = steps.findIndex(step => step.current);
  const before = current < 0 ? steps.length - 1 : current;
  const folded = steps.flatMap((step, index) => index < before && step.status === 'completed' ? [index] : []);
  return folded.length >= 2 ? folded : [];
}
export function WorkflowProgress({ progress, taskId, selected, onSelect, statusLabel }: {
  statusLabel?: string; progress: Progress; agents: OwnedAgent[]; taskId: string; selected?: string; onSelect: (id: string) => void;
}) {
  const section = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(Infinity);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined' || !section.current) return;
    const observer = new ResizeObserver(entries => setWidth(entries[0].contentRect.width));
    observer.observe(section.current);
    return () => observer.disconnect();
  }, []);
  const folded = foldCompleted(progress.steps, width);
  const done = progress.steps.filter(step => step.status === 'completed').length;
  const renderStep = (step: Progress['steps'][number], index: number) => <li key={step.step_id}
    className={`workflow-progress-step ${step.current ? 'is-current' : ''} ${step.status === 'completed' ? 'is-complete' : ''} ${step.status === 'pending' ? 'is-upcoming' : ''} ${step.status === 'waiting_input' ? 'is-waiting' : ''} ${['failed', 'interrupted', 'cancelled'].includes(step.status) ? 'is-problem' : ''}`}
    aria-current={step.current ? 'step' : undefined}>
    <span className="visually-hidden">Stage {index + 1} of {progress.steps.length}: </span>
    <span className="workflow-step-number" aria-hidden="true">{statusGlyphs[step.status] || index + 1}</span>
    <div>{step.agent_id ? <button aria-pressed={selected === step.agent_id} onClick={() => onSelect(step.agent_id!)}>{step.label}</button> : <strong>{step.label}</strong>}
      <small>{step.role && <span className="workflow-step-role">{step.role} · </span>}{step.current ? statusLabel ?? statusLabels[step.status] ?? step.status : statusLabels[step.status] || step.status}{step.agent_id && selected === step.agent_id && ' · Showing conversation'}</small>
    </div>
    {step.agent_id && <Link className="workflow-step-detail" aria-label={`Open ${step.label} agent details`} to={`/agents/${step.agent_id}?task_id=${encodeURIComponent(taskId)}`}>↗</Link>}
  </li>;
  return <section ref={section} className={`workflow-progress ${folded.length ? 'is-folded' : ''}`} aria-label="Workflow progress">
    <ol className="workflow-stepper">
      {folded.length > 0 && <li className="workflow-progress-step is-complete is-summary"><Button variant="ghost" aria-expanded={expanded} aria-controls="workflow-completed-steps" onClick={() => setExpanded(value => !value)}>✓ {folded.length} done</Button></li>}
      {progress.steps.map((step, index) => folded.includes(index) ? null : renderStep(step, index))}
    </ol>
    {progress.steps.length > 0 && <div className="workflow-progress-bar" role="progressbar" aria-label="Completed steps" aria-valuemin={0} aria-valuemax={progress.steps.length} aria-valuenow={done}><span style={{ width: `${(done / progress.steps.length) * 100}%` }} /></div>}
    {folded.length > 0 && <ol id="workflow-completed-steps" className="workflow-completed-steps" hidden={!expanded}>{folded.map(index => renderStep(progress.steps[index], index))}</ol>}
    {!progress.steps.length && <p className="muted">Waiting for workflow steps…</p>}
  </section>;
}

export function PreviousAttempts({ progress, agents, taskId }: { progress: Progress; agents: OwnedAgent[]; taskId: string }) {
  const participants = (ids: string[]) => agents.filter(agent => ids.includes(agent.agent_id));
  return <>
    {(progress.history.length > 0 || progress.other_agent_ids.length > 0) && <details className="workflow-history">
      <summary>Previous workflow attempts ({progress.history.length})</summary>
      {progress.history.map(attempt => <article key={attempt.id}>
        <p><strong>{attempt.status ? statusLabels[attempt.status] || attempt.status : 'Stopped'}</strong> · <time dateTime={attempt.started_at}>{new Date(attempt.started_at).toLocaleString()}</time></p>
        {attempt.stopped_at && <small>Ended <time dateTime={attempt.stopped_at}>{new Date(attempt.stopped_at).toLocaleString()}</time></small>}
        <p>{attempt.reason}</p>
        <ParticipantStrip agents={participants(attempt.agent_ids)} taskId={taskId} />
      </article>)}
      {progress.other_agent_ids.length > 0 && <article><p className="muted">Other recorded agents</p>
        <ParticipantStrip agents={participants(progress.other_agent_ids)} taskId={taskId} />
      </article>}
    </details>}
  </>;
}
