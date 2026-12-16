import { describe, expect, it } from 'vitest';
import { generalTarget, pageOffers, pageSessionKey, panelOnPage, primaryMode, workspaceChatUnavailableReason } from './navigation';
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

const taskChat = { key: 'chat:task:t', primary: true, origin: { path: '/tasks/t' } } as AssistantMode;
const investigate = { key: 'investigate:t', origin: taskChat.origin, suggestions: [{ label: 'Investigate this failure', open: 'investigate:t' }] } as AssistantMode;

describe('page defaults and action suggestions', () => {
  it.each([[taskChat, investigate], [investigate, taskChat]])('selects primary task chat regardless of registration order', (first, second) => {
    expect(pageSessionKey('/tasks/t', null, {}, [first, second])).toBe(taskChat.key);
  });
  it('keeps the existing last-registration fallback without a primary mode', () => {
    expect(primaryMode('/tasks/t', [investigate, { ...taskChat, primary: false }])?.key).toBe(taskChat.key);
  });
  it('resumes an active Investigate on the task page', () => {
    const saved = { [investigate.key]: { key: investigate.key, origin: investigate.origin } as AssistantSession };
    expect(pageSessionKey('/tasks/t', investigate.key, saved, [taskChat, investigate])).toBe(investigate.key);
  });
  it('deduplicates offers, hides the active target and ignores other pages and text prompts', () => {
    const duplicate = { ...taskChat, suggestions: ['Review the diff', ...investigate.suggestions!] };
    expect(pageOffers('/tasks/t', [investigate, duplicate, { ...investigate, origin: { label: 'Other', path: '/tasks/other' }, suggestions: [{ label: 'Other', open: 'other' }] }], taskChat.key)).toEqual(investigate.suggestions);
    expect(pageOffers('/tasks/t', [investigate, duplicate], investigate.key)).toEqual([]);
  });
});

describe('General sessions opened on other pages', () => {
  const general = { key: 'chat:workspace:w', origin: { label: 'Workspace', path: '/workspaces/w' }, pages: ['/tasks/t:+', '/workflows/build'] } as AssistantSession;
  const saved = { [general.key]: general };
  it.each(['/tasks/t:+', '/tasks/t%3A%2B', '/workflows/build'])('resumes and shows General on %s', path => {
    expect(pageSessionKey(path, general.key, saved, [taskChat, workflow])).toBe(general.key);
    expect(panelOnPage(path, general.key, saved)).toBe(true);
  });
  it('does not leak General into a different task', () => {
    expect(pageSessionKey('/tasks/other', general.key, saved, [])).toBeUndefined();
    expect(panelOnPage('/tasks/other', general.key, saved)).toBe(false);
  });
  it('tolerates legacy sessions without pages and malformed encoding', () => {
    expect(panelOnPage('/tasks/%invalid', 'legacy', { legacy: { origin: { path: '/tasks/%invalid' } } as AssistantSession })).toBe(true);
    expect(panelOnPage('/tasks/t', 'missing', {})).toBe(false);
  });
});

describe('General chat folder resolution', () => {
  const folder = { workspace_id: 'w', status: 'active', available: true } as import('../types').WorkspaceRecord;
  const orch = { workspace: { ...folder, workspace_id: 'orch' }, loading: false };
  it('uses the page folder ahead of Orch Main', () => {
    expect(generalTarget({ ...taskChat, folder }, orch)).toEqual({ key: 'chat:workspace:w' });
  });
  it('waits for the page folder without falling back', () => {
    expect(generalTarget({ ...taskChat, folder: null }, orch)).toEqual({ reason: 'Loading this checkout…' });
  });
  it.each([{ ...folder, status: 'archived' }, { ...folder, available: false }])('disables unavailable page checkouts', unavailable => {
    expect(generalTarget({ ...taskChat, folder: unavailable }, orch)).toEqual({ reason: "This checkout isn't active, so General chat can't work here." });
  });
  it('reports a settled missing task checkout instead of loading or Orch fallback', () => {
    expect(generalTarget({ ...taskChat, folder: null, folderError: workspaceChatUnavailableReason(undefined, false) }, orch)).toEqual({ reason: "This task's checkout is unavailable." });
    expect(generalTarget({ ...investigate, folder: null, folderError: workspaceChatUnavailableReason(undefined, false) }, orch)).toEqual({ reason: "This task's checkout is unavailable." });
  });
  it('accepts a legacy active folder without an available flag', () => {
    expect(generalTarget({ ...taskChat, folder: { ...folder, available: undefined } }, orch)).toEqual({ key: 'chat:workspace:w' });
  });
  it('uses Orch Main for builders and unregistered pages', () => {
    expect(generalTarget(workflow, orch)).toEqual({ key: 'chat:workspace:orch' });
    expect(generalTarget(undefined, orch)).toEqual({ key: 'chat:workspace:orch' });
  });
  it('explains Orch Main loading, resolution failures and missing workspaces', () => {
    expect(generalTarget(undefined, { loading: true })).toEqual({ reason: 'Finding the Orch checkout…' });
    expect(generalTarget(workflow, { loading: false, error: 'Target missing' })).toEqual({ reason: 'Target missing' });
    expect(generalTarget(undefined, { loading: false, workspace: null })).toEqual({ reason: 'The Orch Main checkout is unavailable.' });
  });
});

describe('task chat checkout availability', () => {
  const workspace = { workspace_id: 'w', status: 'active' } as import('../types').WorkspaceRecord;
  it('waits only while the checkout lookup is loading', () => {
    expect(workspaceChatUnavailableReason(undefined, true)).toBe('Loading this checkout…');
    expect(workspaceChatUnavailableReason(undefined, false)).toBe("This task's checkout is unavailable.");
  });
  it.each(['archived', 'archiving', 'inactive'])('blocks turns for a %s checkout', status => {
    expect(workspaceChatUnavailableReason({ ...workspace, status }, false)).toBe("This task's checkout is unavailable.");
  });
  it('blocks unavailable paths and allows an active checkout again after refresh', () => {
    expect(workspaceChatUnavailableReason({ ...workspace, available: false }, false)).toBe("This task's checkout is unavailable.");
    expect(workspaceChatUnavailableReason(workspace, false)).toBeUndefined();
    expect(workspaceChatUnavailableReason({ ...workspace, available: true }, false)).toBeUndefined();
  });
});
