import { describe, expect, it, vi } from 'vitest';
import { pruneTabs } from './terminalTabs';
import type { TerminalState, TerminalTab } from './terminalTabs';
import { isPermanentTerminalError } from './WorktreeTerminal';

// These helper tests do not create an xterm view or require browser globals.
vi.mock('@xterm/xterm', () => ({ Terminal: vi.fn() }));
vi.mock('@xterm/addon-fit', () => ({ FitAddon: vi.fn() }));
vi.mock('@xterm/addon-web-links', () => ({ WebLinksAddon: vi.fn() }));

const now = 120_000;
const tab = (id: string, workspaceId = id, createdAt = 0): TerminalTab => ({ id, workspaceId, title: id, createdAt });
const state = (tabs: TerminalTab[], closed: TerminalTab[] = []): TerminalState => ({
  tabs, closed, activeId: tabs[0]?.id ?? null, open: tabs.length > 0, width: 560,
});

describe('pruneTabs', () => {
  it('removes archived or missing workspaces from open and closed tabs', () => {
    const active = tab('active');
    const closed = tab('closed', 'active');
    const result = pruneTabs(state([tab('archived'), active], [tab('missing'), closed]), new Set(['active']), now);
    expect(result.tabs).toEqual([active]);
    expect(result.closed).toEqual([closed]);
    expect(result.activeId).toBe(active.id);
    expect(result.open).toBe(true);
  });

  it('preserves new tabs and closed tabs through the navigation grace period', () => {
    const previous = state([tab('new', 'new', now - 60_000)], [tab('closed', 'new', now - 59_999)]);
    expect(pruneTabs(previous, new Set(), now)).toBe(previous);
    expect(pruneTabs(previous, new Set(), now + 60_001)).toEqual({ ...previous, tabs: [], closed: [], activeId: null, open: false });
  });

  it('keeps the selected surviving tab and panel width when other tabs are removed', () => {
    const previous = { ...state([tab('first'), tab('selected'), tab('missing')]), activeId: 'selected', width: 720 };
    const result = pruneTabs(previous, new Set(['first', 'selected']), now);
    expect(result.activeId).toBe('selected');
    expect(result.width).toBe(720);
  });

  it('closes the panel and clears the active id when no tabs remain', () => {
    expect(pruneTabs(state([tab('missing')]), new Set(), now))
      .toEqual({ tabs: [], closed: [], activeId: null, open: false, width: 560 });
  });

  it('does not open a hidden panel when its active tab is removed', () => {
    const previous = { ...state([tab('missing'), tab('active')]), open: false };
    const result = pruneTabs(previous, new Set(['active']), now);
    expect(result.activeId).toBe('active');
    expect(result.open).toBe(false);
  });

  it('returns the original state when all workspaces still exist', () => {
    const previous = state([tab('active')], [tab('closed', 'active')]);
    expect(pruneTabs(previous, new Set(['active']), now)).toBe(previous);
  });
});

describe('isPermanentTerminalError', () => {
  it.each(['The workspace is archived', 'Workspace not found', 'The checkout is not a registered Git worktree'])
    ('recognizes %s', message => { expect(isPermanentTerminalError(message)).toBe(true); });

  it('allows retrying temporary errors', () => {
    expect(isPermanentTerminalError('Too many terminal sessions')).toBe(false);
  });
});
