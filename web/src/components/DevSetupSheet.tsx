import { useCallback, useRef, useState } from 'react';
import { Button } from './ui/Button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/primitives/sheet';
import { DevSetupChat } from './DevSetupChat';
import { DevSetupEditor } from './DevSetupEditor';

export function DevSetupSheet({ workspaceId, checkout, initialView, includeLog = false, running, onClose, onSaved }: {
  workspaceId: string; checkout: string; initialView: 'chat' | 'files'; includeLog?: boolean;
  running: boolean; onClose: () => void; onSaved: () => void;
}) {
  const [view, setView] = useState(initialView);
  const dirty = useRef<string | null>(null);
  const opener = useRef(document.activeElement as HTMLElement | null);
  const setDirty = useCallback((file: string | null) => { dirty.current = file; }, []);
  const base = `/api/workspaces/${encodeURIComponent(workspaceId)}/dev-setup`;
  function discard() {
    if (dirty.current && !window.confirm(`Discard unsaved changes to ${dirty.current}?`)) return false;
    dirty.current = null;
    return true;
  }
  function changeView(next: 'chat' | 'files') { if (next !== view && discard()) setView(next); }
  return <Sheet open onOpenChange={open => { if (!open && discard()) onClose(); }}>
    <SheetContent side="right" className="brief-sheet dev-setup-sheet" finalFocus={opener}>
      <SheetHeader><SheetTitle>Docker setup</SheetTitle><SheetDescription>{checkout}/.orch/dev</SheetDescription></SheetHeader>
      <div className="brief-sheet-body">
        <div><Button aria-pressed={view === 'chat'} onClick={() => changeView('chat')}>Chat</Button><Button aria-pressed={view === 'files'} onClick={() => changeView('files')}>Files</Button></div>
        {view === 'chat' ? <DevSetupChat workspaceId={workspaceId} base={base} includeLog={includeLog} beforeApply={discard} onApplied={onSaved} onEditor={() => changeView('files')} /> : <DevSetupEditor base={base} onDirty={setDirty} onChat={() => changeView('chat')} onSaved={onSaved} running={running} />}
      </div>
    </SheetContent>
  </Sheet>;
}
