import { useOperation } from '../useOperation';
import { Textarea } from './ui/primitives/textarea';
import { FieldSet } from './ui/primitives/field';
import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { workflowLabel } from '../taskSummary';
import { Badge } from './ui/Badge';
import { Disclosure } from './ui/Disclosure';
import { Link } from 'react-router';
import { post } from '../api';
import type { ScopeSplit, ScopeSuggestion } from '../types';
import { Button } from './ui/Button';
import { MessageContent } from './MessageContent';

export function ScopeSuggestions({ taskId, split, disabled, onStarted, actionSlot }: {
  taskId: string; split: ScopeSplit; disabled: boolean; onStarted: () => void; actionSlot?: HTMLSpanElement | null;
}) {
  const [planning, setPlanning] = useState(false);
  const operation = useOperation<{ run_id: string }>(`scope-options:${taskId}:${split.run_id}`, 'scope-options');
  const [error, setError] = useState('');
  const lock = useRef(false);
  async function prepare() {
    if (lock.current || disabled) return;
    lock.current = true; setPlanning(true); setError('');
    let attempt;
    try {
      attempt = operation.unresolved ? operation.current! : operation.prepare({ run_id: split.run_id });
      const result = await post<{ task_id: string }>(`/api/tasks/${encodeURIComponent(taskId)}/scope-options`, { ...attempt.request, request_id: attempt.id });
      operation.settle(attempt, 'accepted', result); onStarted();
    } catch (reason) {
      if (attempt) operation.settle(attempt, 'uncertain', undefined, String(reason));
      setError(String(reason));
    } finally { lock.current = false; setPlanning(false); }
  }
  const recommended = split.suggestions.find(item => item.recommended);
  const others = split.suggestions.filter(item => item !== recommended);
  return <section className="execution-details scope-suggestions" aria-label="Suggested task split">
    <p>Each option starts a new task in a separate worktree from Main. Edits in this task's worktree stay here and aren't copied. Available attachments are copied, and missing ones block creation. Publication is off, and the original restrictions and approval gates still apply.</p>
    {!split.can_start && !!split.suggestions.length && <p>Starting suggestions requires a stopped, unarchived source task and an active repository Main workspace.</p>}
    {split.error && <p>The planner did not provide usable split options. You can prepare them without starting implementation.</p>}
    {recommended && <Suggestion key={`${split.run_id}:${recommended.id}`} recommended actionSlot={actionSlot} heading="h4"
      taskId={taskId} runId={split.run_id} item={recommended} disabled={disabled || !split.can_start} onStarted={onStarted} />}
    {!!others.length && <Disclosure title={`Other ways to continue (${others.length})`}>
      {(['keep', 'separate'] as const).map(disposition => {
        const items = others.filter(item => item.disposition === disposition);
        return items.length ? <div key={disposition}>
          <h4>{disposition === 'keep' ? 'Smaller tasks' : 'Other workflows'}</h4>
          {items.map(item => <Suggestion key={`${split.run_id}:${item.id}`} heading="h5" taskId={taskId} runId={split.run_id}
            item={item} disabled={disabled || !split.can_start} onStarted={onStarted} />)}
        </div> : null;
      })}
    </Disclosure>}
    <Disclosure title="Prepare task split"><p>Starts a separate read-only planning task. It does not edit source or run checks.</p>
      {split.options_task && <p><Link to={`/tasks/${encodeURIComponent(split.options_task.task_id)}`}>Recovery planning: {split.options_task.status}</Link></p>}
      <Button disabled={disabled || !split.can_start || planning || ['active', 'queued', 'waiting_input'].includes(split.options_task?.status || '')} onClick={() => void prepare()}>{planning ? 'Starting…' : operation.unresolved ? 'Check saved planning request' : 'Prepare recovery options'}</Button>
      {!operation.durable && <p role="alert">Request recovery is held only in memory. Keep this page open.</p>}
      {error && <p role="alert">{error}</p>}
    </Disclosure>
    <Disclosure title="Source and destination details">
      {split.destination_path && <p>Destination: <code>{split.destination_path}</code></p>}
      {split.source_path && <p>Source context: <code>{split.source_path}</code></p>}
      {split.source_branch && <p>Source branch: <code>{split.source_branch}</code></p>}
      {split.source_commit && <p>Source commit: <code>{split.source_commit}</code></p>}
    </Disclosure>
  </section>;
}

