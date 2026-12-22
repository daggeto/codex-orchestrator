import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Circle, CircleAlert, CircleQuestionMark, LoaderCircle, Pause } from 'lucide-react';
import type { WorkflowProgress } from '../types';

type Step = WorkflowProgress['steps'][number];
const icons: Record<string, typeof Check> = { completed: Check, active: LoaderCircle, waiting_input: CircleQuestionMark, failed: CircleAlert, interrupted: CircleAlert, paused: Pause };
const words: Record<string, string> = { completed: 'Finished', active: 'Working', waiting_input: 'Waiting for me', failed: 'Failed', interrupted: 'Interrupted', cancelled: 'Cancelled', paused: 'Paused', pending: 'Not started' };

/** Finished steps before the current one fold into a single chip, so the row stays on one line. */
export function finishedBefore(steps: Step[]): number {
  const current = steps.findIndex(step => step.current && step.status !== 'completed');
  const end = current < 0 ? steps.length : current;
  let count = 0;
  while (count < end && steps[count].status === 'completed') count++;
  return count >= 2 ? count : 0;
}

export function TaskRail({ progress, statusLabel, selected, onSelect }: { progress: WorkflowProgress; statusLabel: string; selected?: string; onSelect: (agentId: string) => void }) {
  const [expanded, setExpanded] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  const folded = finishedBefore(progress.steps);
  const currentId = progress.steps.find(step => step.current)?.step_id;
  useEffect(() => {
    // Only this row scrolls; scrollIntoView would also move the page.
    const row = list.current, item = row?.querySelector<HTMLElement>('[aria-current=step]');
    if (row && item) row.scrollLeft = item.offsetLeft - row.offsetLeft - 48;
  }, [currentId, expanded]);
  if (!progress.steps.length) return null;
  const steps = expanded ? progress.steps : progress.steps.slice(folded);
  return <nav className="task-rail" aria-label="Workflow progress"><ol ref={list}>
    {folded > 0 && <li><button type="button" className="task-rail-step is-completed" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
      <Check aria-hidden="true" />{folded === progress.steps.length ? `All ${folded} steps finished` : `${folded} steps finished`}<ChevronDown className="task-rail-chevron" aria-hidden="true" /></button></li>}
    {steps.map(step => {
      const Icon = icons[step.status] || Circle;
      const word = step.current ? statusLabel : words[step.status] || step.status;
      const body = <><Icon aria-hidden="true" />{step.label}{step.current ? <small>{word}</small> : <span className="visually-hidden">{word}</span>}</>;
      const className = `task-rail-step is-${step.status} ${step.current ? 'is-current' : ''}`;
      return <li key={step.step_id} aria-current={step.current ? 'step' : undefined}>
        {step.agent_id ? <button type="button" className={className} aria-pressed={selected === step.agent_id} title={`Open the ${step.role || step.label} conversation`} onClick={() => onSelect(step.agent_id!)}>{body}</button>
          : <span className={className}>{body}</span>}</li>;
    })}
  </ol></nav>;
}
