import type { ComponentProps, ReactNode } from 'react';
import { CircleCheck, CircleQuestionMark } from 'lucide-react';

/**
 * The frame for anything a waiting task asks the user to answer: questions, approvals and plan reviews.
 * Renders as a form when given onSubmit, otherwise as a section.
 */
export function ApprovalPanel({ title, asker, meta, position, resolved = false, headingId, className = '', children, ...props }: {
  title: ReactNode; asker?: ReactNode; meta?: ReactNode; position?: { index: number; total: number };
  resolved?: boolean; headingId?: string; children: ReactNode;
} & Omit<ComponentProps<'form'>, 'title'>) {
  const Icon = resolved ? CircleCheck : CircleQuestionMark;
  const header = <header className="approval-panel-header">
    <Icon className="approval-panel-icon" aria-hidden="true" />
    <div className="approval-panel-heading">
      {(asker || position) && <p className="approval-panel-overline">{asker}{asker && position && position.total > 1 ? ' · ' : ''}{position && position.total > 1 && `${position.index + 1} of ${position.total}`}</p>}
      <h2 id={headingId} tabIndex={headingId ? -1 : undefined}>{title}</h2>
      {meta && <p className="approval-panel-meta">{meta}</p>}
    </div>
  </header>;
  const classes = `approval-panel ${resolved ? 'is-resolved' : ''} ${className}`;
  if (props.onSubmit) return <form className={classes} {...props}>{header}{children}</form>;
  const { onSubmit: _ignored, ...rest } = props;
  return <section className={classes} {...(rest as ComponentProps<'section'>)}>{header}{children}</section>;
}
