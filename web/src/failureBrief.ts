import type { JsonObject, RecoveryBrief, TaskView } from './types';

export interface BriefItem { title: string; detail?: string }
export interface BriefStep extends BriefItem { action?: 'terminal' | 'assistant' | null }
export interface FailureBrief {
  headline: string; note?: string; causes: BriefItem[]; steps: BriefStep[]; restartFrom?: string | null;
  /** The saved record says more than these short lines. */
  hasReport: boolean;
}
const LIMIT = 4;
const CONTINUE = /^(?:then |choose |and )?(?:continue|resume)\b/i;
const object = (value: unknown): JsonObject => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : {};
const plain = (text: string) => text.replace(/\*\*|__|`/g, '').replace(/\s+/g, ' ').trim();
function shorten(text: string, limit = 200) {
  if (text.length <= limit) return text;
  const cut = text.slice(0, limit - 1);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(' '), limit / 2)).trimEnd()}…`;
}
/** Older incidents only hold prose: use its own list items when it has them, otherwise its sentences. */
export function shortPoints(text: string, limit = LIMIT): string[] {
  const listed = text.split('\n').flatMap(line => /^\s*(?:[-*•]|\d+[.)])\s+(\S.*)$/.exec(line)?.[1] ?? []);
  const inline = listed.length > 1 ? [] : text.split(/(?:^|\s)\(?\d[.)]\s+(?=[A-Z`])/).slice(1);
  const points = listed.length > 1 ? listed : inline.length > 1 ? inline
    : plain(text).split(/(?<=[a-z0-9)\]"'][.!?])\s+(?=[A-Z"'])/);
  return points.map(plain).filter(Boolean).slice(0, limit).map(point => shorten(point));
}

/** How many times in a row the newest recoveries of this run stopped at the same step. */
export function repeatedStops(view: TaskView): number {
  const rows = [...view.recoveries || []].filter(item => !item.operation_id && item.status !== 'superseded')
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  if (!rows[0]?.current) return 0;
  const other = rows.findIndex(item => item.step_id !== rows[0].step_id);
  return other < 0 ? rows.length : other;
}

function validationStop(view: TaskView) {
  const state = object(view.workflow?.state);
  const variables = object(state.final_variables ?? object(state.checkpoint).variables ?? state.variables);
  const stop = object(variables.validation_stop);
  const checks = Array.isArray(stop.checks) ? stop.checks.map(object).filter(check => ['failed', 'blocked'].includes(String(check.status)) && !check.pre_existing) : [];
  const string = (value: unknown) => typeof value === 'string' ? value : '';
  return {
    causes: checks.slice(0, LIMIT).map(check => ({
      title: `${check.status === 'blocked' ? 'A check could not run' : 'A check failed'}${check.command ? `: ${shorten(string(check.command), 100)}` : ''}`,
      detail: shorten(plain(string(check.reason)), 240) || undefined,
    })),
    steps: (Array.isArray(stop.actions) ? stop.actions : []).filter((item): item is string => typeof item === 'string').slice(0, LIMIT).map(item => ({ title: shorten(plain(item)) })),
  };
}

/** What stopped, why, and what to do, in lines short enough to read at a glance. */
export function failureBrief(view: TaskView): FailureBrief {
  const incident = view.recoveries?.find(item => item.current);
  const failure = view.failure_recovery;
  const step = view.workflow_progress?.steps.find(item => item.current)?.label;
  const paused = view.workflow?.status === 'paused' && !incident && !failure;
  const saved: RecoveryBrief | undefined = incident?.result.brief;
  const stops = repeatedStops(view);
  const note = stops > 1 ? `This step has stopped ${stops} times in a row, so fix the cause before you continue.`
    : (failure?.category === 'limit' ? failure.next_step : failure?.progress) || undefined;
  const fallback = view.task.status === 'cancelled' ? 'Cancelled, with the saved work kept' : failure && ['scope', 'limit'].includes(failure.category) ? failure.problem.replace(/\.$/, '') : paused ? `Paused${step ? ` at ${step}` : ''}` : step ? `${step} stopped` : 'The task stopped';
  if (saved?.causes?.length) return {
    headline: saved.headline || fallback, note, causes: saved.causes.slice(0, LIMIT), restartFrom: saved.restart_from, hasReport: true,
    steps: (saved.steps || []).filter(item => item.action !== 'continue').slice(0, LIMIT).map(item => ({ ...item, action: item.action === 'continue' ? null : item.action })),
  };
  const validation = validationStop(view);
  // Without an assessment, the plain reason comes first and the first line of the raw error backs it up.
  const why = incident ? shortPoints(incident.result.summary || incident.issue, 3)
    : [failure?.reason, failure?.category === 'scope' ? '' : failure?.details.split('\n')[0]].map(text => shorten(plain(text || ''))).filter(Boolean);
  const causes = validation.causes.length ? validation.causes : [...new Set(why)].map(title => ({ title }));
  // The panel always ends with its own Continue step, so advice to continue only picks where from.
  const advice = shortPoints(incident?.result.next_action || '');
  const resume = advice.find(text => CONTINUE.test(text));
  const from = resume && view.workflow_progress?.steps.find(item => [item.label, item.step_id].some(name => resume.toLowerCase().includes(`from ${name.toLowerCase()}`)));
  return {
    headline: fallback, note, causes, hasReport: !!incident || !!failure?.details, restartFrom: from ? from.step_id : null,
    steps: validation.steps.length ? validation.steps : advice.filter(text => !CONTINUE.test(text)).map(title => ({ title })),
  };
}
