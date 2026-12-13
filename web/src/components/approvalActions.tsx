import { useEffect, useRef, useState } from 'react';
import { ApiError, post } from '../api';
import { useOperation } from '../useOperation';
import { MessageContent } from './MessageContent';

/** Persist exact action identities so an uncertain submission can be replayed. */
export function useApprovalAction(storageKey: string, url: string, acceptedActions?: Record<string, unknown>) {
  const operation = useOperation<Record<string, unknown>>(storageKey, 'plan-action');
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const attempt = operation.current;
    if (attempt && operation.unresolved && acceptedActions?.[attempt.id]) operation.settle(attempt, 'accepted');
  }, [acceptedActions, operation.current]);
  async function send(payload: Record<string, unknown>, replay = false, origin?: string) {
    if (lock.current || (!replay && operation.unresolved)) throw new Error('Check the saved action before sending another message.');
    lock.current = true; setBusy(true); setError('');
    let attempt;
    try {
      attempt = replay ? operation.current : operation.prepare(payload, 0, undefined, origin);
      if (!attempt?.request) throw new Error('No saved action is available.');
      await post(url, { ...attempt.request, idempotency_key: attempt.id });
      const receipt = operation.settle(attempt, 'accepted');
      return { attempt, accepted: receipt.status === 'accepted' && operation.isCurrent(attempt) };
    } catch (reason) {
      if (attempt) operation.settle(attempt, reason instanceof ApiError && [400, 404, 409].includes(reason.status) ? 'rejected' : 'uncertain', undefined, String(reason));
      if (!attempt) setError(String(reason));
      throw reason;
    } finally { lock.current = false; setBusy(false); }
  }
  return { operation, busy, error, send };
}

export function RevisionHistory({ revisions, title = 'Revision history' }: { revisions: { revision: number; author: string; markdown: string }[]; title?: string }) {
  return <details><summary>{title}</summary>{revisions.map(revision => <details key={revision.revision}><summary>Revision {revision.revision} · {revision.author}</summary><MessageContent text={revision.markdown} /></details>)}</details>;
}
