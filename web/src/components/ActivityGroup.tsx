import { memo, useState } from 'react';
import type { DurableEvent } from '../types';
import { activityLabel } from '../conversation';
// Payloads can be large; only serialize the ones a person actually expands.
export const ActivityGroup = memo(function ActivityGroup({ events }: { events: DurableEvent[] }) {
  const [open, setOpen] = useState(false);
  const counts = new Map<string, number>();
  for (const event of events) { const label = activityLabel(event); counts.set(label, (counts.get(label) || 0) + 1); }
  return <details className="activity-group" onToggle={e => setOpen(e.currentTarget.open)}><summary>{[...counts].map(([label, count]) => `${label} · ${count} events`).join(', ')}</summary>
    {open && events.map(event => <ActivityEvent key={event.id} event={event} />)}
  </details>;
});
function ActivityEvent({ event }: { event: DurableEvent }) {
  const [open, setOpen] = useState(false);
  return <details onToggle={e => setOpen(e.currentTarget.open)}><summary>{activityLabel(event)} <small>{event.kind}</small></summary>{open && <pre>{JSON.stringify(event.payload, null, 2)}</pre>}</details>;
}
