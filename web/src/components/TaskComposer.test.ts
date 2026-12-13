import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Menu } from '@base-ui/react/menu';
import { buildTaskPayload, TaskComposer } from './TaskComposer';
import { Chat } from './Chat';
import { Chip } from './ui/Chip';
import { WorkflowChip } from './WorkflowChip';
import type { WorkspaceRecord } from '../types';

const harness = vi.hoisted(() => ({ slots: [] as unknown[], cursor: 0 }));
vi.mock('react', async importOriginal => ({
  ...await importOriginal<typeof import('react')>(),
  useEffect: () => {}, useId: () => 'composer',
  useState: (initial: unknown) => {
    const index = harness.cursor++;
    if (!(index in harness.slots)) harness.slots[index] = typeof initial === 'function' ? initial() : initial;
    return [harness.slots[index], (value: unknown) => { harness.slots[index] = value; }];
  },
  useRef: (initial: unknown) => ({ current: initial }),
}));
vi.mock('react-router', () => ({ useNavigate: () => vi.fn(), Link: () => null }));
vi.mock('../navigation', () => ({ useNavigation: () => ({ data: { repositories: [{ repository_id: 'repo', name: 'Repo' }] } }) }));
vi.mock('../useOperation', () => ({ useOperation: () => ({ unresolved: false, durable: true }) }));
vi.mock('../useResource', () => ({ useResource: (path: string) => ({ data: path === '/api/workflows' ? { workflows: [
  { name: 'small-change', publication_policy: 'none', required_roles: [] },
  { name: 'feature', publication_policy: 'optional', required_roles: [] },
] } : undefined, error: '', loading: false }) }));

const workspace: WorkspaceRecord = { workspace_id: 'workspace', repository_id: 'repo', kind: 'worktree', path: '/repo', branch: 'feature', status: 'active' };
const defaults = { workspace, prompt: 'Make a change', attachments: { attachment_ids: [] as string[] }, kind: 'workflow', workflow: 'small-change',
  publish: false, designFile: '', role: '', model: 'gpt-6.1-sol', effort: 'medium', recipe: '', isolation: 'auto', branchChoice: false,
  branch: '', existingCheckout: false, branchIsRemote: false };

describe('task payload', () => {
  it('keeps untouched worktree defaults and omits a base branch', () => {
    expect(buildTaskPayload(defaults)).toEqual({ workspace_id: 'workspace', prompt: 'Make a change', kind: 'workflow', isolation: 'auto',
      settings: { workflow: 'small-change', variables: { create_mr: false } }, attachment_ids: [] });
  });
  it.each([false, true])('respects optional publication %s', publish => {
    expect(buildTaskPayload({ ...defaults, workflow: 'feature', publicationPolicy: 'optional', publish }).settings.variables).toEqual({ create_mr: publish });
  });
  it('ignores a stale publication selection for a non-publishing workflow', () => {
    expect(buildTaskPayload({ ...defaults, publicationPolicy: 'none', publish: true }).settings.variables).toEqual({ create_mr: false });
  });
  it('enables required publication and preserves design input', () => {
    expect(buildTaskPayload({ ...defaults, publicationPolicy: 'required', designFile: '/design' }).settings.variables).toEqual({ create_mr: true, design_file: '/design' });
  });
  it('preserves attachment-only request identities', () => {
    expect(buildTaskPayload({ ...defaults, prompt: '', attachments: { draft_id: 'draft', attachment_ids: ['image'] } })).toMatchObject({ prompt: '', draft_id: 'draft', attachment_ids: ['image'] });
  });
  it('uses origin for remote base branches and forces isolation', () => {
    expect(buildTaskPayload({ ...defaults, branchChoice: true, branch: 'feature', branchIsRemote: true })).toMatchObject({ isolation: 'always', settings: { base_branch: 'origin/feature', checkout: 'new' } });
  });
  it('preserves existing checkout and PR presets', () => {
    expect(buildTaskPayload({ ...defaults, branchChoice: true, branch: 'feature', existingCheckout: true,
      preset: { branch: 'feature', githubPr: { number: 12, brief: true } } })).toMatchObject({ settings: { base_branch: 'feature', checkout: 'existing', github_pr: { number: 12, brief: true } } });
  });
  it('keeps single-agent settings separate from workflow settings', () => {
    expect(buildTaskPayload({ ...defaults, kind: 'agent', role: 'reviewer', recipe: 'review' }).settings).toEqual({ role: 'reviewer', model: 'gpt-6.1-sol', effort: 'medium', recipe: 'review' });
  });
});

type Element = ReactElement<Record<string, any>>;
function elements(node: ReactNode): Element[] {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!isValidElement<Record<string, any>>(node)) return [];
  return [node, ...elements(node.props.children)];
}
function render() { harness.cursor = 0; return TaskComposer({ workspace: { ...workspace, kind: 'main' } }); }
function chips() {
  const chat = elements(render()).find(element => element.type === Chat)!;
  return elements(chat.props.afterPrompt).filter(element => element.type === Chip || element.type === WorkflowChip);
}
beforeEach(() => { harness.slots = []; harness.cursor = 0; });
it('switches to single agent through the workflow chip', () => {
  chips().find(element => element.type === WorkflowChip)!.props.onSelectAgent();
  expect(chips().find(element => element.type === WorkflowChip)!.props.kind).toBe('agent');
  expect(chips().some(element => element.props.name === 'Role')).toBe(true);
});
it('selects a workflow after single-agent mode', () => {
  chips().find(element => element.type === WorkflowChip)!.props.onSelectAgent();
  chips().find(element => element.type === WorkflowChip)!.props.onSelectWorkflow('feature');
  expect(chips().find(element => element.type === WorkflowChip)!.props).toMatchObject({ workflow: 'feature', kind: 'workflow' });
});
it('changes checkout isolation with a chip item', () => {
  const checkout = chips().find(element => element.props.name === 'Checkout')!;
  elements(checkout.props.children).find(element => element.props.children === 'Use main')!.props.onClick();
  expect(chips().find(element => element.props.name === 'Checkout')!.props.value).toBe('Repo › Use main');
});
