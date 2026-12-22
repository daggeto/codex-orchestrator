import { useOperation } from '../useOperation';
import { Checkbox } from './ui/primitives/checkbox';
import { NativeSelect } from './ui/primitives/native-select';
import { useEffect, useRef, useState } from 'react';
import { ApiError, get, post } from '../api';
import type { Attachment, JsonObject, WorkflowDefinition, WorkflowRun } from '../types';
import { Button } from './ui/Button';

type RunIdentity = Pick<WorkflowRun, 'run_id' | 'status' | 'updated_at'>;

function object(value: unknown): JsonObject {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : {};
}

export function ValidationRecovery({ state }: { state?: JsonObject }) {
  const checkpoint = object(state?.checkpoint);
  const variables = object(state?.final_variables ?? checkpoint.variables ?? state?.variables);
  const stop = object(variables.validation_stop);
  let checks = stop.checks;
  // Saved runs from before structured recovery still have useful QA evidence.
  if (!Array.isArray(checks) && typeof variables.validation_report === 'string') {
    try { checks = object(JSON.parse(variables.validation_report)).checks; } catch { /* Show the saved error below. */ }
  }
  const all = Array.isArray(checks) ? checks.map(object) : [];
  const issues = all.filter(check => ['failed', 'blocked'].includes(String(check.status)) && !check.pre_existing);
  const preExisting = all.filter(check => check.status === 'failed' && check.pre_existing);
  const error = typeof state?.error === 'string' ? state.error : '';
  if (!Object.keys(stop).length && !error.includes('validate')) return null;
  const actions = Array.isArray(stop.actions) ? stop.actions.filter((action): action is string => typeof action === 'string') : [];
  return <section className="execution-details" aria-label="Validation recovery">
    <h2>Validation needs attention</h2>
    <p>{typeof stop.reason === 'string' ? stop.reason : error}</p>
    {typeof stop.repairs_used === 'number' && typeof stop.repair_limit === 'number' && <p>Repair rounds used: {stop.repairs_used} of {stop.repair_limit}.</p>}
    {issues.length > 0 && <ul>{issues.map((check, index) => <li key={index}>
      <strong>{check.status === 'blocked' ? 'Environment blocker' : 'Check failed'}</strong>
      {typeof check.command === 'string' && check.command && <>: <code>{check.command}</code></>}
      {typeof check.reason === 'string' && <p>{check.reason}</p>}
      {typeof check.action === 'string' && <p>Next step: {check.action}</p>}
    </li>)}</ul>}
    {preExisting.length > 0 && <><h3>Pre-existing failures</h3>
      <p>These also fail on the task's base commit, so they do not block this task.</p>
      <FailureList checks={preExisting} /></>}
    <h3>How to continue</h3>
    {actions.length ? <ol>{actions.map((action, index) => <li key={index}>{action}</li>)}</ol> :
      <p>Resolve the reported environment blockers, then choose Continue. Repairable test failures will be sent to the implementer.</p>}
    <p>Continue authorizes fresh QA and up to three repair rounds. If the same failures persist, the workflow stops again for your review.</p>
  </section>;
}

function FailureList({ checks }: { checks: JsonObject[] }) {
  return <ul>{checks.map((check, index) => <li key={index}>
    {typeof check.command === 'string' && check.command ? <code>{check.command}</code> : 'Check'}
    {typeof check.reason === 'string' && <p>{check.reason}</p>}
  </li>)}</ul>;
}

