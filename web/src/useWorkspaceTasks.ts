import { useEffect, useRef, useState } from 'react';
import { get } from './api';
import { useResource } from './useResource';
import type { TaskRecord, WorkspaceRecord } from './types';
interface Page { tasks: TaskRecord[]; next_cursor: string | null }

/** Poll the newest window; older pages are snapshots until the hub is reopened. */
export function useWorkspaceTasks(workspace?: WorkspaceRecord) {
  const base = !workspace ? null : workspace.kind === 'main'
    ? `/api/tasks?repository_id=${encodeURIComponent(workspace.repository_id)}&archived=all`
    : `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/tasks`;
  const [limit, setLimit] = useState(20);
  const resource = useResource<Page>(base ? `${base}${base.includes('?') ? '&' : '?'}limit=${limit}` : null);
  const last = useRef<{ base: string | null; page?: Page }>({ base });
  if (last.current.base !== base) last.current = { base };
  if (resource.data) last.current.page = resource.data;
  const [older, setOlder] = useState<{ base: string | null; tasks: TaskRecord[]; cursor: string | null; loaded: boolean }>({ base, tasks: [], cursor: null, loaded: false });
  const [loadingMore, setLoadingMore] = useState(false);
  const [pageError, setPageError] = useState('');
  const lock = useRef(false);
  const generation = useRef(base);
  generation.current = base;
  useEffect(() => { setLimit(20); setOlder({ base, tasks: [], cursor: null, loaded: false }); setPageError(''); }, [base]);
  const snapshot = older.base === base ? older : { tasks: [], cursor: null, loaded: false };
  const page = last.current.page;
  const cursor = snapshot.loaded ? snapshot.cursor : page?.next_cursor;
  const seen = new Set<string>();
  const tasks = [...(page?.tasks || []), ...snapshot.tasks].filter(task => !seen.has(task.task_id) && !!seen.add(task.task_id));
  async function loadMore() {
    if (!base || lock.current || !cursor) return;
    if (limit < 100) { setLimit(value => Math.min(100, value + 20)); return; }
    lock.current = true; setLoadingMore(true); setPageError('');
    try {
      const next = await get<Page>(`${base}${base.includes('?') ? '&' : '?'}limit=20&before=${encodeURIComponent(cursor)}`);
      if (generation.current === base) setOlder(previous => ({ base, tasks: [...(previous.base === base ? previous.tasks : []), ...next.tasks], cursor: next.next_cursor, loaded: true }));
    } catch (reason) { if (generation.current === base) setPageError(String(reason)); }
    finally { lock.current = false; setLoadingMore(false); }
  }
  return { tasks, loading: !page && resource.loading, error: resource.error || pageError, hasMore: !!cursor,
    loadMore, loadingMore: loadingMore || !!page && resource.path !== null && resource.data === undefined,
    refresh: () => { if (pageError) void loadMore(); resource.refresh(); } };
}
