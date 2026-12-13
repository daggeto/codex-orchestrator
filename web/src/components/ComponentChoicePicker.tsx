import { CHOICE_LABELS } from '../componentChoices';
import type { ComponentChoice, ComponentChoices } from '../componentChoices';
import type { ComponentChoiceOption } from '../types';
import { NativeSelect } from './ui/primitives/native-select';

/** Lets the developer move proposed design system components between build now, list for later and drop. */
export function ComponentChoicePicker({ option, choices, onChange, disabled = false }: {
  option: ComponentChoiceOption; choices: ComponentChoices; onChange: (name: string, choice: ComponentChoice) => void; disabled?: boolean;
}) {
  const count = (choice: ComponentChoice) => option.components.filter(component => (choices[component.name] || 'later') === choice).length;
  return <section className="component-choices" aria-labelledby="component-choices-heading">
    <h3 id="component-choices-heading">Components</h3>
    <p className="muted">Only components you build now get a guideline and preview in this run. Listed ones go into the inventory and get written by an update task when a feature needs them.</p>
    <p className="component-choices-counts" aria-live="polite">{count('now')} build now · {count('later')} for later · {count('drop')} dropped</p>
    <ul>
      {option.components.map((component, index) => <li key={component.name} className="component-choice">
        <div className="component-choice-text">
          <span><strong>{component.name}</strong>{index === 0 && component.mark === 'now' && <small> (reference)</small>}</span>
          <span className="muted">{component.summary}</span>
        </div>
        <NativeSelect size="sm" aria-label={`${component.name}: choice`} disabled={disabled}
          value={choices[component.name] || 'later'} onChange={event => onChange(component.name, event.target.value as ComponentChoice)}>
          {(['now', 'later', 'drop'] as const).map(choice => <option key={choice} value={choice}>{CHOICE_LABELS[choice]}</option>)}
        </NativeSelect>
      </li>)}
    </ul>
  </section>;
}
