import { useEffect, useRef, useState } from 'react';
import { get, send } from '../api';
import { useResource } from '../useResource';
import type { DevSetupListing, DevSetupSaveResult } from '../types';
import { FileCode2, Plus } from 'lucide-react';
import { Button } from './ui/Button';

export function DevSetupEditor({ base, onDirty, onChat, onSaved, running }: {
  base: string; onDirty: (file: string | null) => void; onChat: () => void; onSaved: () => void; running: boolean;
}) {
  const listing = useResource<DevSetupListing>(base, 0);
  const [path, setPath] = useState('');
  const [content, setContent] = useState('');
  const [original, setOriginal] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [newName, setNewName] = useState('');
  const [adding, setAdding] = useState(false);
  const editor = useRef<HTMLTextAreaElement>(null);
  const selectedOnce = useRef(false);
  const dirty = content !== original;
  useEffect(() => { onDirty(dirty ? path : null); }, [dirty, path, onDirty]);
  useEffect(() => {
    const first = listing.data?.files[0]?.path;
    if (first && !selectedOnce.current) { selectedOnce.current = true; void select(first); }
  }, [listing.data]);
  async function select(file: string, create = false) {
    if (dirty && !window.confirm(`Discard unsaved changes to ${path}?`)) return;
    setBusy(true); setMessage('');
    try {
      const text = create ? '' : (await get<{content: string}>(`${base}/files/${file.split('/').map(encodeURIComponent).join('/')}`)).content;
      setPath(file); setContent(text); setOriginal(text);
      // A new empty file is a draft even before the first keystroke.
      if (create) setOriginal('\u0000');
      setAdding(false);
      requestAnimationFrame(() => editor.current?.focus());
    } catch (reason) { setMessage(String(reason)); }
    finally { setBusy(false); }
  }
  function add() {
    const parts = newName.split('/');
    if (parts.length > 3 || parts.some(p => !/^[A-Za-z0-9_.-]+$/.test(p) || p === '.' || p === '..')) { setMessage('Use a relative path inside .orch/dev, at most three levels deep.'); return; }
    if (listing.data?.files.some(file => file.path === newName)) { void select(newName); return; }
    void select(newName, true);
  }
  async function save() {
    setBusy(true); setMessage('Saving…');
    try {
      const result = await send<DevSetupSaveResult>('PUT', `${base}/files/${path.split('/').map(encodeURIComponent).join('/')}`, {content}, 30000);
      setOriginal(content); onDirty(null);
      setMessage(!result.validation ? 'Saved. Add compose.yaml to validate the setup.' : result.validation.unavailable ? "Saved. Couldn't validate because Docker isn't running." : result.validation.ok ? 'Saved. Compose config is valid.' : 'Saved, but docker compose config found errors:\n' + result.validation.errors);
      listing.refresh(); onSaved();
    } catch (reason) { setMessage(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  return <div className="dev-setup-editor">
    {listing.error && <p role="alert">{listing.error}</p>}
    <div className="dev-setup-toolbar">
      <nav className="dev-setup-files" aria-label="Docker setup files">{listing.data?.files.map(file => <Button key={file.path} size="sm" variant={path === file.path ? 'secondary' : 'ghost'} aria-current={path === file.path ? 'page' : undefined} disabled={busy} onClick={() => void select(file.path)}><code>{file.path}</code></Button>)}</nav>
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => setAdding(true)}><Plus size={14} aria-hidden /> Add file</Button>
    </div>
    {adding && <form className="dev-setup-new-file" onSubmit={event => { event.preventDefault(); add(); }}>
      <label htmlFor="dev-setup-new-file">File path relative to .orch/dev</label>
      <div><input id="dev-setup-new-file" autoFocus placeholder="e.g. compose.yaml or app/Dockerfile" value={newName} onChange={event => setNewName(event.target.value)} />
        <Button type="submit" variant="primary" disabled={!newName.trim()}>Create</Button><Button variant="ghost" onClick={() => setAdding(false)}>Cancel</Button></div>
    </form>}
    {!path && !adding && <div className="dev-setup-empty">
      <span className="dev-setup-empty-icon" aria-hidden><FileCode2 size={20} /></span>
      <h3>No file selected</h3>
      <p>Pick a file above, start a compose file by hand, or let the agent draft the setup for you.</p>
      <div className="dev-setup-empty-actions"><Button variant="primary" disabled={busy} onClick={() => void select('compose.yaml', true)}>Create compose.yaml</Button><Button onClick={onChat}>Ask the agent instead</Button></div>
    </div>}
    {path && <div className="dev-setup-file">
      <div className="dev-setup-file-head"><label htmlFor="dev-setup-content"><code>{path}</code></label>{dirty && <span className="dev-setup-file-status is-changed">Unsaved</span>}
        <Button variant="primary" size="sm" disabled={busy || !dirty} onClick={() => void save()}>{busy ? 'Saving…' : 'Save file'}</Button></div>
      <textarea ref={editor} autoFocus id="dev-setup-content" spellCheck={false} wrap="off" value={content} disabled={busy} onChange={event => setContent(event.target.value)} />
    </div>}
    {message && <pre role="status">{message}</pre>}
    {running && <p className="muted">Changes apply on the next start.</p>}
  </div>;
}