/** The final validation result of a finished run: new failures block, pre-existing ones are listed. */
export function ValidationResult({ state }: { state?: JsonObject }) {
  const variables = object(state?.final_variables ?? object(state?.checkpoint).variables ?? state?.variables);
  const list = (value: unknown) => Array.isArray(value) ? value.map(object) : [];
  const preExisting = list(variables.validation_pre_existing);
  const accepted = list(variables.validation_accepted_failures);
  if (!variables.validation_commit || (!preExisting.length && !accepted.length)) return null;
  return <section className="execution-details" aria-label="Validation result">
    <h2>Validation result</h2>
    <p>New failures: none. The task passed final checks on commit <code>{String(variables.validation_commit).slice(0, 12)}</code>.</p>
    {preExisting.length > 0 && <><h3>Pre-existing failures</h3>
      <p>These also fail on the task's base commit, so they did not block this task.</p>
      <FailureList checks={preExisting} /></>}
    {accepted.length > 0 && <><h3>Failures you accepted</h3>
      <p>You chose to keep the task's scope{accepted.some(check => check.follow_up_task) ? ' and moved the fix to a separate task' : ''}.</p>
      <FailureList checks={accepted} /></>}
  </section>;
}

/**
 * Loads the saved checkpoint and submits one continuation. `suggestedStep` preselects a step an
 * assessment recommended, until the person picks one; unknown suggestions fall back to the saved step.
 */
export function useContinueRun({ run, disabled, open = true, rerunScope = false, suggestedStep }: { run: RunIdentity; disabled: boolean; open?: boolean; rerunScope?: boolean; suggestedStep?: string | null }) {
  const [checkpoint, setCheckpoint] = useState<{
    available: boolean; reason: string | null; step: string | null;
    requires_extension?: boolean; iteration_limit?: number; next_iteration_limit?: number;
    review_refresh_required?: boolean; saved_step?: string | null;
    steps?: { step_id: string; label: string }[];
  }>();
  // Empty means the saved step. Any other choice restarts there with the newest saved state.
  const [picked, setFromStep] = useState<string>();
  const [steps, setSteps] = useState<{ step_id: string; label: string }[]>([]);
  const [savedStep, setSavedStep] = useState<string | null>(null);
  const suggestion = suggestedStep && suggestedStep !== savedStep && steps.some(step => step.step_id === suggestedStep) ? suggestedStep : '';
  const fromStep = picked ?? suggestion;
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const operation = useOperation<{ additional_steps: 0 | 20; from_step?: string }>(`continue:${run.run_id}`, 'continue');
  const accepted = operation.current?.status === 'accepted' && operation.current.result?.checkpoint === run.updated_at;
  const lock = useRef(false);
  // After a scope stop, the person may keep this workflow and retry the step that stopped.
  const query = rerunScope ? '?rerun_scope=1' : fromStep ? `?from_step=${encodeURIComponent(fromStep)}` : '';
  const runUrl = `/api/workflows/runs/${encodeURIComponent(run.run_id)}${query}`;
  const stepLabel = (id?: string | null) => steps.find(step => step.step_id === id)?.label || id || '';
  const actionLabel = checkpoint?.requires_extension ? 'Allow 20 more steps and continue' : rerunScope ? 'Rerun from saved step'
    : fromStep ? `Restart from ${stepLabel(fromStep)}` : 'Continue from saved step';
  useEffect(() => {
    if (!open) return;
    setCheckpoint(undefined); setError('');
    const controller = new AbortController();
    get<{ continuation: NonNullable<typeof checkpoint>; run: WorkflowRun }>(runUrl, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        if (typeof result.continuation?.available !== 'boolean') {
          throw new Error('The running API does not provide checkpoint information. Restart the orchestrator service, then reopen Continue workflow.');
        }
        setCheckpoint(result.continuation); setError('');
        if (result.continuation.steps) setSteps(result.continuation.steps);
        if (result.continuation.saved_step !== undefined) setSavedStep(result.continuation.saved_step);
        const saved = operation.current;
        const attempts = result.run.state?.continuations;
        if (saved && operation.unresolved && Array.isArray(attempts) && attempts.some(item => object(item).request_id === saved.id)) operation.settle(saved, 'accepted', { checkpoint: saved.origin || saved.result?.checkpoint || run.updated_at });
      })
      .catch(reason => { if (!controller.signal.aborted) setError(String(reason)); });
    return () => controller.abort();
  }, [open, runUrl, run.updated_at]);
  const continueRun = async () => {
    if (lock.current || disabled || !operation.unresolved && !checkpoint?.available) return;
    lock.current = true; setBusy(true); setError('');
    let attempt = operation.unresolved ? operation.current : undefined;
    try {
      const observation = await get<{ run: WorkflowRun; continuation: NonNullable<typeof checkpoint> }>(runUrl);
      if (attempt && operation.unresolved && Array.isArray(observation.run.state?.continuations) && observation.run.state.continuations.some(item => object(item).request_id === attempt!.id)) {
        operation.settle(attempt, 'accepted', { checkpoint: attempt.origin || attempt.result?.checkpoint || run.updated_at }); return;
      }
      if (!operation.unresolved) {
        if (!observation.continuation.available) throw new Error(observation.continuation.reason || 'Continuation is unavailable');
        if (observation.run.updated_at !== run.updated_at || observation.continuation.requires_extension !== checkpoint?.requires_extension) {
          setCheckpoint(observation.continuation); throw new Error('The checkpoint changed. Review the latest task state before continuing.');
        }
        let legacyId: string | undefined;
        try { legacyId = localStorage.getItem(`orchestrator.continue.v1:${run.run_id}:${run.updated_at}`) || undefined; } catch { /* New identities remain available in memory. */ }
        attempt = operation.prepare({ additional_steps: checkpoint?.requires_extension ? 20 : 0, ...(fromStep && !rerunScope ? { from_step: fromStep } : {}) }, 0, legacyId, run.updated_at);
      }
      if (!attempt?.request) return;
      await post(`/api/workflows/runs/${encodeURIComponent(run.run_id)}/continue`, { request_id: attempt.id, ...attempt.request, ...(rerunScope ? { rerun_scope: true } : {}) });
      operation.settle(attempt, 'accepted', { checkpoint: attempt.origin || run.updated_at });
      try {
        const key = `orchestrator.continue.v1:${run.run_id}:${run.updated_at}`;
        if (localStorage.getItem(key) === attempt.id) localStorage.removeItem(key);
      } catch { /* Receipt remains in memory. */ }
    } catch (reason) {
      if (attempt) { operation.settle(attempt, 'uncertain', undefined, String(reason)); return; }
      setError(`${String(reason)}. Acceptance is unconfirmed. Check the saved request before starting another continuation.`);
    } finally { lock.current = false; setBusy(false); }
  };
  return { checkpoint, fromStep, setFromStep, steps, savedStep, stepLabel, actionLabel, error, busy, operation, accepted, continueRun,
    blocked: disabled || busy || !operation.unresolved && !checkpoint?.available };
}