function Suggestion({ taskId, runId, item, disabled, onStarted, recommended, actionSlot, heading: Heading }: {
  taskId: string; runId: string; item: ScopeSuggestion; disabled: boolean; onStarted: () => void;
  recommended?: boolean; actionSlot?: HTMLSpanElement | null; heading: 'h4' | 'h5';
}) {
  const prefix = useId();
  const draftKey = `scope-answers:${taskId}:${runId}:${item.id}`;
  const [answers, setAnswers] = useState<string[]>(() => { try { const saved = JSON.parse(sessionStorage.getItem(draftKey) || 'null'); return Array.isArray(saved) && saved.length === item.required_inputs.length && saved.every(value => typeof value === 'string') ? saved : item.required_inputs.map(() => ''); } catch { return item.required_inputs.map(() => ''); } });
  const operation = useOperation<{ run_id: string; answers: string[] }>(`scope:${taskId}:${runId}:${item.id}`, 'scope-suggestion');
  const [durable, setDurable] = useState(true);
  useEffect(() => { try { sessionStorage.setItem(draftKey, JSON.stringify(answers)); } catch { setDurable(false); } }, [draftKey, answers]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [accepted, setAccepted] = useState<string | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const lock = useRef(false);
  const created = item.task_id || accepted || (operation.current?.status === 'accepted' ? operation.current.result?.task_id : null);
  async function start() {
    if (lock.current || disabled || created) return;
    lock.current = true; setBusy(true); setError('');
    let attempt;
    try {
      attempt = operation.unresolved ? operation.current! : operation.prepare({ run_id: runId, answers });
      const result = await post<{ task_id: string }>(
        `/api/tasks/${encodeURIComponent(taskId)}/scope-suggestions/${item.id}/start`, attempt.request);
      if (!result.task_id) throw new Error('The service did not return the new task link.');
      operation.settle(attempt, 'accepted', { task_id: result.task_id }); setAccepted(result.task_id); setUncertain(false); onStarted();
    } catch (reason) {
      if (attempt) operation.settle(attempt, 'uncertain', undefined, String(reason));
      setError(`${reason instanceof Error ? reason.message : 'Unable to start this task'}. Retry to recover the same task if it was accepted.`);
      setUncertain(true);
    } finally { lock.current = false; setBusy(false); }
  }
  const action = <>
    {created ? <Button variant={actionSlot ? 'primary' : 'secondary'} render={<Link to={`/tasks/${encodeURIComponent(created)}`} />}>Open {workflowLabel(item.workflow)} task</Button>
      : <Button variant={actionSlot ? 'primary' : 'secondary'} disabled={disabled || busy || !item.available || answers.some(answer => !answer.trim())}
        onClick={() => void start()}>{busy ? 'Starting…' : uncertain || operation.unresolved ? 'Check saved task creation' : `Start ${workflowLabel(item.workflow)} task`}</Button>}
    {error && !created && <p role="alert" className="error">{error}</p>}
  </>;
  return <article className="scope-suggestion">
    <Heading>{item.title} {recommended && <Badge>Recommended</Badge>}</Heading>
    <p>Workflow: <strong>{item.workflow}</strong></p>
    <p>{item.reason}</p>
    <Disclosure title="Proposed prompt"><MessageContent text={item.prompt} /></Disclosure>
    <Disclosure title="Context and dependencies"><MessageContent text={item.context} /></Disclosure>
    {!!item.required_inputs.length && <FieldSet disabled={busy || !!created}>
      <legend>Information needed before starting</legend>
      {item.required_inputs.map((question, index) => <div key={index}>
        <label htmlFor={`${prefix}-${index}`}>{question}</label>
        <Textarea id={`${prefix}-${index}`} rows={3} maxLength={16000} required value={answers[index]}
          onChange={event => setAnswers(previous => previous.map((answer, position) => position === index ? event.target.value : answer))} />
      </div>)}
    </FieldSet>}
    {!item.required_inputs.length && <p>No additional information is required.</p>}
    {!item.available && !created && <p>The suggested workflow is currently unavailable.</p>}
    {(!durable || !operation.durable) && <p role="alert">Draft and request recovery are held only in memory. Keep this page open.</p>}
    {created && <p role="status">Task created.</p>}
    {actionSlot ? createPortal(action, actionSlot) : action}
  </article>;
}
