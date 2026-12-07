import type { PullRequest } from './types';
import type { BadgeStatus } from './components/ui/Badge';

export interface PullRequestFact { tone: BadgeStatus | undefined; label: string }

/** The one-word state of a pull request, worst first: conflict, failing, changes requested, running, waiting on review, ready. */
export function pullRequestTone(pull: PullRequest): BadgeStatus {
  if (pull.mergeable === 'conflicting' || pull.checks.state === 'failure' || pull.review === 'changes_requested') return 'danger';
  if (pull.checks.state === 'pending') return 'running';
  if (pull.draft) return 'idle';
  if (pull.review === 'review_required') return 'waiting';
  return pull.checks.state === 'success' || pull.review === 'approved' ? 'done' : 'idle';
}

/** Every fact worth a badge, in reading order. */
export function pullRequestFacts(pull: PullRequest, { counts = true } = {}): PullRequestFact[] {
  const total = pull.checks.passed + pull.checks.failed + pull.checks.pending;
  const tally = counts && total ? ` ${pull.checks.passed}/${total}` : '';
  const facts: PullRequestFact[] = [];
  if (pull.draft) facts.push({ tone: 'idle', label: 'Draft' });
  if (pull.mergeable === 'conflicting') facts.push({ tone: 'danger', label: 'Merge conflict' });
  if (pull.checks.state === 'failure') facts.push({ tone: 'danger', label: `Checks failing${tally}` });
  if (pull.checks.state === 'pending') facts.push({ tone: 'running', label: `Checks running${tally}` });
  if (pull.checks.state === 'success') facts.push({ tone: 'done', label: `Checks passed${tally}` });
  if (pull.review === 'changes_requested') facts.push({ tone: 'danger', label: 'Changes requested' });
  if (pull.review === 'review_required') facts.push({ tone: 'waiting', label: 'Review required' });
  if (pull.review === 'approved') facts.push({ tone: 'done', label: 'Approved' });
  return facts;
}

/** Spoken summary for icons and dots that carry the state alone. */
export function pullRequestSummary(pull: PullRequest) {
  const facts = pullRequestFacts(pull, { counts: false }).map(fact => fact.label.toLowerCase());
  return `Pull request #${pull.number}${facts.length ? `: ${facts.join(', ')}` : ', no checks'}`;
}