export function ContinueRun({ run, disabled, defaultOpen = false, rerunScope = false }: { run: RunIdentity; disabled: boolean; defaultOpen?: boolean; rerunScope?: boolean }) {
  // Resuming from the failed step is the default recovery; starting over is the exception.
  const [open, setOpen] = useState(defaultOpen || ['paused', 'failed', 'interrupted'].includes(run.status));
  const { checkpoint, fromStep, setFromStep, steps, savedStep, stepLabel, actionLabel, error, busy, operation, accepted, continueRun, blocked } = useContinueRun({ run, disabled, open, rerunScope });
  const continueButton = <Button disabled={blocked} onClick={() => { void continueRun(); }}>
    {busy ? 'Submitting…' : operation.unresolved ? 'Check saved continuation' : actionLabel}
  </Button>;
  return <details className="restart-run" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{rerunScope ? 'Keep this workflow and rerun' : 'Continue workflow'}</summary>
    <h4>How to continue</h4>
    {rerunScope && <p>Use this when the split isn't needed, for example after you added the missing context or the work already exists on the branch. The saved split is discarded and <code>{checkpoint?.step || 'the stopped step'}</code> runs again in this task, so mission links stay intact. It may stop with the same split again.</p>}
    <ol>
      <li>Check why it stopped and fix anything outside the workflow first, such as a usage limit, missing credentials or a broken local environment.</li>
      <li>Choose <strong>{actionLabel}</strong>{checkpoint?.step ? <> to resume at <code>{checkpoint.step}</code></> : null}. {fromStep ? 'Steps before it are skipped.' : 'Completed steps are skipped.'}</li>
      <li>Follow progress on this page. If the workflow stops again, it returns here with the new cause.</li>
    </ol>
    {checkpoint && !checkpoint.available && <p>Continuing isn't possible for this run. Use Start over as a new task below to run it again from the beginning.</p>}
    <p>Retries the step where this task stopped, in this same task. Completed steps are skipped and their outputs are kept. If the agent's earlier conversation can't be restored after a restart, the step starts a fresh conversation with the saved plan and results. The unfinished step may repeat actions it already started.</p>
    {checkpoint?.step === 'validate' && <p>Continuing final validation runs fresh automated checks and authorizes up to three repair rounds. Repeated failures stop for your review. Earlier results are retained; resolve environment blockers before continuing.</p>}
    <p>Restore your allowance before continuing after a usage limit. Publication can proceed if it was enabled for this run.</p>
    {!checkpoint && !error && <p role="status">Loading checkpoint…</p>}
    {!rerunScope && steps.length > 0 ? <label className="restart-step">Start from step{' '}
      <NativeSelect value={fromStep} disabled={busy || operation.unresolved} onChange={event => setFromStep(event.target.value === savedStep ? '' : event.target.value)}>
        {!steps.some(step => step.step_id === savedStep) && <option value="">Saved step</option>}
        {steps.map(step => step.step_id === savedStep ? <option key={step.step_id} value="">{step.label} (saved step)</option>
          : <option key={step.step_id} value={step.step_id}>{step.label}</option>)}
      </NativeSelect></label>
      : checkpoint?.step && <p>Continue from: <code>{checkpoint.step}</code></p>}
    {fromStep && <p>Restarting from <strong>{stepLabel(fromStep)}</strong> runs it and every step after it again, in this same task. The worktree keeps its latest commits and files, and the step uses the newest saved outputs, agent conversations and current workflow and role definitions. Nothing is rolled back.</p>}
    {checkpoint?.review_refresh_required && <p>Your workspace and implementation are kept. Review rules changed, so completed work needs fresh reviewer approval before finishing. Continue also authorizes fresh final checks and up to three repair rounds.</p>}
    {checkpoint?.requires_extension && <p role="status">The {checkpoint.iteration_limit}-step budget is used up. Allow another 20 steps? The new limit will be {checkpoint.next_iteration_limit}.</p>}
    {checkpoint && !checkpoint.available && <p>{checkpoint.reason}</p>}
    {error && !accepted && <p className="error" role="alert">{error}</p>}
    {operation.unresolved && operation.current?.warning && <p role="alert" className="error">{operation.current.warning}. Acceptance is unconfirmed. Check the saved continuation.</p>}
    {!operation.durable && <p role="alert">Request identity is held only in memory. Keep this page open.</p>}
    {accepted && <p role="status">Continuation accepted. This run will update as it progresses.</p>}
    {!accepted && continueButton}
  </details>;
}

export function RestartRun({ run, disabled, select }: { run: RunIdentity; disabled: boolean; select: (id: string, taskId?: string) => void }) {
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<WorkflowRun>();
  const [sourceTaskId, setSourceTaskId] = useState<string>();
  const [destination, setDestination] = useState<{ path: string; kind: string } | null>(null);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [omitUnavailable, setOmitUnavailable] = useState(false);
  const [definition, setDefinition] = useState<WorkflowDefinition>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [accepted, setAccepted] = useState<{ run_id: string; task_id?: string }>();
  const lock = useRef(false);
  const storageKey = `orchestrator.restart.v1.${run.run_id}`;
  const restartOperation = useOperation<Record<string, unknown>>(`restart:${run.run_id}`, 'restart');
  useEffect(() => {
    if (!open) return;
    setSource(undefined); setDefinition(undefined); setError('');
    const controller = new AbortController();
    Promise.all([
      get<{ run: WorkflowRun; task_id?: string; attachments?: Attachment[]; restart_workspace?: { path: string; kind: string } | null }>(`/api/workflows/runs/${encodeURIComponent(run.run_id)}`, controller.signal),
      get<{ workflows: WorkflowDefinition[] }>('/api/workflows', controller.signal),
    ]).then(([saved, metadata]) => {
      if (controller.signal.aborted) return;
      setSource(saved.run); setSourceTaskId(saved.task_id); setAttachments(saved.attachments || []);
      setDestination(saved.restart_workspace || null);
      setDefinition(metadata.workflows.find(item => item.name === saved.run.workflow_name));
      setError('');
    }).catch(reason => { if (!controller.signal.aborted) setError(String(reason)); });
    return () => controller.abort();
  }, [open, run.run_id]);
  useEffect(() => {
    const result = restartOperation.current?.status === 'accepted' ? restartOperation.current.result : undefined;
    if (result?.run_id) setAccepted({ run_id: result.run_id, task_id: result.task_id });
  }, [restartOperation.current]);
  const variables = source?.config.variables as JsonObject | undefined;
  const valid = variables && typeof variables.cwd === 'string' && typeof variables.task_description === 'string';
  const stopped = source && ['interrupted', 'failed', 'cancelled', 'paused'].includes(source.status);
  const destinationAvailable = !sourceTaskId || !!destination;
  const restart = async () => {
    if (lock.current || disabled || !source || !valid || !stopped || !definition || !destinationAvailable) return;
    lock.current = true; setBusy(true); setError('');
    let attempt = restartOperation.unresolved ? restartOperation.current : undefined;
    try {
      let legacy: Record<string, unknown> | undefined;
      try { const stored = localStorage.getItem(storageKey); legacy = stored ? JSON.parse(stored) : undefined; } catch { /* Use in-memory recovery. */ }
      const request = attempt && restartOperation.unresolved ? attempt.request : legacy || {
        run_id: crypto.randomUUID(), workflow: source.workflow_name,
        variables: { ...variables, ...(destination ? { cwd: destination.path } : {}) },
        copy_from_task_id: sourceTaskId, omit_unavailable_attachments: omitUnavailable,
      };
      if (!request || typeof request.run_id !== 'string' || request.workflow !== source.workflow_name || !request.variables || typeof request.variables !== 'object') throw new Error('Saved restart request is invalid.');
      attempt = restartOperation.prepare(request, 0, request.run_id);
      // A saved attempt is observed before explicit replay. Reload never submits.
      try {
        const found = await get<{ run: WorkflowRun; task_id?: string }>(`/api/workflows/runs/${encodeURIComponent(request.run_id)}`);
        const result = { run_id: found.run.run_id, ...(found.task_id ? { task_id: found.task_id } : {}) };
        const receipt = restartOperation.settle(attempt, 'accepted', result); if (restartOperation.isCurrent(attempt) && receipt.result?.run_id) setAccepted({ run_id: receipt.result.run_id, task_id: receipt.result.task_id }); return;
      } catch (reason) { if (!(reason instanceof ApiError) || reason.status !== 404) throw reason; }
      const result = await post<{ run_id: string; task_id?: string }>(`/api/workflows/${encodeURIComponent(String(request.workflow))}/submit`, {
        run_id: request.run_id, variables: request.variables, copy_from_task_id: request.copy_from_task_id, omit_unavailable_attachments: request.omit_unavailable_attachments,
      });
      const receipt = restartOperation.settle(attempt, 'accepted', { run_id: result.run_id, ...(result.task_id ? { task_id: result.task_id } : {}) });
      if (restartOperation.isCurrent(attempt) && receipt.result?.run_id) setAccepted({ run_id: receipt.result.run_id, task_id: receipt.result.task_id });
      try { const old = JSON.parse(localStorage.getItem(storageKey) || 'null'); if (old?.run_id === request.run_id) localStorage.removeItem(storageKey); } catch { /* Receipt is retained in memory. */ }
    } catch (reason) {
      if (attempt) { restartOperation.settle(attempt, 'uncertain', undefined, String(reason)); return; }
      setError(`${String(reason)}. Your exact saved inputs are retained. Check this request before starting another.`);
    } finally { lock.current = false; setBusy(false); }
  };
  return <details className="restart-run" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Start over as a new task</summary>
    <p>Creates a separate task and runs every step again from the beginning, using the saved inputs. To pick up where this task stopped, use Continue workflow instead. Available task attachments are copied into independent ownership for the new task. Removing either worktree deletes only its own attachments. This does not continue saved progress.</p>
    {open && !source && !error && <p role="status">Loading saved inputs…</p>}
    {source && <>
      <p>Project: <code>{valid ? variables.cwd as string : 'Unavailable'}</code></p>
      {destination && <p>Restart destination: {destination.kind === 'main' ? 'Main workspace' : 'Current worktree'} <code>{destination.path}</code>. Workspace isolation applies to the new task.</p>}
      {!destinationAvailable && <p className="error" role="alert">No active restart workspace is available. Restore the repository Main workspace, then reopen Start over as a new task. Your saved request is retained.</p>}
      {valid && <p className="restart-task">{variables.task_description as string}</p>}
      <p>{!definition ? 'Workflow definition unavailable.' : definition.publication_policy === 'required' ||
        (definition.publication_policy === 'optional' && !['false', '0', 'no'].includes(String(variables?.create_mr ?? false).toLowerCase()))
        ? 'This run may push commits and publish a PR/MR.' : 'PR/MR publication is disabled for this run.'}</p>
      {!valid && <p className="error">Saved project or task inputs are missing. Start a task from Task home.</p>}
      {!stopped && <p>This run is no longer stopped. Refresh the page before restarting.</p>}
      {!!attachments.length && <p>{attachments.filter(file => file.state === 'ready').length} attachments will be copied to the new task.</p>}
      {attachments.some(file => file.state !== 'ready') && <div><p>Unavailable files: {attachments.filter(file => file.state !== 'ready').map(file => file.filename).join(', ')}. Start a task from its workspace to reselect these files, or explicitly omit them here.</p><label><Checkbox checked={omitUnavailable} onCheckedChange={setOmitUnavailable} />Restart without unavailable attachments</label></div>}
      <details><summary>Saved workflow inputs</summary><pre>{JSON.stringify(variables, null, 2)}</pre></details>
    </>}
    {error && !accepted && <p className="error" role="alert">{error}</p>}
    {restartOperation.unresolved && restartOperation.current?.warning && <p role="alert" className="error">{restartOperation.current.warning}. Acceptance is unconfirmed. Check the saved restart.</p>}
    {!restartOperation.durable && <p role="alert">Restart recovery is held only in memory. Keep this page open.</p>}
    {accepted ? <p role="status">New run accepted: <Button onClick={() => select(accepted.run_id, accepted.task_id)}>View run {accepted.run_id.slice(0, 12)}</Button></p>
      : <Button disabled={disabled || busy || !valid || !stopped || !definition || !destinationAvailable || (attachments.some(file => file.state !== 'ready') && !omitUnavailable)} onClick={() => { void restart(); }}>
        {busy ? 'Submitting…' : restartOperation.unresolved ? 'Check saved restart request' : 'Start over as a new task'}
      </Button>}
  </details>;
}

