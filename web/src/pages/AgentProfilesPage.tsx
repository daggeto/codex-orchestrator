import { useEffect, useState, type ReactNode } from 'react';
import { Bot, Eye, Pencil, Shield, ShieldAlert } from 'lucide-react';
import { useBuilderMode } from '../assistant/useBuilderMode';
import { useAssistant } from '../assistant/AssistantProvider';
import { FallbackFields, describeFallback, initialFallback, profileFallback } from '../components/FallbackFields';
import { Link, useNavigate, useParams } from 'react-router';
import { ApiError, get, post, send } from '../api';
import { useResource } from '../useResource';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Disclosure } from '../components/ui/Disclosure';
import { PageHeader } from '../components/ui/PageHeader';
import { NativeSelect } from '../components/ui/primitives/native-select';
import type { AgentProfile, BuilderProposal, FallbackConfig, JsonSchema, ProfileConfig, ProfileRevision, ProviderInfo } from '../types';

const blank = (provider: string): ProfileConfig => ({
  name: '', backend: provider, description: '', system_prompt: '', model: null, effort: null,
  sandbox: 'workspace-write', approval_policy: 'on-failure', max_threads: 5, max_turn_seconds: 0,
  max_tokens_per_turn: null, features: {}, config_overrides: {}, tags: [], provider_options: {},
  claude_flags: [], mcp_config: null, fallback: null,
});

export function AgentProfilesPage() {
  const { name } = useParams();
  const profiles = useResource<{ profiles: AgentProfile[] }>('/api/profiles', 0);
  const providers = useResource<{ providers: ProviderInfo[] }>('/api/providers', 0);
  const selected = profiles.data?.profiles.find(item => item.name === name);
  return <section>
    <PageHeader title="Agents" description="Each agent has a brain, permissions and instructions. Running tasks keep the settings they started with."
      actions={<Link className="button primary" to="/profiles/new">New agent</Link>} />
    {(profiles.error || providers.error) && <p role="alert">{profiles.error || providers.error}</p>}
    <div className="profiles-layout">
      <nav aria-label="Agent profiles" className="profile-list">
        {profiles.loading && <p role="status">Loading profiles…</p>}
        <ul>{profiles.data?.profiles.map(item => <li key={item.name}>
          <Link to={`/profiles/${item.name}`} aria-current={item.name === name ? 'page' : undefined}>
            <span>{item.name}</span>
            <small>{providers.data?.providers.find(p => p.id === item.provider)?.display_name || item.provider} · {item.config.model || 'default model'}</small>
          </Link>
        </li>)}</ul>
        <ImportProfile onImported={() => profiles.refresh()} />
      </nav>
      <div className="profile-detail">
        {providers.data && (name === 'new'
          ? <ProfileEditor key="new" providers={providers.data.providers} onSaved={profiles.refresh} />
          : selected
            ? <ProfileEditor key={`${selected.name}:${selected.version}`} profile={selected} providers={providers.data.providers} onSaved={profiles.refresh} />
            : name && profiles.data ? <p>Profile not found. <Link to="/profiles">Back to profiles</Link></p>
              : <div className="builder-empty"><Bot size={28} aria-hidden /><p>Pick an agent on the left, or <Link to="/profiles/new">create one with the assistant</Link>.</p></div>)}
      </div>
    </div>
  </section>;
}

