import { useState } from 'react';
import { Link } from 'react-router';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { post } from '../api';
import { useResource } from '../useResource';
import { Badge, statusVariant } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { EmptyState } from '../components/ui/EmptyState';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { Step } from '../components/TaskPlanDraft';
import type { InterviewWorkflow } from '../types';

type Filter = 'all' | 'unrated' | 'good' | 'bad';
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' }, { id: 'unrated', label: 'Not rated' }, { id: 'good', label: 'Good' }, { id: 'bad', label: 'Bad' },
];

function money(value: number, estimated: boolean) {
  return `${estimated ? '~' : ''}$${value.toFixed(2)}`;
}

/** One interviewer-built workflow: its steps, the tasks that ran it, and the vote. */
function WorkflowCard({ workflow, onChanged }: { workflow: InterviewWorkflow; onChanged: () => void }) {
  const [note, setNote] = useState(workflow.vote_note);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const path = `/api/interview-workflows/${encodeURIComponent(workflow.workflow_name)}/vote`;

  async function vote(value: 'good' | 'bad' | null) {
    setBusy(true); setFailure('');
    try { await post(path, { vote: value, note }); onChanged(); }
    catch (reason) { setFailure(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }

  const toggle = (value: 'good' | 'bad') => vote(workflow.vote === value ? null : value);
  const cost = workflow.tasks.reduce((sum, task) => sum + task.usage.cost_usd, 0);
  const minutes = workflow.tasks.reduce((sum, task) => sum + task.usage.agent_minutes, 0);
  const estimated = workflow.tasks.some(task => task.usage.estimated);

  return <Card className={`interview-workflow${workflow.vote ? ` is-${workflow.vote}` : ''}`}>
    <header className="interview-workflow-header">
      <div>
        <h2>{workflow.title}</h2>
        <p className="muted">{workflow.plan_title || 'Single task'} · {new Date(workflow.created_at).toLocaleString()}
          {workflow.tasks.length > 0 && ` · ${money(cost, estimated)} · ${minutes.toFixed(0)} agent min`}</p>
      </div>
      <div className="interview-workflow-vote" role="group" aria-label={`Rate ${workflow.title}`}>
        <Button className="vote-good" disabled={busy} aria-pressed={workflow.vote === 'good'}
          onClick={() => toggle('good')}><ThumbsUp aria-hidden="true" />Good</Button>
        <Button className="vote-bad" disabled={busy} aria-pressed={workflow.vote === 'bad'}
          onClick={() => toggle('bad')}><ThumbsDown aria-hidden="true" />Bad</Button>
      </div>
    </header>
    {!!workflow.chain.length && <ol className="task-plan-chain">{workflow.chain.map(step => <Step key={step.id} step={step} />)}</ol>}
    {workflow.rationale && <p className="muted">{workflow.rationale}</p>}
    {workflow.tasks.length > 0 && <ul className="interview-workflow-runs">
      {workflow.tasks.map(task => <li key={task.task_id}>
        <Badge variant={statusVariant(task.status)}>{task.status}</Badge>
        <Link to={`/tasks/${encodeURIComponent(task.task_id)}`}>{task.title.slice(0, 90)}{task.title.length > 90 ? '…' : ''}</Link>
        <span className="muted">{money(task.usage.cost_usd, task.usage.estimated)} · {task.usage.agent_minutes} min</span>
      </li>)}
    </ul>}
    <label className="interview-workflow-note">Why (the interviewer reads this)
      <textarea rows={2} value={note} disabled={busy} placeholder="For example: review loop was overkill for a backend change"
        onChange={event => setNote(event.target.value)} />
    </label>
    {workflow.vote && note !== workflow.vote_note &&
      <Button disabled={busy} onClick={() => vote(workflow.vote)}>Save note</Button>}
    {failure && <p role="alert" className="error">{failure}</p>}
  </Card>;
}

/**
 * Every workflow the task interviewer built, newest first. Marking one good or
 * bad (with a note) feeds it back into the interviewer as an example to copy or avoid.
 */
export function InterviewWorkflowsPage() {
  const { data, error, loading, refresh } = useResource<InterviewWorkflow[]>('/api/interview-workflows', 10000);
  const [filter, setFilter] = useState<Filter>('all');
  const shown = (data || []).filter(workflow => filter === 'all' || (filter === 'unrated' ? !workflow.vote : workflow.vote === filter));
  return <section className="interview-workflows-page">
    <PageHeader title="Rated workflows" description="Workflows the interviewer built for each task. Mark them good or bad; the interviewer copies the good ones and avoids the bad ones." />
    <div className="interview-workflow-filters" role="group" aria-label="Filter">
      {FILTERS.map(option => <Button key={option.id} variant="ghost" size="sm" aria-pressed={filter === option.id}
        onClick={() => setFilter(option.id)}>{option.label}</Button>)}
    </div>
    {error && <ResourceState error>{error}</ResourceState>}
    {loading && <ResourceState>Loading workflows…</ResourceState>}
    {data && !shown.length && <EmptyState title={data.length ? 'Nothing here' : 'No interviewer workflows yet'}>
      {data.length ? 'No workflow matches this filter.' : 'Start a plan from the Interviewer chat; each workflow item it runs shows up here.'}
    </EmptyState>}
    {shown.map(workflow => <WorkflowCard key={`${workflow.workflow_name}-${workflow.vote_note}`} workflow={workflow} onChanged={refresh} />)}
  </section>;
}
