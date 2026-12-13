import { useState } from 'react';
import { ExternalLink } from 'lucide-react';
import type { FormEvent, ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { useAppearance } from '../appearance';
import { designSystemApi, designSystemFileUrl, designSystemPath, isColor, plannedComponentsRequest, startDesignSystemTask, tokenValue } from '../designSystem';
import type { DesignSystemMode } from '../designSystem';
import { useNavigation } from '../navigation';
import { useResource } from '../useResource';
import { formatChange } from '../components/DesignSystemCard';
import { MessageContent } from '../components/MessageContent';
import { Badge, statusVariant } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { Notice } from '../components/ui/Notice';
import { PageHeader } from '../components/ui/PageHeader';
import { ResourceState } from '../components/ui/ResourceState';
import { buttonVariants } from '../components/ui/primitives/button';
import { Checkbox } from '../components/ui/primitives/checkbox';
import { RadioGroup, RadioGroupItem } from '../components/ui/primitives/radio-group';
import { Textarea } from '../components/ui/primitives/textarea';
import type { DesignSystem, DesignSystemComponent, DesignToken, DesignSystemResponse } from '../types';

const TOKEN_GROUPS = [['spacing', 'Spacing'], ['radius', 'Radius'], ['shadow', 'Shadow'], ['size', 'Size']] as const;

/** Repository design system rules, tokens and components, plus creating and changing it through tasks. */
export function DesignSystemPage() {
  const { repositoryId = '' } = useParams();
  const [params] = useSearchParams();
  const previewId = params.get('workspace');
  const navigation = useNavigation();
  const repository = navigation.data?.repositories.find(item => item.repository_id === repositoryId);
  const main = navigation.data?.workspaces.find(item => item.repository_id === repositoryId && item.kind === 'main');
  const { data, error } = useResource<DesignSystemResponse>(designSystemApi(repositoryId, previewId), 15000);
  if (!repository || !data) {
    const failure = navigation.error || error;
    return <ResourceState error={!!failure}>{failure || (navigation.data && !repository ? 'Repository not found' : 'Loading design system…')}</ResourceState>;
  }
  const system = data.design_system;
  const frameWorkspace = previewId || main?.workspace_id;
  const previewTask = previewId ? data.tasks.find(task => task.workspace_id === previewId) : undefined;
  return <>
    <PageHeader eyebrow={<Link to={`/repositories/${encodeURIComponent(repositoryId)}`}>{repository.name}</Link>}
      title={system?.title || 'Design system'}
      description={system ? <>Rules, tokens and components from <code>{system.path}/</code>. Edit them through a change request so every change is reviewed.</>
        : 'Create a design system so designs, briefs and agents follow the same rules.'} />
    {error && <ResourceState error>{error} · The design system may be stale.</ResourceState>}
    {data.preview && <Notice tone="info" title="Preview, not merged."
      action={<Link to={designSystemPath(repositoryId)}>Show merged version</Link>}>
      This is the version in {previewTask ? <>the worktree of <Link to={`/tasks/${encodeURIComponent(previewTask.task_id)}`}>{previewTask.title}</Link></> : <code>{data.preview.path}</code>}.
    </Notice>}
    {data.tasks.length > 0 && <Card className="design-system-tasks"><h2>In progress</h2><ul className="resource-list">
      {data.tasks.map(task => <li key={task.task_id}>
        <Link to={`/tasks/${encodeURIComponent(task.task_id)}`}>{task.title}</Link>
        <Badge variant={statusVariant(task.status)}>{task.phase || task.status}</Badge>
        {task.workspace_id !== main?.workspace_id && task.workspace_id !== previewId && <Link to={designSystemPath(repositoryId, task.workspace_id)}>Preview</Link>}
      </li>)}
    </ul></Card>}
    <div className="task-layout"><div className="task-main">
      {system ? <DesignSystemContent repositoryId={repositoryId} frameWorkspace={frameWorkspace} system={system} planned={<PlannedComponents workspaceId={data.preview ? undefined : main?.workspace_id} planned={system.planned || []} />} /> : !data.preview && main && <CreateDesignSystem workspaceId={main.workspace_id} />}
      {!system && data.preview && <ResourceState>This worktree has no design system yet.</ResourceState>}
      {!main && !system && <ResourceState>The repository's main checkout isn't registered, so a design system can't be created here.</ResourceState>}
    </div><aside className="task-side">
      {system && <Card>
        <h2>Source</h2>
        <p className="resource-path"><code>{system.path}/</code></p>
        {system.last_change && <p className="muted">
          {system.last_change.at && <>Updated {formatChange(system.last_change.at)}{system.last_change.by ? ` by ${system.last_change.by}` : ''}. </>}
          {system.last_change.note}
        </p>}
        {system.error && <p role="alert" className="error">{system.error}</p>}
      </Card>}
      {system && <Card>
        <h2>On this page</h2>
        <ul className="design-system-toc">
          {system.docs.map(doc => <li key={doc.id}><a href={`#doc-${doc.id}`}>{doc.title}</a></li>)}
          {system.components.length > 0 && <li><a href="#components">Components</a></li>}
          {!!system.planned?.length && <li><a href="#planned">Planned components</a></li>}
          {(system.tokens.color?.length || system.tokens.type?.length) ? <li><a href="#tokens">Tokens</a></li> : null}
        </ul>
      </Card>}
      {system && main && !data.preview && <ChangeRequest workspaceId={main.workspace_id} />}
      {main && <Card>
        <h2>Design a feature</h2>
        <p className="muted">{system ? 'The design interviewer reads this design system before it asks anything.' : 'Without a design system, the design interviewer uses the code and general design practice.'}</p>
        <Link className={buttonVariants()} to={`/workspaces/${encodeURIComponent(main.workspace_id)}/design`}>Write a design brief</Link>
      </Card>}
    </aside></div>
  </>;
}

function useStart(workspaceId: string) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  async function start(mode: DesignSystemMode, text: string) {
    setBusy(true); setFailure('');
    try {
      const { task_id } = await startDesignSystemTask(workspaceId, mode, text);
      navigate(`/tasks/${encodeURIComponent(task_id)}`);
    } catch (reason) {
      setFailure(reason instanceof Error ? reason.message : String(reason));
      setBusy(false);
    }
  }
  return { busy, failure, start };
}

function CreateDesignSystem({ workspaceId }: { workspaceId: string }) {
  const [mode, setMode] = useState<DesignSystemMode>('extract');
  const [text, setText] = useState('');
  const { busy, failure, start } = useStart(workspaceId);
  const needsText = mode === 'scratch' && !text.trim();
  function submit(event: FormEvent) { event.preventDefault(); if (!needsText) void start(mode, text); }
  return <Card>
    <h2>Create design system</h2>
    <p className="muted">An agent proposes a direction and asks you a few questions. Nothing is written until you approve it, and the result arrives as a reviewable change in a new worktree.</p>
    <form className="design-system-form" onSubmit={submit}>
      <RadioGroup aria-label="Starting point" value={mode} onValueChange={value => setMode(value as DesignSystemMode)}>
        <label className="input-option"><RadioGroupItem value="extract" /><span>From the code<small>Document the colors, type, spacing and components the app already uses, and point out inconsistencies.</small></span></label>
        <label className="input-option"><RadioGroupItem value="scratch" /><span>From scratch<small>Define a new visual language. Works for new products and repositories without a UI yet.</small></span></label>
      </RadioGroup>
      <label>{mode === 'scratch' ? 'What should it feel like?' : 'Anything to focus on (optional)'}
        <Textarea rows={4} value={text} onChange={event => setText(event.target.value)}
          placeholder={mode === 'scratch' ? 'Who uses the product, the feel you want, products you admire, the look to avoid' : 'For example: the dashboard and forms matter most; we are moving to a light theme'} />
      </label>
      {failure && <p role="alert" className="error">{failure}</p>}
      <div className="proposal-actions"><Button type="submit" variant="primary" disabled={busy || needsText}>{busy ? 'Starting…' : 'Start'}</Button></div>
    </form>
  </Card>;
}

function ChangeRequest({ workspaceId }: { workspaceId: string }) {
  const [text, setText] = useState('');
  const { busy, failure, start } = useStart(workspaceId);
  return <Card>
    <h2>Request a change</h2>
    <form className="design-system-form" onSubmit={event => { event.preventDefault(); if (text.trim()) void start('update', text); }}>
      <label>What should change?
        <Textarea rows={3} value={text} onChange={event => setText(event.target.value)} placeholder="Add a warning color for notices that need no action" />
      </label>
      {failure && <p role="alert" className="error">{failure}</p>}
      <Button type="submit" disabled={busy || !text.trim()}>{busy ? 'Starting…' : 'Start change'}</Button>
    </form>
  </Card>;
}

/** Inventory components without a guideline; selecting some starts an update task that writes them. */
function PlannedComponents({ workspaceId, planned }: { workspaceId?: string; planned: { name: string; summary: string }[] }) {
  const [selected, setSelected] = useState<string[]>([]);
  const { busy, failure, start } = useStart(workspaceId || '');
  if (!planned.length) return null;
  const names = planned.map(item => item.name).filter(name => selected.includes(name));
  return <Card id="planned">
    <h2>Planned components</h2>
    <p className="muted">These have a one-line plan in <code>project/inventory.md</code> but no guideline yet. Write them when a feature needs them; feature briefs name the ones they use.</p>
    <form className="design-system-form" onSubmit={event => { event.preventDefault(); if (workspaceId && names.length) void start('update', plannedComponentsRequest(names)); }}>
      <ul className="design-system-planned">
        {planned.map(item => <li key={item.name}><label>
          {workspaceId && <Checkbox checked={selected.includes(item.name)} disabled={busy}
            onCheckedChange={checked => setSelected(previous => checked ? [...previous, item.name] : previous.filter(name => name !== item.name))} />}
          <span><strong>{item.name}</strong><small>{item.summary}</small></span>
        </label></li>)}
      </ul>
      {failure && <p role="alert" className="error">{failure}</p>}
      {workspaceId && <Button type="submit" disabled={busy || !names.length}>{busy ? 'Starting…' : names.length ? `Write ${names.length} guideline${names.length === 1 ? '' : 's'}` : 'Select components to write'}</Button>}
    </form>
  </Card>;
}

function DesignSystemContent({ system, planned, repositoryId, frameWorkspace }: { system: DesignSystem; planned?: ReactNode; repositoryId: string; frameWorkspace?: string }) {
  const { tokens } = system;
  const themes = tokens.themes?.length ? tokens.themes : [{ id: 'default', name: 'Value' }];
  return <>
    {system.docs.map(doc => <Card key={doc.id} id={`doc-${doc.id}`} className="design-system-doc">
      <p className="resource-path"><code>{doc.path}</code></p>
      <MessageContent text={doc.markdown} />
    </Card>)}
    {system.components.length > 0 && <Card id="components">
      <h2>Components</h2>
      {system.components.map(component => <ComponentDetails key={`${frameWorkspace}:${component.name}`} component={component} repositoryId={repositoryId} frameWorkspace={frameWorkspace} />)}
    </Card>}
    {planned}
    {(tokens.color?.length || tokens.type?.length) ? <Card id="tokens">
      <h2>Tokens</h2>
      {!!tokens.color?.length && <section aria-labelledby="tokens-color"><h3 id="tokens-color">Color</h3>
        <div className="design-system-table"><table>
          <thead><tr><th scope="col">Token</th>{themes.map(theme => <th scope="col" key={theme.id}>{theme.name || theme.id}</th>)}<th scope="col">Use</th></tr></thead>
          <tbody>{tokens.color.map(token => <tr key={token.name}>
            <th scope="row"><code>{token.name}</code></th>
            {themes.map(theme => <td key={theme.id}><TokenValue token={token} theme={theme.id} /></td>)}
            <td>{token.usage}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
      {!!tokens.type?.length && <section aria-labelledby="tokens-type"><h3 id="tokens-type">Type</h3>
        {tokens.families && <p className="muted">{Object.entries(tokens.families).map(([name, value]) => <span key={name}><code>{name}</code>: {value}. </span>)}</p>}
        <div className="design-system-table"><table>
          <thead><tr><th scope="col">Style</th><th scope="col">Size / line</th><th scope="col">Weight</th><th scope="col">Use</th></tr></thead>
          <tbody>{tokens.type.map(style => <tr key={`${style.group}-${style.name}`}>
            <th scope="row"><code>{style.name}</code></th><td>{style.fontSize}{style.lineHeight ? ` / ${style.lineHeight}` : ''}</td>
            <td>{style.fontWeight}</td><td>{style.usage}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
      {TOKEN_GROUPS.map(([key, label]) => !!tokens[key]?.length && <section key={key} aria-labelledby={`tokens-${key}`}><h3 id={`tokens-${key}`}>{label}</h3>
        <div className="design-system-table"><table>
          <thead><tr><th scope="col">Token</th><th scope="col">Value</th><th scope="col">Use</th></tr></thead>
          <tbody>{tokens[key]!.map(token => <tr key={token.name}>
            <th scope="row"><code>{token.name}</code></th><td><TokenValue token={token} theme={themes[0].id} all /></td><td>{token.usage}</td>
          </tr>)}</tbody>
        </table></div>
      </section>)}
    </Card> : null}
  </>;
}

function ComponentDetails({ component, repositoryId, frameWorkspace }: {
  component: DesignSystemComponent; repositoryId: string; frameWorkspace?: string;
}) {
  const [open, setOpen] = useState(false);
  const src = component.preview && component.preview_path && frameWorkspace
    ? designSystemFileUrl(repositoryId, frameWorkspace, component.preview_path) : undefined;
  return <details className="design-system-component" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{component.name}</summary>
    <div className="design-system-component-head">
      <p className="resource-path"><code>{component.path}</code></p>
      {src && <a className="pull-request-link" href={src} target="_blank" rel="noopener noreferrer">
        <ExternalLink aria-hidden="true" />Open preview<span className="visually-hidden"> for {component.name}, opens in a new tab</span>
      </a>}
    </div>
    {open && src && <iframe className="design-system-preview" src={src} sandbox="allow-scripts" loading="lazy" title={`${component.name} preview`} />}
    <MessageContent text={component.markdown} />
  </details>;
}

function TokenValue({ token, theme, all }: { token: DesignToken; theme: string; all?: boolean }) {
  const { theme: current } = useAppearance();
  if (all && token.value && typeof token.value === 'object') {
    return <>{Object.entries(token.value).map(([name, value]) => <span key={name} className={`design-system-value${name === current ? ' is-current' : ''}`}><code>{value}</code> <small>{name}</small></span>)}</>;
  }
  const value = tokenValue(token, theme);
  return <span className="design-system-value">{isColor(value) && <span className="design-system-swatch" aria-hidden style={{ background: value }} />}<code>{value}</code></span>;
}
