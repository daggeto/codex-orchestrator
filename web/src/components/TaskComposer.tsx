import { Checkbox } from './ui/primitives/checkbox';
import { NativeSelect } from './ui/primitives/native-select';
import { Input } from './ui/primitives/input';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { get, post, submissionIdentity, clearSubmissionIdentity } from '../api';
import { Card } from './ui/Card';
import { Badge } from './ui/Badge';
import { Chat } from './Chat';
import { Button } from './ui/Button';
import { useOperation } from '../useOperation';
import type { OperationAttempt } from '../operationState';
import { useResource } from '../useResource';
import type { BranchList, DesignFile, ProviderInfo, PullRequestList, Role, TaskPreset, WorkflowDefinition, WorkspaceRecord } from '../types';
import { pullRequestPath } from './PullRequestList';
import { PullRequestBadges, PullRequestIcon } from './PullRequestState';
import { Notice } from './ui/Notice';

const OTHER_DESIGN_FILE = '__other__';

const CODEX_MODELS = [
  'gpt-6.1-sol',
  'gpt-6-astra',
  'gpt-6.1-terra',
  'gpt-6-sol',
  'gpt-6-luna',
  'gpt-5.6-sol',
  'gpt-5.6-terra',
  'gpt-5.6-luna',
];

export function TaskComposer({ workspace, stale = false, preset, onSubmitted }: {
  workspace: WorkspaceRecord; stale?: boolean;
  /** Preselected settings, e.g. from a brief pull request; the user can still change them. */
  preset?: TaskPreset; onSubmitted?: (taskId: string) => void;
}) {
  const navigate = useNavigate();
  const draftKey = preset?.draftKey || `workspace:${workspace.workspace_id}`;
  const submissionKey = `${draftKey}:submission`;
  useState(() => {
    // Seed the prompt once; a draft the user already typed wins.
    try { if (preset?.prompt && !sessionStorage.getItem(draftKey)) sessionStorage.setItem(draftKey, preset.prompt); } catch { /* Unavailable storage leaves the draft empty. */ }
    return null;
  });
  const [kind, setKind] = useState('workflow');
  const [workflow, setWorkflow] = useState(preset?.workflow || 'small-change');
  const [role, setRole] = useState('');
  const [model, setModel] = useState('gpt-6.1-sol');
  const [effort, setEffort] = useState('medium');
  const [recipe, setRecipe] = useState('');
  const [isolation, setIsolation] = useState('auto');
  const [publish, setPublish] = useState(!!preset?.publish);
  const [branch, setBranch] = useState(preset?.branch || '');
  const [continueBranch, setContinueBranch] = useState(preset?.checkout === 'existing');
  const branchChoice = workspace.kind === 'main' && (isolation !== 'never' || continueBranch);
  const branches = useResource<BranchList>(branchChoice ? `/api/repositories/${encodeURIComponent(workspace.repository_id)}/branches` : null, 0);
  const pulls = useResource<PullRequestList>(branchChoice ? pullRequestPath(workspace.repository_id) : null, 0);
  const branchPull = branch ? pulls.data?.pull_requests.find(item => item.head === branch && !item.cross_repository) : undefined;
  const branchInfo = branches.data?.branches.find(item => item.name === branch);
  const existingCheckout = !!branch && continueBranch;
  const [designChoice, setDesignChoice] = useState('');
  const [designPath, setDesignPath] = useState('');
  const workflows = useResource<{ workflows: WorkflowDefinition[] }>('/api/workflows', 0);
  const roles = useResource<{ roles: Role[] }>('/api/roles', 0);
  const providers = useResource<{ providers: ProviderInfo[] }>('/api/providers', 0);
  const selectedRole = roles.data?.roles.find(item => item.name === role);
  const providerId = selectedRole?.backend || 'codex';
  const provider = providers.data?.providers.find(item => item.id === providerId);
  const providerRoles = roles.data?.roles.filter(item => item.backend === providerId) || [];
  const models = [...new Set([...(provider ? provider.models.map(item => item.id) : providerId === 'codex' ? CODEX_MODELS : []), ...providerRoles.flatMap(item => item.model ? [item.model] : [])])];
  const effortLevels = provider?.capabilities.reasoning_effort_levels || ['low', 'medium', 'high', 'xhigh'];
  const recipes = useResource<{ skills: { name: string; roles: string[] }[] }>('/api/skills', 0);
  const operation = useOperation<Record<string, unknown>>(preset?.draftKey ? `${preset.draftKey}:task` : `workspace:${workspace.workspace_id}:task`, 'task');
  const [recovering, setRecovering] = useState(false);
  useEffect(() => {
    if (operation.current) return;
    try {
      const legacy = JSON.parse(sessionStorage.getItem(submissionKey) || 'null');
      if (typeof legacy?.key === 'string' && typeof legacy.fingerprint === 'string') operation.prepare(JSON.parse(legacy.fingerprint), 0, legacy.key);
    } catch { /* Invalid legacy evidence is retained for inspection. */ }
  }, [workspace.workspace_id, operation.current]);
  useEffect(() => {
    const attempt = operation.current;
    if (!attempt || !operation.unresolved) return;
    const controller = new AbortController();
    // Bounded history observation is evidence of acceptance only when the key matches.
    void get<{ tasks: { task_id: string; idempotency_key?: string }[] }>(`/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/tasks?limit=100`, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      const task = result.tasks.find(item => item.idempotency_key === attempt.id);
      if (task) { operation.settle(attempt, 'accepted', { task_id: task.task_id }); clearSubmissionIdentity(submissionKey, attempt.id); }
    }).catch(() => { /* Absence or failed observation never proves rejection. */ });
    return () => controller.abort();
  }, [operation.current?.id, operation.unresolved, workspace.workspace_id]);
  const selectedWorkflow = workflows.data?.workflows.find(item => item.name === workflow);
  const designInput = kind === 'workflow' && !!selectedWorkflow?.design_input;
  const designFiles = useResource<{ files: DesignFile[] }>(designInput ? `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/design-files` : null, 0);
  const designFile = !designInput ? '' : designChoice === OTHER_DESIGN_FILE ? designPath.trim() : designChoice;
  const designReady = !designInput || designChoice !== OTHER_DESIGN_FILE || designFile.startsWith('/');
  const ready = kind === 'workflow' ? !!selectedWorkflow && !workflows.error && designReady :
    (!role || !!roles.data?.roles.some(item => item.name === role) && !roles.error) &&
    (!recipe || !!recipes.data?.skills.some(item => item.name === recipe) && !recipes.error);
  async function send(attempt: OperationAttempt<Record<string, unknown>>) {
    try {
      const result = await post<{ task_id: string }>('/api/tasks', { ...attempt.request, idempotency_key: attempt.id });
      operation.settle(attempt, 'accepted', { task_id: result.task_id });
      clearSubmissionIdentity(submissionKey, attempt.id);
      if (operation.isCurrent(attempt)) {
        if (preset?.draftKey) { try { sessionStorage.removeItem(draftKey); } catch { /* Nothing to clear. */ } }
        navigate(`/tasks/${encodeURIComponent(result.task_id)}`);
        onSubmitted?.(result.task_id);
      }
    } catch (reason) {
      const receipt = operation.settle(attempt, 'uncertain', undefined, String(reason));
      if (receipt.status === 'accepted') return;
      throw reason;
    }
  }
  return <Card className="task-composer"><div className="composer-heading"><div><h2>Start a task</h2><p className="resource-path">{workspace.path}</p></div><Badge>{workspace.kind === 'main' ? 'Main' : workspace.branch || 'Worktree'}</Badge></div>
    <div className="execution-summary"><span>Checkout: {workspace.kind !== 'main' ? 'Reuse selected worktree' : existingCheckout ? `Continue on ${branch}` : isolation === 'never' ? 'Use Main' : branch ? `New worktree from ${branch}` : isolation === 'always' ? 'New worktree' : 'Isolate when needed'}</span><span>{kind === 'agent' ? 'Agent conversation' : selectedWorkflow?.publication_policy === 'required' ? 'Publishes approved commits' : selectedWorkflow?.publication_policy === 'optional' && publish ? 'Create draft PR/MR' : 'PR/MR publication disabled'}</span></div>
    <Chat error={operation.current?.warning || ''} attachmentLocked={operation.unresolved} acceptedAttachmentDraft={operation.current?.status === 'accepted' ? operation.current.result?.attachment_draft_id : undefined} label="Start a task" draftKey={draftKey} messages={[]} attachmentContext={{ workspaceId: workspace.workspace_id }} submitLabel="Start task" disabled={stale || workspace.status !== 'active'} submitDisabled={!ready || !!operation.unresolved || recovering} submitReason={stale ? 'Workspace state is stale. Wait for fresh data before starting; your draft stays editable.' : !designReady ? 'Enter the absolute path of a design folder, or choose None.' : !ready ? 'Load valid settings for this execution mode before starting. Your draft stays editable.' : operation.unresolved ? 'A saved request needs reconciliation before another task can start.' : undefined}
      toolbar={<div className="composer-settings">
        <label>Execution<NativeSelect value={kind} onChange={event => setKind(event.target.value)}><option value="workflow">Workflow</option><option value="agent">Agent conversation</option></NativeSelect></label>
        {kind === 'workflow' ? <><label>Workflow<NativeSelect value={workflow} onChange={event => setWorkflow(event.target.value)}>
          {workflows.data?.workflows.map(item => <option key={item.name} value={item.name}>{item.name}</option>)}</NativeSelect></label>
          <p>{selectedWorkflow?.description}</p>
          <p>Team: {selectedWorkflow?.required_roles.join(', ')}</p>
          {selectedWorkflow?.publication_policy === 'optional' && <label><Checkbox checked={publish} onCheckedChange={setPublish} />Create draft PR/MR</label>}
          {selectedWorkflow?.publication_policy === 'required' && <p>This workflow publishes the approved commits.</p>}
          {designInput && <label>Design<NativeSelect value={designChoice} onChange={event => setDesignChoice(event.target.value)}>
            <option value="">None, UX agent designs it</option>
            {designFiles.data?.files.map(item => <option key={item.path} value={item.path} disabled={!!item.error}>{item.error ? `${item.label}: ${item.error}` : `${item.name} · ${item.screens} ${item.screens === 1 ? 'screen' : 'screens'} (${item.label})`}</option>)}
            <option value={OTHER_DESIGN_FILE}>Other design folder…</option></NativeSelect></label>}
          {designInput && designChoice === OTHER_DESIGN_FILE && <label>Design folder path<Input value={designPath} placeholder="/Users/you/project/design/home-dashboard" onChange={event => setDesignPath(event.target.value)} /></label>}
          {designInput && <p>{designFile ? 'The UX agent uses this design as direction and maps it to the project\'s own components.' : 'No design yet? '}{!designFile && <Link to={`/workspaces/${encodeURIComponent(workspace.workspace_id)}/design`}>Write a design brief</Link>}</p>}</> : <>
          <label>Role<NativeSelect value={role} onChange={event => {
            const next = roles.data?.roles.find(item => item.name === event.target.value);
            if ((next?.backend || 'codex') !== providerId) { setModel(''); setEffort(''); }
            setRole(event.target.value); setRecipe('');
          }}><option value="">Default Codex</option>{roles.data?.roles.map(item => <option key={item.name}>{item.name}</option>)}</NativeSelect></label>
          <label>Model<NativeSelect value={model} onChange={event => setModel(event.target.value)}><option value="">Role default</option>{models.map(value => <option key={value} value={value}>{value}</option>)}</NativeSelect></label>
          <label>Effort<NativeSelect value={effort} onChange={event => setEffort(event.target.value)}><option value="">Role default</option>{effortLevels.map(value => <option key={value}>{value}</option>)}</NativeSelect></label>
          <label>Recipe<NativeSelect value={recipe} onChange={event => setRecipe(event.target.value)}><option value="">None</option>{recipes.data?.skills.filter(item => !item.roles?.length || item.roles.includes(role)).map(item => <option key={item.name}>{item.name}</option>)}</NativeSelect></label>
        </>}
        {workspace.kind === 'main' && !existingCheckout && <label>Workspace<NativeSelect value={isolation} onChange={event => setIsolation(event.target.value)}><option value="auto">Isolate when needed</option><option value="always">New worktree</option><option value="never">Use Main</option></NativeSelect></label>}
        {branchChoice && <label>Base branch<NativeSelect value={branch} onChange={event => {
          setBranch(event.target.value);
          setContinueBranch(false);
        }}>
          <option value="">Current checkout{branches.data?.current ? ` (${branches.data.current})` : ''}</option>
          {branch && !branches.data?.branches.some(item => item.name === branch) && <option value={branch}>{branch}</option>}
          {!!pulls.data?.pull_requests.length && <optgroup label="Open pull requests">{pulls.data.pull_requests.filter(item => !item.cross_repository).map(item =>
            <option key={`pr-${item.number}`} value={item.head}>#{item.number} {item.head}</option>)}</optgroup>}
          {!!branches.data?.branches.length && <optgroup label="Branches">{branches.data.branches.filter(item => !pulls.data?.pull_requests.some(pull => pull.head === item.name)).map(item =>
            <option key={item.name} value={item.name}>{item.name}{item.name === branches.data?.default ? ' (default)' : ''}{item.local ? '' : ' (origin)'}</option>)}</optgroup>}
        </NativeSelect></label>}
        {branchChoice && branch && <label><Checkbox checked={continueBranch} onCheckedChange={setContinueBranch} />
          {branchPull ? `Continue on this branch (push to PR #${branchPull.number})` : 'Continue on this branch instead of a new one'}</label>}
        {branchChoice && branchPull && <p className="composer-pull"><PullRequestIcon pull={branchPull} /><a href={branchPull.url} target="_blank" rel="noreferrer">#{branchPull.number} {branchPull.title}</a><PullRequestBadges pull={branchPull} counts={false} /></p>}
        {branchChoice && branches.error && <Notice tone="danger" title="Couldn't load branches.">{branches.error}</Notice>}
      </div>}
      onSubmit={async (prompt, attachments) => {
        const settings = kind === 'workflow' ? { workflow, variables: {
          create_mr: selectedWorkflow?.publication_policy === 'required' ||
            (selectedWorkflow?.publication_policy === 'optional' && publish),
          ...(designFile ? { design_file: designFile } : {}),
        } } : { role: role || undefined, model: model || undefined, effort: effort || undefined, recipe: recipe || undefined };
        const branchSettings: { base_branch?: string; checkout?: string } = !branchChoice || !branch ? {} : existingCheckout ? { base_branch: branch, checkout: 'existing' }
          : { base_branch: branchInfo && !branchInfo.local ? `origin/${branch}` : branch, checkout: 'new' };
        const sourcePr = preset?.githubPr && existingCheckout && branch === preset.branch ? { github_pr: preset.githubPr } : {};
        const payload = { workspace_id: workspace.workspace_id, prompt, kind, isolation: branchSettings.base_branch && isolation !== 'never' ? 'always' : isolation,
          settings: { ...settings, ...branchSettings, ...sourcePr }, ...attachments };
        const key = submissionIdentity(submissionKey, payload);
        await send(operation.prepare(payload, 0, key));
      }} />
    {operation.unresolved && <Button disabled={recovering || stale} onClick={async () => {
      if (!operation.current?.request || recovering) return;
      setRecovering(true);
      try { await send(operation.current); } catch { /* The reconciled operation owns feedback. */ } finally { setRecovering(false); }
    }}>{recovering ? 'Checking saved attempt…' : 'Check saved task attempt'}</Button>}
    {operation.current?.status === 'accepted' && operation.current.result?.task_id && <p role="status">Task accepted: <Button onClick={() => navigate(`/tasks/${encodeURIComponent(operation.current!.result!.task_id)}`)}>Open task</Button></p>}
    {!operation.durable && <p role="alert">Request storage is unavailable. Recovery works only while this page stays open.</p>}
    {designInput && designFiles.error && <p role="alert" className="error">Designs: {designFiles.error} <Button onClick={designFiles.refresh}>Retry designs</Button></p>}
    {([['Workflow definitions', workflows], ['Roles', roles], ['Recipes', recipes]] as const).map(([label, resource]) =>
      <div key={label}>{resource.loading && <p role="status">Loading {label.toLowerCase()}…</p>}{resource.error && <p role="alert" className="error">{label}: {resource.error} <Button onClick={resource.refresh}>Retry {label.toLowerCase()}</Button></p>}</div>)}
  </Card>;
}
