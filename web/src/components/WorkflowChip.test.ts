import { describe, expect, it } from 'vitest';
import { GROUP_ORDER, workflowGroups } from './WorkflowChip';
import type { WorkflowDefinition } from '../types';

function workflow(name: string, group = '', description = ''): WorkflowDefinition {
  return { name, group, description, required_roles: [], steps: [], publication_policy: 'none' };
}

describe('workflowGroups', () => {
  it('drops every internal workflow', () => {
    expect(workflowGroups([{ ...workflow('feedback-analysis'), internal: true },
      { ...workflow('private', 'Build'), internal: true }, workflow('public')], '')).toEqual([
      { label: 'Other', items: [workflow('public')] },
    ]);
  });
  it('orders known groups, custom groups in first-seen order, then Other', () => {
    const items = [workflow('ungrouped'), workflow('z', 'Custom Z'), workflow('a', 'Custom A'),
      ...[...GROUP_ORDER].reverse().map(label => workflow(label, label)), workflow('second', 'Build')];
    const groups = workflowGroups(items, '');
    expect(groups.map(group => group.label)).toEqual([...GROUP_ORDER, 'Custom Z', 'Custom A', 'Other']);
    expect(groups[0].items.map(item => item.name)).toEqual(['Build', 'second']);
    expect(groups.at(-1)?.items).toEqual([items[0]]);
  });
  it('matches names and descriptions case-insensitively and trims the query', () => {
    const items = [workflow('bugfix', 'Build', 'Repair a failure'), workflow('research', 'Explore and plan', 'Investigate BUG reports')];
    expect(workflowGroups(items, ' BUG ').flatMap(group => group.items)).toEqual(items);
    expect(workflowGroups(items, 'REPAIR').flatMap(group => group.items)).toEqual([items[0]]);
  });
  it('restores every group when the filter is cleared', () => {
    const items = [workflow('bugfix', 'Build'), workflow('custom')];
    expect(workflowGroups(items, 'bug')).toHaveLength(1);
    expect(workflowGroups(items, '')).toEqual([{ label: 'Build', items: [items[0]] }, { label: 'Other', items: [items[1]] }]);
  });
  it('returns no groups when nothing matches', () => {
    expect(workflowGroups([workflow('feature', 'Build')], 'missing')).toEqual([]);
  });
});
