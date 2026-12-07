import { useState } from 'react';
import { Link } from 'react-router';
import { ExternalLink, RefreshCw } from 'lucide-react';
import { get } from '../api';
import { useResource } from '../useResource';
import type { PullRequest, PullRequestList as PullRequestListData, WorkspaceRecord } from '../types';
import { Badge } from './ui/Badge';
import { Notice } from './ui/Notice';
import { PullRequestBadges, PullRequestIcon } from './PullRequestState';
import { relativeTime } from '../relativeTime';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import { BriefStartSheet } from './BriefStartSheet';

export function pullRequestPath(repositoryId: string, branch?: string, refresh = false) {
  const query = new URLSearchParams();
  if (branch) query.set('branch', branch);
  if (refresh) query.set('refresh', '1');
  const suffix = query.toString();
  return `/api/repositories/${encodeURIComponent(repositoryId)}/pull-requests${suffix ? `?${suffix}` : ''}`;
}

/** Open pull requests for a repository, or only the one(s) for a worktree branch. */
export function PullRequestList({ repositoryId, main, branch, title = 'Open pull requests' }: {
  repositoryId: string; main?: WorkspaceRecord; branch?: string; title?: string;
}) {
  const resource = useResource<PullRequestListData>(pullRequestPath(repositoryId, branch), 30000);
  const [refreshing, setRefreshing] = useState(false);
  const [starting, setStarting] = useState<PullRequest | null>(null);
  const data = resource.data;
  async function refresh() {
    setRefreshing(true);
    // Bypass the server cache, then reload through the polling resource.
    try { await get(pullRequestPath(repositoryId, branch, true)); } catch { /* The resource reports errors. */ }
    finally { setRefreshing(false); resource.refresh(); }
  }
  const pulls = data?.pull_requests || [];
  if (branch && data?.available && !pulls.length) return null;
  const briefs = pulls.filter(pull => pull.brief).length;
  return <Card className="pull-requests">
    <div className="section-head">
      <h2>{title}{data?.available && <span className="section-count">{pulls.length}</span>}{!branch && briefs > 0 && <Badge variant="waiting" icon={false}>{briefs} {briefs === 1 ? 'brief' : 'briefs'} to plan</Badge>}</h2>
      <Button variant="ghost" aria-label="Refresh pull requests" disabled={refreshing} onClick={() => void refresh()}><RefreshCw aria-hidden="true" className={refreshing ? 'spin' : ''} />Refresh</Button>
    </div>
    {resource.error && <Notice tone="danger" title="Couldn't load pull requests.">{resource.error}</Notice>}
    {!data && !resource.error && <p role="status" className="muted">Loading pull requests…</p>}
    {data && !data.available && <Notice tone="info" title="GitHub is not connected.">{data.reason}</Notice>}
    {data?.available && !pulls.length && <p className="muted">No open pull requests.</p>}
    {!!pulls.length && <ul className="pull-request-list">{[...pulls].sort((a, b) => Number(b.brief && canStartBriefs(main, branch)) - Number(a.brief && canStartBriefs(main, branch))).map(pull => <PullRequestRow key={pull.number} pull={pull} canStart={canStartBriefs(main, branch)} onStart={() => setStarting(pull)} />)}</ul>}
    {starting && main && <BriefStartSheet pull={starting} main={main} onClose={() => setStarting(null)} onStarted={() => { setStarting(null); void refresh(); }} />}
  </Card>;
}
const canStartBriefs = (main: WorkspaceRecord | undefined, branch: string | undefined) => !!main && !branch;

function PullRequestRow({ pull, canStart, onStart }: { pull: PullRequest; canStart: boolean; onStart: () => void }) {
  return <li className={`pull-request ${pull.brief ? 'is-brief' : ''}`}>
    <PullRequestIcon pull={pull} />
    <div className="pull-request-main">
      <a className="pull-request-title" href={pull.url} target="_blank" rel="noreferrer" title={`#${pull.number} ${pull.title}`}><span className="pull-request-number">#{pull.number}</span><span>{pull.title}</span></a>
      <p className="pull-request-meta"><code>{pull.head}</code> → <code>{pull.base}</code>{pull.author && <> · {pull.author}</>}{pull.updated_at && <> · <time dateTime={pull.updated_at}>{relativeTime(pull.updated_at)}</time></>}</p>
      <div className="pull-request-badges">
        {pull.brief && <Badge variant="waiting" icon={false}>Brief</Badge>}
        <PullRequestBadges pull={pull} />
        {pull.labels.filter(label => label.toLowerCase() !== 'brief').map(label => <Badge key={label}>{label}</Badge>)}
      </div>
    </div>
    <div className="pull-request-actions">
      {pull.vercel?.preview_url && <a className="pull-request-link" href={pull.vercel.preview_url} target="_blank" rel="noreferrer"><ExternalLink aria-hidden="true" />Preview</a>}
      {pull.vercel?.inspect_url && <a className="pull-request-link" href={pull.vercel.inspect_url} target="_blank" rel="noreferrer" title={`Vercel deployment${pull.vercel.state ? `: ${pull.vercel.state}` : ''}`}>Vercel</a>}
      {pull.workspace_id && <Link className="pull-request-link" to={`/workspaces/${encodeURIComponent(pull.workspace_id)}`}>Worktree</Link>}
      {pull.task_id && <Link className="pull-request-link" to={`/tasks/${encodeURIComponent(pull.task_id)}`}>Task{pull.task_status ? ` · ${pull.task_status.replaceAll('_', ' ')}` : ''}</Link>}
      {pull.brief && canStart && <Button variant="primary" onClick={onStart}>Start planning</Button>}
    </div>
  </li>;
}
