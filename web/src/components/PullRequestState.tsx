import { CircleAlert, CircleCheck, CircleDot, GitPullRequestDraft, LoaderCircle, type LucideIcon } from 'lucide-react';
import type { PullRequest } from '../types';
import type { BadgeStatus } from './ui/Badge';
import { Badge } from './ui/Badge';
import { pullRequestFacts, pullRequestSummary, pullRequestTone } from '../pullRequestStatus';

const icons: Record<BadgeStatus, LucideIcon> = { danger: CircleAlert, running: LoaderCircle, waiting: CircleDot, done: CircleCheck, idle: GitPullRequestDraft };

/** The pull request's overall state as a colored icon, for rows and compact headers. */
export function PullRequestIcon({ pull }: { pull: PullRequest }) {
  const tone = pullRequestTone(pull);
  const Icon = icons[tone];
  return <span className={`status-symbol is-${tone} ${tone === 'running' ? 'working' : ''}`} role="img" aria-label={pullRequestSummary(pull)}><Icon aria-hidden="true" /></span>;
}

/** Badges for each fact about the pull request: draft, conflicts, checks and review. */
export function PullRequestBadges({ pull, counts = true }: { pull: PullRequest; counts?: boolean }) {
  return <>{pullRequestFacts(pull, { counts }).map(fact => <Badge key={fact.label} variant={fact.tone} icon={false}>{fact.label}</Badge>)}</>;
}
