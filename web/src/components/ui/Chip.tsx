import { Menu } from '@base-ui/react/menu';
import { ChevronDown } from 'lucide-react';
import type { ReactNode, Ref } from 'react';
import { Button } from './Button';

/** Design-system addition: sentence-like settings trigger, backed by Base UI Menu. */
export function Chip({ name, leading, value, children, tone, triggerRef, disabled = false }: {
  name: string; leading?: string; value: string; children: ReactNode; tone?: 'danger'; triggerRef?: Ref<HTMLButtonElement>; disabled?: boolean;
}) {
  return <Menu.Root><Menu.Trigger ref={triggerRef} disabled={disabled} aria-label={`${name}: ${value}`} aria-haspopup="menu"
    render={<Button variant="ghost" size="sm" className={`chip ${tone === 'danger' ? 'is-danger' : ''}`} />}>
    {leading && <span className="chip-leading">{leading}</span>}<span>{value}</span><ChevronDown aria-hidden="true" />
  </Menu.Trigger><Menu.Portal><Menu.Positioner align="start" sideOffset={4} className="shell-menu-positioner"><Menu.Popup className="shell-menu-popup">{children}</Menu.Popup></Menu.Positioner></Menu.Portal></Menu.Root>;
}
export function ChipStatic({ leading, children }: { leading?: string; children: ReactNode }) {
  return <span className="chip">{leading && <span className="chip-leading">{leading}</span>}{children}</span>;
}
