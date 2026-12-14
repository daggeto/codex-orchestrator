import { describe, expect, it } from 'vitest';
import { fixedWorkflowProposal } from './fixedWorkflowProposal';
import type { BuilderProposal, GraphDefinition } from './types';

const current: GraphDefinition = {
  name: 'small-change', description: 'Current description', max_iterations: 40,
  entry: 'review', prepare_worktree: false, settings: { format: 1, template: 'small-change', publication_policy: 'none' },
  nodes: [{ id: 'review', kind: 'step', step: 'review', label: 'Combined Review', profile: 'reviewer',
    instructions: '', allowed_statuses: [], outputs: [], config: { args: { role: 'reviewer' } }, position: { x: 40, y: 40 } }],
  edges: [],
};
function proposal(): BuilderProposal {
  return { workflow: structuredClone(current), profiles: [] };
}

describe('fixed workflow assistant application', () => {
  it('applies description, limit and positions while keeping the owned definition', () => {
    const next = proposal();
    next.workflow!.description = 'Clearer description';
    next.workflow!.max_iterations = 55;
    next.workflow!.nodes[0].position = { x: 80, y: 120 };
    const result = fixedWorkflowProposal(current, next);
    expect(result.description).toBe('Clearer description');
    expect(result.max_iterations).toBe(55);
    expect(result.nodes[0].position).toEqual({ x: 80, y: 120 });
    expect(result.settings).toBe(current.settings);
    expect(result.nodes[0].config).toBe(current.nodes[0].config);
    expect(current.nodes[0].position).toEqual({ x: 40, y: 40 });
  });

  it.each(['kind', 'config', 'label', 'profile', 'entry', 'edges', 'settings', 'profiles', 'extra', 'missing'])('rejects %s changes without mutating the draft', change => {
    const next = proposal();
    const graph = next.workflow!;
    if (change === 'kind') graph.nodes[0].kind = 'agent';
    if (change === 'config') graph.nodes[0].config = {};
    if (change === 'label') graph.nodes[0].label = 'Changed';
    if (change === 'profile') graph.nodes[0].profile = 'new-profile';
    if (change === 'entry') graph.entry = 'other';
    if (change === 'edges') graph.edges = [{ id: 'new', from: 'review', to: 'review', relation: 'handoff', condition: '*', note: '' }];
    if (change === 'settings') graph.settings = {};
    if (change === 'profiles') next.profiles = [{ name: 'new-profile' } as NonNullable<BuilderProposal['profiles']>[number]];
    if (change === 'extra') graph.nodes.push({ ...graph.nodes[0], id: 'extra' });
    if (change === 'missing') graph.nodes = [];
    const before = structuredClone(current);
    expect(() => fixedWorkflowProposal(current, next)).toThrow('fixed steps and settings');
    expect(current).toEqual(before);
  });

  it('rejects an old card whose fixed structure differs from the current workflow', () => {
    const old = proposal();
    const reloaded = structuredClone(current);
    reloaded.nodes[0].config = { args: { role: 'reviewer', strict_decision: true } };
    expect(() => fixedWorkflowProposal(reloaded, old)).toThrow('fixed steps and settings');
  });

  it('accepts equivalent configuration regardless of JSON key order', () => {
    const next = proposal();
    next.workflow!.settings = { publication_policy: 'none', template: 'small-change', format: 1 };
    expect(fixedWorkflowProposal(current, next).settings).toBe(current.settings);
  });
});
