import { NativeSelect } from './ui/primitives/native-select';
import type { FallbackConfig, ProfileConfig, ProviderInfo } from '../types';

/** Explains, in one phrase, which model a fallback switches to. */
export function describeFallback(fb: FallbackConfig | null, providers: ProviderInfo[]): string {
  if (!fb || fb.enabled === false || !fb.provider) return 'no fallback';
  const name = providers.find(item => item.id === fb.provider)?.display_name || fb.provider;
  const model = providers.find(item => item.id === fb.provider)?.models.find(item => item.id === fb.model)?.label || fb.model;
  return [name, model, fb.effort].filter(Boolean).join(' · ');
}

/** The fallback an agent profile uses, resolving the built-in default. */
export function profileFallback(config: Pick<ProfileConfig, 'backend' | 'fallback'>, providers: ProviderInfo[]): FallbackConfig | null {
  if (config.fallback?.enabled === false) return null;
  if (config.fallback?.provider) return config.fallback;
  return providers.find(item => item.id === config.backend)?.default_fallback || null;
}

/** A starting point when someone switches to a custom fallback. */
export function initialFallback(backend: string, providers: ProviderInfo[]): FallbackConfig {
  const preset = providers.find(item => item.id === backend)?.default_fallback;
  if (preset) return { ...preset, effort: null };
  const other = providers.find(item => item.id !== backend && item.available) || providers.find(item => item.id !== backend) || providers[0];
  return { provider: other?.id, model: other?.models[0]?.id || null, effort: null };
}

/** Provider, model and effort pickers for a custom fallback. */
export function FallbackFields({ value, providers, onChange, idPrefix }: {
  value: FallbackConfig; providers: ProviderInfo[]; onChange: (value: FallbackConfig) => void; idPrefix: string;
}) {
  const provider = providers.find(item => item.id === value.provider);
  const listId = `${idPrefix}-fallback-models-${value.provider || 'none'}`;
  return <div className="fallback-fields">
    <label>Provider<NativeSelect value={value.provider || ''} onChange={event => {
      const next = providers.find(item => item.id === event.target.value);
      onChange({ provider: event.target.value, model: next?.models[0]?.id || null,
        effort: value.effort && next?.capabilities.reasoning_effort_levels.includes(value.effort) ? value.effort : null });
    }}>
      {providers.map(item => <option key={item.id} value={item.id}>{item.display_name}{item.available ? '' : ' (CLI not found)'}</option>)}
    </NativeSelect></label>
    <label>Model<input list={listId} required value={value.model || ''} placeholder="Model id"
      onChange={event => onChange({ ...value, model: event.target.value || null })} />
      <datalist id={listId}>{provider?.models.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</datalist></label>
    <label>Effort<NativeSelect value={value.effort || ''} onChange={event => onChange({ ...value, effort: event.target.value || null })}>
      <option value="">Same as agent</option>
      {provider?.capabilities.reasoning_effort_levels.map(level => <option key={level} value={level}>{level}</option>)}
    </NativeSelect></label>
  </div>;
}
