import { describe, expect, it } from 'vitest';
import { pageSessionKey, panelOnPage } from './navigation';
import type { AssistantMode, AssistantSession } from './types';

const workflow = { key: 'workflow:build', origin: { path: '/workflows/build' } } as AssistantMode;
const feedbackLoop = { key: 'workflow:feedback-loop', origin: { path: '/workflows/feedback-loop' } } as AssistantMode;
const sessions = {
  [workflow.key]: { key: workflow.key, origin: workflow.origin } as AssistantSession,
};

describe('page-scoped assistant opening', () => {
  it('uses the destination registration instead of the previous workflow', () => {
    expect(pageSessionKey(feedbackLoop.origin.path, workflow.key, sessions, [workflow, feedbackLoop])).toBe(feedbackLoop.key);
    expect(panelOnPage(feedbackLoop.origin.path, workflow.key, sessions)).toBe(false);
  });

  it('shows no previous-page context on an unregistered page', () => {
    expect(pageSessionKey('/feedback', workflow.key, sessions, [workflow])).toBeUndefined();
    expect(panelOnPage('/feedback', workflow.key, sessions)).toBe(false);
    expect(panelOnPage('/feedback', null, sessions)).toBe(true);
  });

  it('resumes the saved chat on its own page, including after reload', () => {
    expect(pageSessionKey(workflow.origin.path, workflow.key, sessions, [workflow])).toBe(workflow.key);
    expect(panelOnPage(workflow.origin.path, workflow.key, sessions)).toBe(true);
  });

  it('selects the returned page even when another session is now active', () => {
    const saved = { ...sessions, [feedbackLoop.key]: { key: feedbackLoop.key, origin: feedbackLoop.origin } as AssistantSession };
    expect(pageSessionKey(workflow.origin.path, feedbackLoop.key, saved, [workflow])).toBe(workflow.key);
  });

  it('ignores a saved session from a different task or unavailable origin', () => {
    expect(pageSessionKey('/tasks/second', 'investigate:first', {
      'investigate:first': { origin: { path: '/tasks/first' } } as AssistantSession,
    }, [])).toBeUndefined();
  });
});

describe('encoded task paths', () => {
  it('matches a raw saved origin against the percent-encoded router pathname', () => {
    const raw = '/tasks/2026-12-14T07:53:16.680200+00:00-92e0';
    const encoded = `/tasks/${encodeURIComponent('2026-12-14T07:53:16.680200+00:00-92e0')}`;
    const saved = { 'investigate:x': { key: 'investigate:x', origin: { path: raw } } as AssistantSession };
    expect(panelOnPage(encoded, 'investigate:x', saved)).toBe(true);
    expect(pageSessionKey(encoded, 'investigate:x', saved, [])).toBe('investigate:x');
  });
});
