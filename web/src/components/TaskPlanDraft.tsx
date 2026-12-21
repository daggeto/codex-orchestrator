import { useLayoutEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { UserRound } from 'lucide-react';
import { Badge } from './ui/Badge';
import type { BadgeStatus } from './ui/Badge';
import type { TaskPlan, TaskPlanItem, TaskPlanStep } from '../types';

/** Rows by dependency depth: items with no dependencies first, then whatever waits for them. */
function rows(items: TaskPlanItem[]): TaskPlanItem[][] {
  const byId = new Map(items.map(item => [item.id, item]));
  const depth = new Map<string, number>();
  const visit = (item: TaskPlanItem, seen: Set<string>): number => {
    if (depth.has(item.id)) return depth.get(item.id)!;
    if (seen.has(item.id)) return 0;
    seen.add(item.id);
    const level = Math.max(-1, ...(item.depends_on || []).map(dep => byId.get(dep)).filter((dep): dep is TaskPlanItem => !!dep).map(dep => visit(dep, seen))) + 1;
    depth.set(item.id, level);
    return level;
  };
  const result: TaskPlanItem[][] = [];
  for (const item of items) (result[visit(item, new Set())] ||= []).push(item);
  return result.filter(Boolean);
}

function kindLabel(item: TaskPlanItem) {
  if (item.kind === 'human') return 'You do this';
  if (item.kind === 'chat') return 'Single chat';
  const name = item.temp_workflow ? 'Built for this step' : item.workflow || 'Workflow';
  const lanes = item.lanes ? [item.lanes.ui === false ? 'no UI' : item.lanes.ui ? 'UI' : '', item.lanes.mode === 'quick' ? 'quick' : ''].filter(Boolean) : [];
  return lanes.length ? `${name} · ${lanes.join(', ')}` : name;
}

export function Step({ step }: { step: TaskPlanStep }) {
  const detail = [step.profile, step.model, step.effort].filter(Boolean).join(' · ');
  const title = step.skipped ? `Skipped: ${step.skipped}` : detail || step.label;
  return <li className={`task-plan-step${step.skipped ? ' is-skipped' : ''}`} title={title}>
    <span>{step.label}</span>
    {(step.model || step.effort) && <small>{[step.model, step.effort].filter(Boolean).join(' · ')}</small>}
    {step.skipped && <span className="visually-hidden"> (skipped: {step.skipped})</span>}
  </li>;
}

/** A live status shown on a box, such as a mission item's. */
export interface PlanBoxStatus { label: string; tone: BadgeStatus }

/**
 * The plan as one compact diagram: a box per item with its agent chain, arrows for
 * dependencies, and the brief underneath. The mission page adds live statuses and
 * per-item actions; the interview draft shows the plan alone.
 */
export function TaskPlanDraft({ plan, statuses, actions }: {
  plan: TaskPlan; statuses?: Record<string, PlanBoxStatus>; actions?: (item: TaskPlanItem) => ReactNode;
}) {
  const board = useRef<HTMLDivElement>(null);
  const boxes = useRef(new Map<string, HTMLElement>());
  const [arrows, setArrows] = useState<{ key: string; d: string }[]>([]);
  const titles = new Map(plan.items.map(item => [item.id, item.title || item.id]));

  useLayoutEffect(() => {
    const container = board.current;
    if (!container) return;
    const measure = () => {
      const origin = container.getBoundingClientRect();
      const next: { key: string; d: string }[] = [];
      for (const item of plan.items) for (const dep of item.depends_on || []) {
        const from = boxes.current.get(dep)?.getBoundingClientRect();
        const to = boxes.current.get(item.id)?.getBoundingClientRect();
        if (!from || !to) continue;
        const x1 = from.left + from.width / 2 - origin.left, y1 = from.bottom - origin.top;
        const x2 = to.left + to.width / 2 - origin.left, y2 = to.top - origin.top - 4;
        const bend = Math.max(12, (y2 - y1) / 2);
        next.push({ key: `${dep}->${item.id}`, d: `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}` });
      }
      setArrows(next);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    return () => observer.disconnect();
  }, [plan]);

  return <div className="task-plan-draft">
    <div className="task-plan-board" ref={board} role="list" aria-label="Plan steps">
      <svg className="task-plan-arrows" aria-hidden="true">
        <defs><marker id="task-plan-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" /></marker></defs>
        {arrows.map(arrow => <path key={arrow.key} d={arrow.d} markerEnd="url(#task-plan-arrow)" />)}
      </svg>
      {rows(plan.items).map((row, index) => <div className="task-plan-row" key={index}>
        {row.map(item => {
          const status = statuses?.[item.id];
          const waits = statuses ? [] : (item.depends_on || []).map(dep => titles.get(dep) || dep);
          return <article key={item.id} role="listitem" className={`task-plan-box is-${item.kind}${status ? ` is-${status.tone}` : ''}`}
            ref={node => { if (node) boxes.current.set(item.id, node); else boxes.current.delete(item.id); }}>
            <header>
              {item.kind === 'human' && <UserRound size={14} aria-hidden />}
              <strong>{item.title || item.id}</strong>
              <span className="muted">{kindLabel(item)}</span>
              {status && <Badge variant={status.tone} icon={false}>{status.label}</Badge>}
            </header>
            {item.kind === 'human'
              ? <p className="task-plan-instruction">{item.prompt.split('\n')[0]}<br /><small>{item.done_when === 'design_folder' ? `Done when ${item.design ? `design/${item.design}/` : 'the design folder'} is complete, or when you mark it done` : 'Done when you mark it done'}</small></p>
              : !!item.chain?.length && <ol className="task-plan-chain">{item.chain.map(step => <Step key={step.id} step={step} />)}</ol>}
            {!!item.acceptance?.length && <ul className="muted task-plan-reason" aria-label="Done when">{item.acceptance.map(line => <li key={line}>{line}</li>)}</ul>}
            {item.lanes?.reason && <p className="muted task-plan-reason">{item.lanes.reason}</p>}
            {waits.length > 0 && <p className="muted">Waits for {waits.join(', ')}</p>}
            {actions?.(item)}
          </article>;
        })}
      </div>)}
    </div>
    <div className="task-plan-brief">
      {plan.brief.goal && <p>{plan.brief.goal}</p>}
      {!!plan.brief.acceptance?.length && <><h3>Done when</h3><ul>{plan.brief.acceptance.map(line => <li key={line}>{line}</li>)}</ul></>}
      {!!plan.brief.out_of_scope?.length && <><h3>Out of scope</h3><ul>{plan.brief.out_of_scope.map(line => <li key={line}>{line}</li>)}</ul></>}
      {!!plan.brief.assumptions?.length && <><h3>Assumptions</h3><ul>{plan.brief.assumptions.map(line => <li key={line}>{line}</li>)}</ul></>}
      {!!plan.brief.open_questions?.length && <><h3>Open questions</h3><ul>{plan.brief.open_questions.map(line => <li key={line}>{line}</li>)}</ul></>}
      {!!plan.manual_steps?.length && <><h3>You do</h3><ul>{plan.manual_steps.map(line => <li key={line}>{line}</li>)}</ul></>}
      {plan.rationale && <p className="muted">{plan.rationale}</p>}
    </div>
  </div>;
}
