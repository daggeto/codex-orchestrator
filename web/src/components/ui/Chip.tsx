import { Menu } from '@base-ui/react/menu';
import { ChevronDown, X } from 'lucide-react';
import { useRef, useState, type ReactNode, type Ref } from 'react';
import { Tooltip, TooltipContent, TooltipTrigger } from './primitives/tooltip';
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

/** Static context with a separate, named remove control and full-value tooltip. */
export function ChipRemovable({ label, prefix, value, mono, detail, onRemove, id }: {
  label: string; prefix?: string; value?: string; mono?: boolean; detail?: string; onRemove: () => void; id: string;
}) {
  const [open, setOpen] = useState(false);
  const hovered = useRef(false);
  const focused = useRef(false);
  return <Tooltip open={open} onOpenChange={setOpen}>
    <TooltipTrigger nativeButton={false} tabIndex={-1} role="listitem" render={<li className="chip assistant-chip" data-chip-id={id} />}
      onPointerEnter={() => { hovered.current = true; setOpen(true); }}
      onPointerLeave={() => { hovered.current = false; setOpen(focused.current); }}>
      <span className="assistant-chip-label">{value !== undefined ? <>{prefix && <><span className="chip-leading">{prefix}</span>{' '}</>}<span className={mono ? 'assistant-chip-mono' : undefined}>{value}</span></> : <span className={mono ? 'assistant-chip-mono' : undefined}>{label}</span>}</span>
      <Button variant="ghost" size="icon-xs" className="chip-remove" aria-label={`Remove ${label}`} data-remove-for={id} onClick={onRemove}
        onFocus={() => { focused.current = true; setOpen(true); }} onBlur={() => { focused.current = false; setOpen(hovered.current); }}><X size={12} aria-hidden /></Button>
    </TooltipTrigger>
    <TooltipContent>{label}{detail && <><br /><code>{detail}</code></>}</TooltipContent>
  </Tooltip>;
}
