import { useEffect, useState } from 'react';
import { get } from '../api';

type UsageWindow = { used_percent: number; resets_at: string | null; window_minutes: number };
type ProviderUsage = { available: boolean; error?: string; five_hour?: UsageWindow | null; weekly?: UsageWindow | null; updated_at?: string };
type Usage = { claude: ProviderUsage; codex: ProviderUsage };

const REFRESH_MS = 60_000;

function resetLabel(iso: string | null | undefined, now: number) {
  if (!iso) return 'Not started';
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return 'Resetting now';
  const minutes = Math.round(ms / 60_000);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  const left = days ? `${days}d ${hours % 24}h` : hours ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
  const at = new Date(iso).toLocaleString([], days ? { weekday: 'short', hour: 'numeric', minute: '2-digit' } : { hour: 'numeric', minute: '2-digit' });
  return `Resets in ${left} · ${at}`;
}

function Meter({ label, window, now }: { label: string; window?: UsageWindow | null; now: number }) {
  if (!window) return null;
  const used = Math.min(100, Math.max(0, window.used_percent));
  const tone = used >= 90 ? 'danger' : used >= 70 ? 'warning' : 'ok';
  return <div className="usage-meter">
    <div className="usage-meter-row"><span>{label}</span><strong>{Math.round(used)}%</strong></div>
    <div className="usage-bar" role="meter" aria-label={`${label} used`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={used}>
      <span className={`usage-fill ${tone}`} style={{ width: `${used}%` }} />
    </div>
    <small>{resetLabel(window.resets_at, now)}</small>
  </div>;
}

function Provider({ name, usage, now }: { name: string; usage?: ProviderUsage; now: number }) {
  return <section className="usage-provider">
    <h3>{name}</h3>
    {!usage ? <small>Loading…</small> : !usage.available ? <small>{usage.error || 'Unavailable'}</small> : <>
      <Meter label="5-hour limit" window={usage.five_hour} now={now} />
      <Meter label="Weekly limit" window={usage.weekly} now={now} />
    </>}
  </section>;
}

export function UsageWidget() {
  const [usage, setUsage] = useState<Usage>();
  const [error, setError] = useState('');
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    let active = true;
    const load = () => get<Usage>('/api/usage', AbortSignal.timeout(15000))
      .then(value => { if (active) { setUsage(value); setError(''); } })
      .catch(reason => { if (active) setError(reason?.status === 404 ? 'Restart the service to enable usage tracking.' : 'Usage is unavailable right now.'); });
    void load();
    const poll = setInterval(() => { void load(); }, REFRESH_MS);
    const tick = setInterval(() => setNow(Date.now()), 30_000);
    return () => { active = false; clearInterval(poll); clearInterval(tick); };
  }, []);
  const short = (u?: ProviderUsage) => u?.available && u.five_hour ? `${Math.round(u.five_hour.used_percent)}%` : '–';
  return <div className="usage-widget">
    <button type="button" className="usage-float" aria-describedby="usage-panel">
      <span>Claude {short(usage?.claude)}</span><span className="usage-separator"> · </span><span>Codex {short(usage?.codex)}</span>
    </button>
    <div id="usage-panel" role="tooltip" className="usage-panel">
      {error && !usage ? <small role="alert">{error}</small> : <>
        <Provider name="Claude" usage={usage?.claude} now={now} />
        <Provider name="Codex" usage={usage?.codex} now={now} />
      </>}
    </div>
  </div>;
}
