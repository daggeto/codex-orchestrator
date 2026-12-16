import { useCallback, useRef } from 'react';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/primitives/sheet';
import { DevSetupEditor } from './DevSetupEditor';

export function DevSetupSheet({ workspaceId, checkout, running, onClose, onSaved }: {
  workspaceId: string; checkout: string;
  running: boolean; onClose: () => void; onSaved: () => void;
}) {
  const dirty = useRef<string | null>(null);
  const opener = useRef(document.activeElement as HTMLElement | null);
  const setDirty = useCallback((file: string | null) => { dirty.current = file; }, []);
  const base = `/api/workspaces/${encodeURIComponent(workspaceId)}/dev-setup`;
  const folder = `${checkout}/.orch/dev`;
  function discard() {
    if (dirty.current && !window.confirm(`Discard unsaved changes to ${dirty.current}?`)) return false;
    dirty.current = null;
    return true;
  }
  return <Sheet open onOpenChange={open => { if (!open && discard()) onClose(); }}>
    <SheetContent side="right" className="dev-setup-sheet" finalFocus={opener}>
      <SheetHeader className="dev-setup-header">
        <SheetTitle>Docker setup</SheetTitle>
        {/* Long checkout paths keep their meaningful tail visible; the full path is in the tooltip. */}
        <SheetDescription className="dev-setup-path" title={folder}><bdi>{folder}</bdi></SheetDescription>
      </SheetHeader>
      <div className="dev-setup-panel">
        <DevSetupEditor base={base} onDirty={setDirty} onSaved={onSaved} running={running} />
      </div>
    </SheetContent>
  </Sheet>;
}
