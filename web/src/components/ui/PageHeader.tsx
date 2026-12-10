import type { ReactNode } from 'react';
export function PageHeader({ title, description, eyebrow, actions, titleClassName, titleHint }: { title: string; description?: ReactNode; eyebrow?: ReactNode; actions?: ReactNode; titleClassName?: string; titleHint?: string }) {
  return <header className="page-header"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1 className={titleClassName} title={titleHint}>{title}</h1>{description && <div className="page-description">{description}</div>}</div>{actions && <div className="page-actions">{actions}</div>}</header>;
}
