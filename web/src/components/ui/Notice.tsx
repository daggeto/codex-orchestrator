import type { ReactNode } from 'react';
import { CircleAlert, CircleCheck, CircleQuestionMark, Info, LoaderCircle } from 'lucide-react';

export type NoticeTone = 'danger' | 'waiting' | 'running' | 'done' | 'info';
const icons = { danger: CircleAlert, waiting: CircleQuestionMark, running: LoaderCircle, done: CircleCheck, info: Info };

/** An inline outcome or operation message. Danger and waiting notices announce themselves as alerts. */
export function Notice({ tone = 'info', title, children, action, className = '' }: {
  tone?: NoticeTone; title?: ReactNode; children?: ReactNode; action?: ReactNode; className?: string;
}) {
  const Icon = icons[tone];
  const role = tone === 'danger' || tone === 'waiting' ? 'alert' : 'status';
  return <div role={role} className={`notice is-${tone} ${className}`}>
    <Icon className="notice-icon" aria-hidden="true" />
    <div className="notice-body">{title && <strong>{title}</strong>}{title && children ? ' ' : null}{children}</div>
    {action && <div className="notice-action">{action}</div>}
  </div>;
}
