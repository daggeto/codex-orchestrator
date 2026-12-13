import type { ComponentChoiceOption } from './types';

/** What the developer decides for each proposed design system component. */
export type ComponentChoice = 'now' | 'later' | 'drop';
export type ComponentChoices = Record<string, ComponentChoice>;

export const CHOICE_LABELS: Record<ComponentChoice, string> = { now: 'Build now', later: 'List for later', drop: 'Drop' };

/** The first component_choice option on an input request, if any. */
export function componentChoiceOption(options: unknown[]): ComponentChoiceOption | undefined {
  return options.find((value): value is ComponentChoiceOption => {
    if (!value || typeof value !== 'object') return false;
    const item = value as Partial<ComponentChoiceOption>;
    return item.type === 'component_choice' && Array.isArray(item.components) && item.components.length > 0;
  });
}

export function defaultChoices(option: ComponentChoiceOption): ComponentChoices {
  return Object.fromEntries(option.components.map(component => [component.name, component.mark === 'now' ? 'now' : 'later']));
}

/**
 * The block appended to the developer's reply. The workflow reads it as final: it must start with
 * "Component choices:" right after the approval word (see is_approval in workflows/graph.py).
 */
export function formatChoices(option: ComponentChoiceOption, choices: ComponentChoices): string {
  const groups = (['now', 'later', 'drop'] as const).map(choice => {
    const names = option.components.map(component => component.name).filter(name => (choices[name] || 'later') === choice);
    return `- ${CHOICE_LABELS[choice]}: ${names.length ? names.join(', ') : 'none'}`;
  });
  return `Component choices:\n${groups.join('\n')}`;
}
