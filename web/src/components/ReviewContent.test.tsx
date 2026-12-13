import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import type { ReviewState } from '../types';
import { Chat } from './Chat';
import { ReviewContent } from './ReviewContent';

// Reading markup does not exercise the browser operation store or issue actions.
vi.mock('../useOperation', () => ({ useOperation: () => ({ current: undefined, unresolved: false, durable: true }) }));

const state: ReviewState = {
  type: 'review_state', id: 'approval', step: { id: 'acceptance', label: 'Acceptance' },
  author: { step: 'implement', label: 'Implementation', role: 'implementer' },
  context: 'Review the work.', instructions: 'Choose a decision.', summary: 'Author summary',
  other_summaries: [{ id: 'review', label: 'Review', role: 'reviewer', summary: 'Peer summary' }],
  questions: [{ id: 'q1', text: 'Which colour?' }], answers: {}, revision: 1,
  revisions: [{ revision: 1, author: 'implementer', markdown: 'Author result', outputs: { changes: 'Author result' } }],
  messages: [], status: 'waiting', actions: {},
  supporting: [{ id: 'review', label: 'Review', role: 'reviewer', markdown: 'Peer checks' }],
};

describe('review presentation regressions', () => {
  it('keeps the composer editable when submission is disabled', () => {
    const html = renderToStaticMarkup(<MemoryRouter><Chat label="Draft a task" messages={[]} disabled onSubmit={async () => undefined} /></MemoryRouter>);
    const textarea = html.match(/<textarea\b[^>]*>/)?.[0];
    expect(textarea).toBeDefined();
    expect(textarea).not.toMatch(/\b(?:readonly|disabled|aria-disabled)\b/i);
    expect(html).toMatch(/<button\b[^>]*\bdisabled/);
  });

  it('puts supporting summaries after the author questions, chat and result', () => {
    const html = renderToStaticMarkup(<MemoryRouter><ReviewContent state={state} requestId="request" answers={{}} setAnswer={() => undefined} disabled={false} /></MemoryRouter>);
    const labels = ['Summary · Implementation', 'Questions from Implementation', 'Chat with Implementation', 'Full result · Implementation', 'Other results used by this step', 'Peer summary'];
    const positions = labels.map(label => html.indexOf(label));
    positions.forEach(position => expect(position).toBeGreaterThanOrEqual(0));
    expect(positions).toEqual([...positions].sort((a, b) => a - b));
    expect(html).not.toMatch(/<h3[^>]*>Summary · Review/);
  });

  it('retains a supporting summary even when there are no technical outputs', () => {
    const html = renderToStaticMarkup(<MemoryRouter><ReviewContent state={{ ...state, supporting: [] }} requestId="request" answers={{}} setAnswer={() => undefined} disabled={false} /></MemoryRouter>);
    expect(html).toContain('Other results used by this step');
    expect(html).toContain('Peer summary');
  });
});
