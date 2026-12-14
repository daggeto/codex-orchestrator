import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PendingInput } from './PendingInput';
import { ReviewContent } from './ReviewContent';
import type { ReviewState } from '../types';

vi.mock('../useOperation', () => ({ useOperation: () => ({ current: undefined, unresolved: false, durable: true }) }));
vi.mock('./ReviewContent', () => ({ ReviewContent: vi.fn(() => null) }));

const state: ReviewState = {
  type: 'review_state', id: 'approval', step: { id: 'acceptance', label: 'Acceptance' },
  author: { step: 'implement', label: 'Implementation', role: 'implementer' },
  context: '', instructions: '', summary: '', other_summaries: [], supporting: [],
  questions: [], answers: {}, revision: 1,
  revisions: [{ revision: 1, author: 'implementer', markdown: 'Result', outputs: {} }],
  messages: [], status: 'waiting', actions: {},
};

describe('review discussion refresh', () => {
  it('refreshes discussion without resolving or dismissing the pending approval', () => {
    const refresh = vi.fn(), resolved = vi.fn(), dismissed = vi.fn();
    renderToStaticMarkup(<PendingInput input={{ request_id: 'request', kind: 'review', prompt: 'Review', options: [state] }}
      onRefresh={refresh} onResolved={resolved} onDismiss={dismissed} />);
    const props = vi.mocked(ReviewContent).mock.calls.at(-1)?.[0];
    expect(props?.refresh).toBe(refresh);
    props!.refresh!();
    expect(refresh).toHaveBeenCalledOnce();
    expect(resolved).not.toHaveBeenCalled();
    expect(dismissed).not.toHaveBeenCalled();
  });
});
