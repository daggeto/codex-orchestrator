import type { BuilderProposal, GraphDefinition } from './types';

// Object key order in provider JSON does not change the fixed definition.
function canonical(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') return Object.fromEntries(
    Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, canonical(item)]));
  return value;
}
function structure(definition: GraphDefinition) {
  const { description: _description, max_iterations: _limit, nodes, ...fixed } = definition;
  return canonical({ ...fixed, nodes: nodes.map(({ position: _position, ...node }) => node) });
}

/** Validate before any profile creation or draft mutation, including saved cards. */
export function fixedWorkflowProposal(current: GraphDefinition, proposal: BuilderProposal, layout: GraphDefinition = current): GraphDefinition {
  const next = proposal.workflow;
  if (proposal.profiles?.length || !next || !Array.isArray(next.nodes)
      || JSON.stringify(structure(current)) !== JSON.stringify(structure(next))) {
    throw new Error('This workflow has fixed steps and settings. The assistant can change only its description, step limit and card positions.');
  }
  if (typeof next.description !== 'string' || !Number.isInteger(next.max_iterations)
      || next.max_iterations < 1 || next.max_iterations > 500
      || next.nodes.some(node => node.position && (typeof node.position !== 'object' || Array.isArray(node.position)
        || Object.entries(node.position).some(([key, value]) => !['x', 'y'].includes(key) || typeof value !== 'number' || !Number.isFinite(value))))) {
    throw new Error('The proposed description, step limit or card positions are invalid.');
  }
  return { ...current, description: next.description, max_iterations: next.max_iterations,
    nodes: current.nodes.map((node, index) => ({ ...node, position: {
      ...(layout.nodes.find(item => item.id === node.id)?.position ?? node.position),
      ...next.nodes[index].position,
    } })) };
}