function ProfileEditor({ profile, providers, onSaved }: { profile?: AgentProfile; providers: ProviderInfo[]; onSaved: () => void }) {
  const navigate = useNavigate();
  const [draft, setDraft] = useState<ProfileConfig>(() => profile ? { ...profile.config } : blank(providers.find(p => p.available)?.id || providers[0]?.id || 'codex'));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState(false);
  const provider = providers.find(p => p.id === draft.backend);
  const update = (patch: Partial<ProfileConfig>) => setDraft(current => ({ ...current, ...patch }));

  function changeProvider(id: string) {
    const next = providers.find(p => p.id === id);
    update({
      backend: id, model: null, provider_options: {},
      effort: draft.effort && next?.capabilities.reasoning_effort_levels.includes(draft.effort) ? draft.effort : null,
      sandbox: next?.capabilities.sandbox_modes.includes(draft.sandbox) ? draft.sandbox : next?.capabilities.sandbox_modes[0] || draft.sandbox,
    });
  }

  async function act(action: () => Promise<unknown>) {
    setBusy(true); setError(''); setConflict(false);
    try { await action(); }
    catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setConflict(reason instanceof ApiError && reason.status === 409 && !!profile);
    } finally { setBusy(false); }
  }

  const { renameSession, removeSession } = useAssistant();
  const save = () => act(async () => {
    if (profile) await send('PUT', `/api/profiles/${profile.name}`, { config: draft, version: profile.version });
    else await post('/api/profiles', { config: draft });
    if (!profile) renameSession('profile:new', `profile:${draft.name}`);
    onSaved();
    if (!profile) navigate(`/profiles/${draft.name}`);
  });
  const remove = () => act(async () => {
    if (!profile || !window.confirm(`Delete profile ${profile.name}? Workflows that use it stop offering it.`)) return;
    await send('DELETE', `/api/profiles/${profile.name}`);
    removeSession(`profile:${profile.name}`);
    onSaved(); navigate('/profiles');
  });
  const reset = () => act(async () => {
    if (!profile) return;
    await post(`/api/profiles/${profile.name}/reset`, {});
    onSaved();
  });

  async function applyProposal(proposal: BuilderProposal) {
    if (!proposal.profile) throw new Error('This proposal has no agent profile');
    const next = providers.find(p => p.id === proposal.profile!.backend);
    setDraft(current => ({ ...current, ...proposal.profile!, name: profile ? profile.name : proposal.profile!.name || current.name,
      sandbox: next?.capabilities.sandbox_modes.includes(proposal.profile!.sandbox) ? proposal.profile!.sandbox : current.sandbox }));
  }

  const assistant = useBuilderMode({ kind: 'profile', name: profile?.name, draft, onApply: applyProposal, renderPreview: proposal => proposal.profile && <ProfileSummary config={proposal.profile} />, suggestions: ['A careful code reviewer that never edits files', 'A fast implementer for small, well-scoped fixes', 'A planner that breaks a task into steps and risks'] });
  return <div className="profile-workspace">
  <form className="profile-editor" onSubmit={event => { event.preventDefault(); void save(); }}>
    <header className="profile-identity">
      <div className="profile-avatar" aria-hidden><Bot size={22} /></div>
      <div className="profile-identity-fields">
        {profile ? <h2>{profile.name}</h2>
          : <input className="ghost-input title" required aria-label="Name" pattern="[a-z0-9][a-z0-9-]{0,63}" value={draft.name} onChange={event => update({ name: event.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-') })} placeholder="agent-name" />}
        <input className="ghost-input" aria-label="Description" value={draft.description} onChange={event => update({ description: event.target.value })} placeholder="One line about what this agent is for" />
      </div>
      <div className="profile-identity-meta">
        {profile && <Badge>{profile.source === 'seed' ? 'From roles file' : 'Edited'}</Badge>}
        {profile && <small>v{profile.version}</small>}
      </div>
    </header>
    {profile?.diverged && <p role="status" className="profile-notice">The roles file for this profile has changed since you edited it. Your edits are kept. <Button disabled={busy} onClick={() => void reset()}>Reset to file</Button></p>}
    {error && <p role="alert">{error} {conflict && <Button onClick={onSaved}>Reload</Button>}</p>}

    <fieldset className="builder-section">
      <legend>Brain</legend>
      <div className="choice-grid" role="radiogroup" aria-label="Provider">
        {providers.map(item => <button type="button" role="radio" aria-checked={draft.backend === item.id} key={item.id}
          className="choice-card" disabled={!item.available && draft.backend !== item.id} onClick={() => changeProvider(item.id)}>
          <strong>{item.display_name}</strong><small>{item.available ? `${item.models.length} suggested models` : 'CLI not found'}</small>
        </button>)}
      </div>
      <div className="chip-row" role="radiogroup" aria-label="Model">
        <button type="button" role="radio" aria-checked={!draft.model} className="chip" onClick={() => update({ model: null })}>Default</button>
        {provider?.models.map(item => <button type="button" role="radio" aria-checked={draft.model === item.id} key={item.id} className="chip" onClick={() => update({ model: item.id })}>{item.label}</button>)}
        <input className="chip-input" aria-label="Custom model id" list={`models-${draft.backend}`} value={provider?.models.some(m => m.id === draft.model) ? '' : draft.model || ''} placeholder="Other model id" onChange={event => update({ model: event.target.value || null })} />
      </div>
      <div className="segmented" role="radiogroup" aria-label="Effort">
        <span className="segmented-label">Effort</span>
        <button type="button" role="radio" aria-checked={!draft.effort} onClick={() => update({ effort: null })}>auto</button>
        {provider?.capabilities.reasoning_effort_levels.map(level => <button type="button" role="radio" aria-checked={draft.effort === level} key={level} onClick={() => update({ effort: level })}>{level}</button>)}
      </div>
    </fieldset>

    <FallbackSection draft={draft} providers={providers} onChange={fallback => update({ fallback })} />

    <fieldset className="builder-section">
      <legend>What it may do</legend>
      <div className="choice-grid" role="radiogroup" aria-label="Permissions">
        {provider?.capabilities.sandbox_modes.map(mode => {
          const info = sandboxInfo[mode] || { label: mode, hint: '', Icon: Shield };
          return <button type="button" role="radio" aria-checked={draft.sandbox === mode} key={mode} className={`choice-card${mode === 'danger-full-access' ? ' is-risky' : ''}`} onClick={() => update({ sandbox: mode })}>
            <info.Icon size={16} aria-hidden /><strong>{info.label}</strong><small>{info.hint}</small>
          </button>;
        })}
      </div>
    </fieldset>

    <fieldset className="builder-section">
      <legend>Instructions</legend>
      <textarea className="profile-prompt" aria-label="Instructions" value={draft.system_prompt} onChange={event => update({ system_prompt: event.target.value })} placeholder="What this agent is responsible for, how it should work, and what done means." />
      <TagInput value={draft.tags} onChange={tags => update({ tags })} />
    </fieldset>

    <Disclosure title="Advanced settings">
      <div className="profile-row">
        <label>Approvals<NativeSelect value={draft.approval_policy} onChange={event => update({ approval_policy: event.target.value })}>
          {provider?.capabilities.approval_modes.map(mode => <option key={mode}>{mode}</option>)}
        </NativeSelect></label>
        <label>Turn time limit (seconds, 0 = none)<input type="number" min={0} value={draft.max_turn_seconds} onChange={event => update({ max_turn_seconds: Math.max(0, Number(event.target.value) || 0) })} /></label>
      </div>
      {provider && Object.keys(provider.settings_schema.properties || {}).length > 0 &&
        <SchemaFields schema={provider.settings_schema} value={draft.provider_options} onChange={provider_options => update({ provider_options })} />}
      {(Object.keys(draft.config_overrides).length > 0 || Object.keys(draft.features).length > 0 || draft.claude_flags.length > 0) && <>
        <JsonField label="Config overrides" value={draft.config_overrides} onChange={config_overrides => update({ config_overrides })} />
        <JsonField label="Feature flags" value={draft.features} onChange={features => update({ features: features as Record<string, boolean> })} />
        <LinesField label="Claude flags" value={draft.claude_flags} onChange={claude_flags => update({ claude_flags })} />
      </>}
    </Disclosure>
    <datalist id={`models-${draft.backend}`}>{provider?.models.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</datalist>

    <div className="profile-actions sticky-actions">
      <Button type="submit" variant="primary" disabled={busy}>{profile ? 'Save changes' : 'Create agent'}</Button>
      {profile && <a className="button secondary" href={`/api/profiles/${profile.name}/export`} download>Export TOML</a>}
      {profile && <Button variant="danger" disabled={busy} onClick={() => void remove()}>Delete</Button>}
    </div>
    {profile && <Revisions name={profile.name} version={profile.version} />}
  </form>
  <Button onClick={assistant.open}>Plan with assistant</Button>
  </div>;
}

function FallbackSection({ draft, providers, onChange }: { draft: ProfileConfig; providers: ProviderInfo[]; onChange: (fallback: FallbackConfig | null) => void }) {
  const mode = draft.fallback?.enabled === false ? 'off' : draft.fallback?.provider ? 'custom' : 'auto';
  const builtIn = providers.find(item => item.id === draft.backend)?.default_fallback || null;
  return <fieldset className="builder-section">
    <legend>Fallback</legend>
    <p className="section-hint">If this agent hits a usage or rate limit in a workflow builder workflow, the step runs again once on this model. Nodes can override it.</p>
    <div className="segmented" role="radiogroup" aria-label="Fallback">
      <button type="button" role="radio" aria-checked={mode === 'auto'} onClick={() => onChange(null)}>Automatic</button>
      <button type="button" role="radio" aria-checked={mode === 'custom'} onClick={() => mode !== 'custom' && onChange(initialFallback(draft.backend, providers))}>Custom</button>
      <button type="button" role="radio" aria-checked={mode === 'off'} onClick={() => onChange({ enabled: false })}>Off</button>
    </div>
    {mode === 'auto' && <small>{builtIn ? `Switches to ${describeFallback(profileFallback(draft, providers), providers)}.` : 'This provider has no built-in fallback, so limits stop the step.'}</small>}
    {mode === 'off' && <small>Limits stop the step. Workflow nodes can still set their own fallback.</small>}
    {mode === 'custom' && draft.fallback && <FallbackFields idPrefix="profile" value={draft.fallback} providers={providers} onChange={onChange} />}
  </fieldset>;
}

function ProfileSummary({ config }: { config: ProfileConfig }) {
  return <div className="proposal-body">
    <p><strong>{config.name}</strong>{config.description && <> · {config.description}</>}</p>
    <div className="chip-row static">
      <span className="chip">{config.backend}</span><span className="chip">{config.model || 'default model'}</span>
      <span className="chip">{config.effort || 'auto effort'}</span>{config.fallback?.provider && <span className="chip">fallback {config.fallback.provider} · {config.fallback.model}</span>}<span className="chip">{sandboxInfo[config.sandbox]?.label || config.sandbox}</span>
      {config.tags?.map(tag => <span className="chip" key={tag}>#{tag}</span>)}
    </div>
    {config.system_prompt && <details><summary>Instructions</summary><pre className="workflow-preview">{config.system_prompt}</pre></details>}
  </div>;
}

function TagInput({ value, onChange }: { value: string[]; onChange: (value: string[]) => void }) {
  const [text, setText] = useState('');
  const add = () => { const tag = text.trim().replace(/,$/, ''); if (tag && !value.includes(tag)) onChange([...value, tag]); setText(''); };
  return <div className="chip-row" aria-label="Tags">
    {value.map(tag => <span className="chip" key={tag}>#{tag}<button type="button" aria-label={`Remove tag ${tag}`} onClick={() => onChange(value.filter(item => item !== tag))}>×</button></span>)}
    <input className="chip-input" aria-label="Add tag" value={text} placeholder="Add tag" onChange={event => setText(event.target.value)}
      onKeyDown={event => { if (event.key === 'Enter' || event.key === ',') { event.preventDefault(); add(); } }} onBlur={add} />
  </div>;
}

const sandboxInfo: Record<string, { label: string; hint: string; Icon: typeof Shield }> = {
  'read-only': { label: 'Read only', hint: 'Looks and advises. Never edits files.', Icon: Eye },
  'workspace-write': { label: 'Edit workspace', hint: 'Edits files inside the task checkout.', Icon: Pencil },
  'danger-full-access': { label: 'Full access', hint: 'No sandbox. Use only when you trust the task.', Icon: ShieldAlert },
};

function SchemaFields({ schema, value, onChange }: { schema: JsonSchema; value: Record<string, unknown>; onChange: (value: Record<string, unknown>) => void }) {
  return <>{Object.entries(schema.properties || {}).map(([key, field]) => {
    const set = (next: unknown) => {
      const copy = { ...value };
      if (next === undefined || next === '' || (Array.isArray(next) && !next.length)) delete copy[key]; else copy[key] = next;
      onChange(copy);
    };
    const label = field.title || key;
    const help = field.description && <small>{field.description}</small>;
    if (field.type === 'string') return <label key={key}>{label}<input value={typeof value[key] === 'string' ? value[key] as string : ''} onChange={event => set(event.target.value)} />{help}</label>;
    if (field.type === 'array') return <LinesField key={key} label={label} help={help} value={Array.isArray(value[key]) ? value[key] as string[] : []} onChange={set} />;
    return <JsonField key={key} label={label} help={help} value={(value[key] as Record<string, unknown>) || {}} onChange={set} />;
  })}</>;
}

function LinesField({ label, help, value, onChange }: { label: string; help?: ReactNode; value: string[]; onChange: (value: string[]) => void }) {
  return <label>{label} (one per line)<textarea className="profile-small-text" value={value.join('\n')} onChange={event => onChange(event.target.value.split('\n').map(line => line.trim()).filter(Boolean))} />{help}</label>;
}

function JsonField({ label, help, value, onChange }: { label: string; help?: ReactNode; value: Record<string, unknown>; onChange: (value: Record<string, unknown>) => void }) {
  const [text, setText] = useState(() => JSON.stringify(value, null, 2));
  const [invalid, setInvalid] = useState(false);
  return <label>{label} (JSON)<textarea className="profile-small-text" aria-invalid={invalid} value={text} onChange={event => {
    setText(event.target.value);
    try {
      const parsed: unknown = JSON.parse(event.target.value || '{}');
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) throw new Error('object expected');
      setInvalid(false); onChange(parsed as Record<string, unknown>);
    } catch { setInvalid(true); }
  }} />{invalid ? <small role="alert">Enter a JSON object. The last valid value is kept.</small> : help}</label>;
}

function Revisions({ name, version }: { name: string; version: number }) {
  const [revisions, setRevisions] = useState<ProfileRevision[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { setRevisions(null); }, [name, version]);
  return <Disclosure title="History">
    {revisions === null ? <Button onClick={() => get<{ revisions: ProfileRevision[] }>(`/api/profiles/${name}/revisions`).then(result => setRevisions(result.revisions), reason => setError(String(reason)))}>Load history</Button>
      : <ol className="profile-revisions">{revisions.map(item => <li key={item.version}>Version {item.version} · {item.source === 'seed' ? 'roles file' : 'edited'} · {new Date(item.created_at).toLocaleString()} · {item.config.backend} {item.config.model || 'default model'}{item.config.effort ? ` · ${item.config.effort}` : ''}</li>)}</ol>}
    {error && <p role="alert">{error}</p>}
  </Disclosure>;
}

function ImportProfile({ onImported }: { onImported: (name: string) => void }) {
  const navigate = useNavigate();
  const [text, setText] = useState('');
  const [replace, setReplace] = useState(false);
  const [error, setError] = useState('');
  async function submit() {
    setError('');
    try {
      const result = await post<{ profile: AgentProfile }>('/api/profiles/import', { toml: text, replace });
      setText(''); onImported(result.profile.name); navigate(`/profiles/${result.profile.name}`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  return <Disclosure title="Import from TOML">
    <label>Role TOML<textarea className="profile-small-text" value={text} onChange={event => setText(event.target.value)} placeholder={'[role]\nname = "my-agent"\nprovider = "claude"'} /></label>
    <label className="inline-check"><input type="checkbox" checked={replace} onChange={event => setReplace(event.target.checked)} />Replace a profile with the same name</label>
    <Button disabled={!text.trim()} onClick={() => void submit()}>Import</Button>
    {error && <p role="alert">{error}</p>}
  </Disclosure>;
}
