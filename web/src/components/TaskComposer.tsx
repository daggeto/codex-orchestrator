import { Checkbox } from './ui/primitives/checkbox';
import { NativeSelect } from './ui/primitives/native-select';
import { Input } from './ui/primitives/input';
import { useEffect, useId, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { ApiError, get, post, submissionIdentity, clearSubmissionIdentity } from '../api';
import { Card } from './ui/Card';
import { Menu } from '@base-ui/react/menu';
import type { ComponentProps } from 'react';
import { useNavigation } from '../navigation';
import { Chip, ChipStatic } from './ui/Chip';
import { WorkflowChip } from './WorkflowChip';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from './ui/primitives/collapsible';
import { Field } from './ui/primitives/field';
import { Tooltip, TooltipTrigger, TooltipContent } from './ui/primitives/tooltip';
import { Chat } from './Chat';
import { Button } from './ui/Button';
import { useOperation } from '../useOperation';
import type { OperationAttempt } from '../operationState';
import { useResource } from '../useResource';
import type { AttachmentSubmission, BranchList, DesignBriefFolder, DesignFile, ProviderInfo, PullRequestList, Role, TaskPreset, WorkflowDefinition, WorkspaceRecord } from '../types';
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

export function TaskComposer({ workspace, stale = false, preset, onSubmitted, afterSubmit = 'navigate', submitVariant = 'primary' }: {
  workspace: WorkspaceRecord; stale?: boolean;
  /** Preselected settings, e.g. from a brief pull request; the user can still change them. */
  preset?: TaskPreset; onSubmitted?: (taskId: string) => void; afterSubmit?: 'navigate' | 'stay'; submitVariant?: ComponentProps<typeof Button>['variant'];
}) {
  const navigate = useNavigate();
  const navigation = useNavigation();
  const repoName = navigation.data?.repositories.find(item => item.repository_id === workspace.repository_id)?.name || 'Repository';
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [validation, setValidation] = useState('');
  const [failure, setFailure] = useState<{ attemptId: string; message: string; details?: unknown } | null>(null);
  const usingRef = useRef<HTMLButtonElement>(null);
  const roleRef = useRef<HTMLButtonElement>(null);
  const pathRef = useRef<HTMLInputElement>(null);
  const recipeRef = useRef<HTMLSelectElement>(null);
  const failureRef = useRef<HTMLDivElement>(null);
  const prReasonId = useId();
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
  const activeFailure = failure?.attemptId === operation.current?.id && operation.unresolved ? failure : null;
  useEffect(() => { if (activeFailure) failureRef.current?.focus(); }, [activeFailure]);
  useEffect(() => { if (operation.current?.status === 'accepted') setFailure(null); }, [operation.current?.id, operation.current?.status]);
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
  // Claude Design workflows start from a prepared brief folder; Claude Design writes the screens during the task.
  const designStage = designInput && !!selectedWorkflow?.design_stage;
  const designFiles = useResource<{ files: DesignFile[] }>(designInput && !designStage ? `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/design-files` : null, 0);
  const designBriefs = useResource<{ files: DesignBriefFolder[] }>(designStage ? `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/design-files?stage=brief` : null, 0);
  // Design folders and prepared briefs are different lists; a choice never carries across.
  useEffect(() => { setDesignChoice(''); setDesignPath(''); }, [designStage]);
  const designFile = !designInput ? '' : designChoice === OTHER_DESIGN_FILE ? designPath.trim() : designChoice;
  const designReady = !designInput || (designStage ? designFile.startsWith('/') : designChoice !== OTHER_DESIGN_FILE || designFile.startsWith('/'));
  async function send(attempt: OperationAttempt<Record<string, unknown>>) {
    try {
      const result = await post<{ task_id: string }>('/api/tasks', { ...attempt.request, idempotency_key: attempt.id });
      operation.settle(attempt, 'accepted', { task_id: result.task_id });
      if (operation.isCurrent(attempt)) setFailure(null);
      clearSubmissionIdentity(submissionKey, attempt.id);
      if (operation.isCurrent(attempt)) {
        if (preset?.draftKey) { try { sessionStorage.removeItem(draftKey); } catch { /* Nothing to clear. */ } }
        if (afterSubmit === 'navigate') navigate(`/tasks/${encodeURIComponent(result.task_id)}`);
        onSubmitted?.(result.task_id);
      }
    } catch (reason) {
      const receipt = operation.settle(attempt, 'uncertain', undefined, String(reason));
      if (receipt.status === 'accepted') return;
      if (operation.isCurrent(attempt)) setFailure({ attemptId: attempt.id, message: reason instanceof Error ? reason.message : String(reason), details: reason instanceof ApiError ? reason.details : undefined });
      throw reason;
    }
  }
  const changed = [branch !== '', continueBranch, designChoice !== '', ...(kind === 'agent' ? [model !== 'gpt-6.1-sol', effort !== 'medium', recipe !== ''] : [])].filter(Boolean).length;
  const policy = selectedWorkflow?.publication_policy;
  const prReason = policy === 'required' ? 'This workflow publishes the approved commits.' : 'PR/MR publication is disabled for this workflow';
  const checkoutLabel = existingCheckout ? `Continue on ${branch}` : isolation === 'always' ? 'New worktree' : isolation === 'never' ? 'Use main' : 'Isolate when needed';
  function selectRole(value: string) {
    const next = roles.data?.roles.find(item => item.name === value);
    if ((next?.backend || 'codex') !== providerId) { setModel(''); setEffort(''); }
    setRole(value); setRecipe('');
  }
  function validate() {
    setValidation('');
    if (kind === 'workflow' && (!selectedWorkflow || workflows.error)) { setValidation('Workflows unavailable. Retry before starting.'); usingRef.current?.focus(); return false; }
    if (!designReady) { setValidation(designStage ? 'Choose a design brief prepared for Claude Design.' : 'Enter the absolute path of a design folder, or choose None.'); setOptionsOpen(true); requestAnimationFrame(() => pathRef.current?.focus()); return false; }
    if (kind === 'agent' && role && (roles.error || !roles.data?.roles.some(item => item.name === role))) { setValidation('Roles unavailable. Retry before starting.'); roleRef.current?.focus(); return false; }
    if (kind === 'agent' && recipe && (recipes.error || !recipes.data?.skills.some(item => item.name === recipe))) { setValidation('Recipes unavailable. Retry before starting.'); setOptionsOpen(true); requestAnimationFrame(() => recipeRef.current?.focus()); return false; }
    return true;
  }
  const reconcile = <Button disabled={recovering || stale} onClick={async () => {
    if (!operation.current?.request || recovering) return;
    setRecovering(true);
    try { await send(operation.current); } catch { /* The reconciled operation owns feedback. */ } finally { setRecovering(false); }
  }}>{recovering ? 'Checking saved attempt…' : 'Check saved task attempt'}</Button>;
  const chips = <div className="composer-chips">
    {workspace.kind === 'worktree' ? <ChipStatic leading="in">{repoName} › this worktree</ChipStatic> :
      <Chip name="Checkout" leading="in" value={`${repoName} › ${checkoutLabel}`} disabled={operation.unresolved || recovering}>
        {([['auto', 'Isolate when needed'], ['always', 'New worktree'], ['never', 'Use main']] as const).map(([value, label]) => <Menu.Item key={value} className="shell-menu-item" onClick={() => { setIsolation(value); setContinueBranch(false); }}>{label}</Menu.Item>)}
      </Chip>}
    <WorkflowChip workflows={workflows.data?.workflows} loading={workflows.loading} error={workflows.error}
      onRetry={workflows.refresh} kind={kind} workflow={workflow} triggerRef={usingRef} disabled={operation.unresolved || recovering}
      onSelectWorkflow={name => { setWorkflow(name); setKind('workflow'); setValidation(''); }}
      onSelectAgent={() => { setKind('agent'); setValidation(''); }} />
    {kind === 'agent' ? <Chip name="Role" leading="role" value={roles.error ? 'Roles unavailable · Retry' : roles.loading ? 'Loading…' : role || 'Default Codex'} triggerRef={roleRef} tone={roles.error ? 'danger' : undefined} disabled={operation.unresolved || recovering}>
      {roles.error && <Menu.Item className="shell-menu-item" onClick={roles.refresh}>Retry</Menu.Item>}
      <Menu.Item className="shell-menu-item" onClick={() => selectRole('')}>Default Codex</Menu.Item>
      {roles.data?.roles.map(item => <Menu.Item key={item.name} className="shell-menu-item" onClick={() => selectRole(item.name)}>{item.name}</Menu.Item>)}
    </Chip> : policy === 'optional' ? <Chip name="Publication" value={publish ? 'PR on' : 'PR off'} disabled={operation.unresolved || recovering}>
      <Menu.Item className="shell-menu-item" onClick={() => setPublish(true)}>PR on</Menu.Item><Menu.Item className="shell-menu-item" onClick={() => setPublish(false)}>PR off</Menu.Item>
    </Chip> : <Tooltip><TooltipTrigger render={<Button variant="ghost" size="sm" className="chip" aria-disabled="true" aria-describedby={prReasonId} />}>{policy === 'required' ? 'PR on' : 'PR off'}</TooltipTrigger><TooltipContent>{prReason}</TooltipContent><span id={prReasonId} className="sr-only">{prReason}</span></Tooltip>}
  </div>;
  const notice = activeFailure ? <div ref={failureRef} tabIndex={-1}><Notice tone="danger" title="Couldn't start the task." action={reconcile}>
    {activeFailure.message}{activeFailure.details !== undefined && <pre className="code-block">{typeof activeFailure.details === 'string' ? activeFailure.details : JSON.stringify(activeFailure.details, null, 2)}</pre>}
  </Notice></div> : operation.unresolved ? <Notice tone="waiting" title="A saved request needs reconciliation before another task can start." action={reconcile}>{operation.current?.warning}</Notice> : stale ? <Notice tone="info">Workspace state is stale. Wait for fresh data before starting; your draft stays editable.</Notice> : !operation.durable ? <Notice tone="waiting">Request storage is unavailable. Recovery works only while this page stays open.</Notice> : null;
  const isMac = typeof navigator === 'undefined' || /Mac|iPhone|iPad/.test(navigator.platform);
  return <Card className="task-composer"><Collapsible open={optionsOpen} onOpenChange={setOptionsOpen}>
    <Chat error="" attachmentLocked={operation.unresolved} acceptedAttachmentDraft={operation.current?.status === 'accepted' ? operation.current.result?.attachment_draft_id : undefined}
      label="Task description" labelHidden placeholder="Describe the task" emptyError="Describe the task before starting it" submitShortcut focusAfterSubmit validate={validate}
      draftKey={draftKey} messages={[]} attachmentContext={{ workspaceId: workspace.workspace_id }} submitLabel="Start task" busyLabel="Starting…" submitVariant={submitVariant}
      disabled={workspace.status !== 'active'} submitDisabled={stale || operation.unresolved || recovering}
      submitHint={<><kbd className="kbd" aria-hidden="true">{isMac ? '⌘↵' : 'Ctrl ↵'}</kbd><span className="sr-only">{isMac ? 'Command Enter' : 'Control Enter'}</span></>}
      footerStart={<CollapsibleTrigger className="composer-options-trigger" render={<Button variant="ghost" />}>{changed ? `Options · ${changed} changed` : 'Options'}</CollapsibleTrigger>}
      afterPrompt={<>{chips}<CollapsibleContent keepMounted><fieldset disabled={operation.unresolved || recovering} className="composer-options"><div className="composer-settings">
        {kind === 'workflow' ? <>
          {designStage && <Field><label>Design brief<NativeSelect value={designChoice} onChange={event => setDesignChoice(event.target.value)}>
            <option value="">Choose a prepared brief…</option>
            {designBriefs.data?.files.map(item => <option key={item.path} value={item.path}>{`${item.name} (${item.label})${item.designed ? ' · has a design' : ''}`}</option>)}
            <option value={OTHER_DESIGN_FILE}>Other prepared folder…</option></NativeSelect></label></Field>}
          {designInput && !designStage && <Field><label>Design<NativeSelect value={designChoice} onChange={event => setDesignChoice(event.target.value)}>
            <option value="">None, UX agent designs it</option>
            {designFiles.data?.files.map(item => <option key={item.path} value={item.path} disabled={!!item.error}>{item.error ? `${item.label}: ${item.error}` : `${item.name} · ${item.screens} ${item.screens === 1 ? 'screen' : 'screens'} (${item.label})`}</option>)}
            <option value={OTHER_DESIGN_FILE}>Other design folder…</option></NativeSelect></label></Field>}
          {designInput && designChoice === OTHER_DESIGN_FILE && <Field><label>Design folder path<Input ref={pathRef} value={designPath} placeholder="/Users/you/project/design/home-dashboard" onChange={event => setDesignPath(event.target.value)} /></label></Field>}
          {designStage && <p>{designFile ? 'Claude Design designs every screen in this brief in a terminal tab, then you approve the screens before planning starts. ' : 'Prepare a brief for Claude Design first. '}<Link to={`/workspaces/${encodeURIComponent(workspace.workspace_id)}/design`}>Design brief</Link></p>}
          {designInput && !designStage && <p>{designFile ? 'The UX agent uses this design as direction and maps it to the project\'s own components.' : 'No design yet? '}{!designFile && <Link to={`/workspaces/${encodeURIComponent(workspace.workspace_id)}/design`}>Write a design brief</Link>}</p>}</> : <>
          <Field><label>Model<NativeSelect value={model} onChange={event => setModel(event.target.value)}><option value="">Role default</option>{models.map(value => <option key={value} value={value}>{value}</option>)}</NativeSelect></label></Field>
          <Field><label>Effort<NativeSelect value={effort} onChange={event => setEffort(event.target.value)}><option value="">Role default</option>{effortLevels.map(value => <option key={value}>{value}</option>)}</NativeSelect></label></Field>
          <Field><label>Recipe<NativeSelect ref={recipeRef} value={recipe} onChange={event => setRecipe(event.target.value)}><option value="">None</option>{recipes.data?.skills.filter(item => !item.roles?.length || item.roles.includes(role)).map(item => <option key={item.name}>{item.name}</option>)}</NativeSelect></label></Field>
        </>}
        {branchChoice && <Field><label>Base branch<NativeSelect value={branch} onChange={event => {
          setBranch(event.target.value);
          setContinueBranch(false);
        }}>
          <option value="">Current checkout{branches.data?.current ? ` (${branches.data.current})` : ''}</option>
          {branch && !branches.data?.branches.some(item => item.name === branch) && <option value={branch}>{branch}</option>}
          {!!pulls.data?.pull_requests.length && <optgroup label="Open pull requests">{pulls.data.pull_requests.filter(item => !item.cross_repository).map(item =>
            <option key={`pr-${item.number}`} value={item.head}>#{item.number} {item.head}</option>)}</optgroup>}
          {!!branches.data?.branches.length && <optgroup label="Branches">{branches.data.branches.filter(item => !pulls.data?.pull_requests.some(pull => pull.head === item.name)).map(item =>
            <option key={item.name} value={item.name}>{item.name}{item.name === branches.data?.default ? ' (default)' : ''}{item.local ? '' : ' (origin)'}</option>)}</optgroup>}
        </NativeSelect></label></Field>}
        {branchChoice && branch && <Field><label><Checkbox checked={continueBranch} onCheckedChange={setContinueBranch} />
          {branchPull ? `Continue on this branch (push to PR #${branchPull.number})` : 'Continue on this branch instead of a new one'}</label></Field>}
        {branchChoice && branchPull && <p className="composer-pull"><PullRequestIcon pull={branchPull} /><a href={branchPull.url} target="_blank" rel="noreferrer">#{branchPull.number} {branchPull.title}</a><PullRequestBadges pull={branchPull} counts={false} /></p>}
        {branchChoice && branches.error && <Notice tone="danger" title="Couldn't load branches.">{branches.error}</Notice>}

        {designInput && designFiles.error && <p className="error">Designs: {designFiles.error} <Button onClick={designFiles.refresh}>Retry designs</Button></p>}
        {designStage && designBriefs.error && <p className="error">Design briefs: {designBriefs.error} <Button onClick={designBriefs.refresh}>Retry briefs</Button></p>}
        {kind === 'agent' && recipes.error && <p className="error">Recipes: {recipes.error} <Button onClick={recipes.refresh}>Retry recipes</Button></p>}
      </div></fieldset></CollapsibleContent>{validation && <p role="alert" className="error">{validation}</p>}{notice}</>}
      onSubmit={async (prompt, attachments) => {
        setFailure(null);
        const payload = buildTaskPayload({ workspace, prompt, attachments, kind, workflow, publicationPolicy: policy, publish, designFile, role, model, effort, recipe, isolation, branchChoice, branch, existingCheckout, branchIsRemote: !!branchInfo && !branchInfo.local, preset });
        const key = submissionIdentity(submissionKey, payload);
        await send(operation.prepare(payload, 0, key));
      }} />
    {operation.current?.status === 'accepted' && operation.current.result?.task_id && <p role="status">Task started · <Link to={`/tasks/${encodeURIComponent(operation.current.result.task_id)}`}>Open task</Link></p>}
  </Collapsible></Card>;
}

export function buildTaskPayload({ workspace, prompt, attachments, kind, workflow, publicationPolicy, publish, designFile, role, model, effort, recipe, isolation, branchChoice, branch, existingCheckout, branchIsRemote, preset }: {
  workspace: WorkspaceRecord; prompt: string; attachments: AttachmentSubmission; kind: string; workflow: string;
  publicationPolicy?: WorkflowDefinition['publication_policy']; publish: boolean; designFile: string; role: string; model: string; effort: string; recipe: string;
  isolation: string; branchChoice: boolean; branch: string; existingCheckout: boolean; branchIsRemote: boolean; preset?: TaskPreset;
}) {
  const settings = kind === 'workflow' ? { workflow, variables: { create_mr: publicationPolicy === 'required' || publicationPolicy === 'optional' && publish, ...(designFile ? { design_file: designFile } : {}) } }
    : { role: role || undefined, model: model || undefined, effort: effort || undefined, recipe: recipe || undefined };
  const branchSettings = !branchChoice || !branch ? {} : existingCheckout ? { base_branch: branch, checkout: 'existing' } : { base_branch: branchIsRemote ? `origin/${branch}` : branch, checkout: 'new' };
  const sourcePr = preset?.githubPr && existingCheckout && branch === preset.branch ? { github_pr: preset.githubPr } : {};
  return { workspace_id: workspace.workspace_id, prompt, kind, isolation: branchSettings.base_branch && isolation !== 'never' ? 'always' : isolation,
    settings: { ...settings, ...branchSettings, ...sourcePr }, ...attachments };
}
