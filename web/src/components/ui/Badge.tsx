import type { ComponentProps } from 'react';
import { CircleAlert, CircleCheck, CircleMinus, CircleQuestionMark, LoaderCircle } from 'lucide-react';
import { Badge as Primitive } from './primitives/badge';

export type BadgeStatus = 'running' | 'waiting' | 'danger' | 'done' | 'idle';
const statusIcons = { running: LoaderCircle, waiting: CircleQuestionMark, danger: CircleAlert, done: CircleCheck, idle: CircleMinus };

/** Maps a raw task, run, step or agent status to a badge state; unknown values stay neutral. */
export function statusVariant(status: string | null | undefined): BadgeStatus | undefined {
  switch (status) {
    case 'active': case 'running': case 'in_progress': case 'working': case 'merging': case 'accepted': return 'running';
    case 'waiting_input': case 'waiting': case 'pending_approval': case 'blocked': return 'waiting';
    case 'failed': case 'error': case 'recovery_required': return 'danger';
    case 'completed': case 'done': case 'merged': case 'succeeded': case 'already_integrated': return 'done';
    case 'cancelled': case 'archived': case 'stopped': case 'retired': case 'skipped': case 'pending': case 'queued': return 'idle';
    default: return undefined;
  }
}

/** Status badges always show an icon and a word; without a variant the badge is neutral metadata. */
export function Badge({ className = '', variant, icon = true, children, ...props }: Omit<ComponentProps<typeof Primitive>, 'variant'> & { variant?: BadgeStatus; icon?: boolean }) {
  const Icon = variant && icon ? statusIcons[variant] : null;
  return <Primitive variant={variant ?? 'outline'} className={`badge ${variant ? `badge-${variant}` : ''} ${className}`} {...props}>{Icon && <Icon aria-hidden="true" />}{children}</Primitive>;
}
