import { useCallback, useRef, useState } from 'react';
import { FileCode2, MessageSquare } from 'lucide-react';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/primitives/sheet';
import { DevSetupChat } from './DevSetupChat';
import { DevSetupEditor } from './DevSetupEditor';

const views = [{ id: 'chat', label: 'Chat', Icon: MessageSquare }, { id: 'files', label: 'Files', Icon: FileCode2 }] as const;

export function DevSetupSheet({ workspaceId, checkout, initialView, includeLog = false, running, onClose, onSaved }: {
  workspaceId: string; checkout: string; initialView: 'chat' | 'files'; includeLog?: boolean;
  running: boolean; onClose: () => void; onSaved: () => void;
}) {
  const [view, setView] = useState(initialView);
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
  function changeView(next: 'chat' | 'files') { if (next !== view && discard()) setView(next); }
  return <Sheet open onOpenChange={open => { if (!open && discard()) onClose(); }}>
    <SheetContent side="right" className="dev-setup-sheet" finalFocus={opener}>
      <SheetHeader className="dev-setup-header">
        <SheetTitle>Docker setup</SheetTitle>
        {/* Long checkout paths keep their meaningful tail visible; the full path is in the tooltip. */}
        <SheetDescription className="dev-setup-path" title={folder}><bdi>{folder}</bdi></SheetDescription>
        <div className="dev-setup-tabs" role="tablist" aria-label="Docker setup view">
          {views.map(({ id, label, Icon }) => <button key={id} type="button" role="tab" id={`dev-setup-tab-${id}`} aria-selected={view === id} aria-controls="dev-setup-panel"
            onClick={() => changeView(id)}><Icon size={14} aria-hidden />{label}</button>)}
        </div>
      </SheetHeader>
      <div className="dev-setup-panel" id="dev-setup-panel" role="tabpanel" aria-labelledby={`dev-setup-tab-${view}`}>
        {view === 'chat'
          ? <DevSetupChat workspaceId={workspaceId} base={base} includeLog={includeLog} beforeApply={discard} onApplied={onSaved} onEditor={() => changeView('files')} />
          : <DevSetupEditor base={base} onDirty={setDirty} onChat={() => changeView('chat')} onSaved={onSaved} running={running} />}
      </div>
    </SheetContent>
  </Sheet>;
}
