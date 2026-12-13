import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { WorkspaceDesignSystem } from './WorkspaceDesignSystem';
import { designSystemFileUrl } from '../designSystem';
import type { DesignSystemResponse } from '../types';

const response: DesignSystemResponse = {
  available: true, files_available: true, tasks: [], preview: null,
  design_system: {
    title: 'System', path: 'design-system', manifest: null, last_change: null,
    summary: { text: '', principles: [] }, docs: [], components: [], tokens: {},
    counts: { colors: 0, type: 0, components: 0, docs: 0 },
  },
};

function markup(kind: string, data?: DesignSystemResponse) {
  return renderToStaticMarkup(<MemoryRouter><WorkspaceDesignSystem kind={kind} repositoryId="r" workspaceId="w" response={data} /></MemoryRouter>);
}

describe('workspace design system action', () => {
  it('links to the worktree design system', () => {
    const html = markup('worktree', response);
    expect(html).toContain('Preview design system</a>');
    expect(html).toContain('href="/repositories/r/design-system?workspace=w"');
    expect(html).toContain('<h2>Design system</h2>');
  });

  it('links main to the repository default design system', () => {
    const html = markup('main', response);
    expect(html).toContain('Preview design system</a>');
    expect(html).toContain('href="/repositories/r/design-system"');
    expect(html).not.toContain('?workspace=');
    expect(html).toContain('<h2>Design system</h2>');
  });

  it.each(['main', 'worktree'])('renders no section or separator for unavailable, absent or loading %s systems', kind => {
    expect(markup(kind, { ...response, available: false })).toBe('');
    expect(markup(kind, { ...response, files_available: false })).toBe('');
    expect(markup(kind, { ...response, design_system: null })).toBe('');
    expect(markup(kind)).toBe('');
  });

  it('encodes identifiers and file segments while preserving relative URL structure', () => {
    expect(designSystemFileUrl('repo /', 'wt?', 'project/components/A & B/preview.html'))
      .toBe('/api/repositories/repo%20%2F/design-system/workspaces/wt%3F/files/project/components/A%20%26%20B/preview.html');
    const preview = new URL(designSystemFileUrl('r', 'w', 'project/components/Button/preview.html'), 'https://example.test');
    expect(new URL('../bundle.css', preview).pathname).toBe('/api/repositories/r/design-system/workspaces/w/files/project/components/bundle.css');
    expect(new URL('../../../css/tokens.css', preview).pathname).toBe('/api/repositories/r/design-system/workspaces/w/files/css/tokens.css');
  });
});
