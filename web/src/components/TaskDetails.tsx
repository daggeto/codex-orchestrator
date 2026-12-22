import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';
import { Tabs } from '@base-ui/react/tabs';
import { X } from 'lucide-react';
import { Button } from './ui/Button';
import { Sheet, SheetContent, SheetTitle } from './ui/primitives/sheet';

export interface DetailTab { id: string; label: string; count?: number; render: () => ReactNode }

/** Entry points for everything that is not needed to act. Hidden while the panel itself is open. */
export function DetailsBar({ tabs, onOpen }: { tabs: DetailTab[]; onOpen: (id: string) => void }) {
  return <nav className="details-bar" aria-label="Task details"><span>Details, when you want them</span>
    {tabs.map(tab => <Button key={tab.id} id={`open-${tab.id}`} variant="ghost" onClick={() => onOpen(tab.id)}>{tab.label}{!!tab.count && <small>{tab.count}</small>}</Button>)}
  </nav>;
}

export function DetailsPanel({ tabs, active, onChange, onClose, sheet }: { tabs: DetailTab[]; active: string; onChange: (id: string) => void; onClose: () => void; sheet: boolean }) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (sheet) return;
    panel.current?.querySelector<HTMLElement>('[role=tab][aria-selected=true]')?.focus({ preventScroll: true });
  }, [sheet]);
  const body = <Tabs.Root ref={panel} className="details-panel" value={active} onValueChange={value => onChange(String(value))}
    onKeyDown={event => { if (!sheet && event.key === 'Escape' && !event.defaultPrevented) onClose(); }}>
    <div className="details-panel-head">
      <Tabs.List className="details-tabs" aria-label="Task details">{tabs.map(tab => <Tabs.Tab key={tab.id} value={tab.id} className="details-tab">{tab.label}</Tabs.Tab>)}</Tabs.List>
      {!sheet && <Button variant="ghost" size="icon-sm" aria-label="Close details" onClick={onClose}><X aria-hidden="true" /></Button>}
    </div>
    {tabs.map(tab => <Tabs.Panel key={tab.id} value={tab.id} className="details-content">{tab.id === active && tab.render()}</Tabs.Panel>)}
  </Tabs.Root>;
  return sheet ? <Sheet open onOpenChange={open => { if (!open) onClose(); }}><SheetContent side="right" className="details-sheet" finalFocus={false}><SheetTitle className="visually-hidden">Task details</SheetTitle>{body}</SheetContent></Sheet>
    : <aside className="details-aside">{body}</aside>;
}
