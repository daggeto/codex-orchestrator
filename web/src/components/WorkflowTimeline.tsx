import { useState } from 'react';
import { Link } from 'react-router';
import { Badge, statusVariant } from './ui/Badge';
import type { StepExecution } from '../types';
import { workflowStepLabel } from '../workflowLabels';
import { useResource } from '../useResource';
export function WorkflowTimeline({ steps, taskId }: { steps: StepExecution[]; taskId?: string }) {
  return <ol className="workflow-timeline">{steps.map(step => <li key={step.execution_id}>
    <div className="step-heading"><strong>{workflowStepLabel(step.step_id)}</strong><Badge variant={statusVariant(step.status)}>{step.status}</Badge><small>Attempt {step.attempt}</small></div>
    {step.agent_id && <> · <Link to={`/agents/${step.agent_id}${taskId ? `?task_id=${encodeURIComponent(taskId)}` : ''}`}>Agent</Link></>}
    {step.parent_id && <small>Branch of {steps.find(parent => parent.execution_id === step.parent_id)?.step_id || step.parent_id}</small>}
    {step.dependencies.length > 0 && <small>After {step.dependencies.map(id => steps.find(item => item.execution_id === id)?.step_id || id).join(', ')}</small>}
    <StepResult step={step} taskId={taskId} />
  </li>)}</ol>;
}
/** Step outputs can be large, so they load only when someone opens them. */
function StepResult({ step, taskId }: { step: StepExecution; taskId?: string }) {
  const [open, setOpen] = useState(false);
  const inline = step.output !== undefined;
  const lazy = useResource<{ output: unknown }>(open && !inline && taskId ? `/api/tasks/${encodeURIComponent(taskId)}/steps/${encodeURIComponent(step.execution_id)}/output` : null, 0);
  const output = inline ? step.output : lazy.data?.output;
  return <details onToggle={e => setOpen(e.currentTarget.open)}><summary>Execution result</summary>
    {open && (output !== undefined ? <pre>{JSON.stringify(output, null, 2)}</pre>
      : lazy.error ? <p className="error" role="alert">Could not load the result: {lazy.error}</p>
      : !inline && !taskId ? <p>No result recorded.</p>
      : step.output_bytes === 0 ? <pre>{'{}'}</pre> : <p role="status">Loading result…</p>)}
  </details>;
}
