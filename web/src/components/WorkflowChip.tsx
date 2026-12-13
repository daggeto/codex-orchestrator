import { useRef, useState, type Ref, type ComponentProps } from 'react';
import { flushSync } from 'react-dom';
import { ChevronDown } from 'lucide-react';
import type { WorkflowDefinition } from '../types';
import { Button } from './ui/Button';
import { Combobox, ComboboxTrigger, ComboboxInput, ComboboxContent, ComboboxList, ComboboxGroup, ComboboxGroupLabel, ComboboxCollection, ComboboxItem, ComboboxSeparator } from './ui/primitives/combobox';

export const GROUP_ORDER = ['Build', 'Review and ship', 'Explore and plan', 'Design', 'Feedback'] as const;

export function workflowGroups(workflows: WorkflowDefinition[], query: string): { label: string; items: WorkflowDefinition[] }[] {
  const search = query.trim().toLowerCase();
  const buckets = new Map<string, WorkflowDefinition[]>();
  for (const workflow of workflows) {
    if (workflow.internal || !(workflow.name.toLowerCase().includes(search) || workflow.description.toLowerCase().includes(search))) continue;
    const label = workflow.group || 'Other';
    if (!buckets.has(label)) buckets.set(label, []);
    buckets.get(label)!.push(workflow);
  }
  const labels = [...GROUP_ORDER, ...[...buckets.keys()].filter(label => label !== 'Other' && !GROUP_ORDER.some(group => group === label)), 'Other'];
  return labels.filter(label => buckets.has(label)).map(label => ({ label, items: buckets.get(label)! }));
}

const AGENT = { value: '__agent__', label: 'Single agent' };
const RETRY = { value: '__retry__', label: 'Retry' };
type Item = WorkflowDefinition | typeof AGENT;
function isWorkflow(item: Item): item is WorkflowDefinition { return 'name' in item; }
function itemKey(item: Item) { return isWorkflow(item) ? item.name : item.value; }
function description(item: WorkflowDefinition) {
  return `${item.description}${item.required_roles.length ? ` · Team: ${item.required_roles.join(', ')}` : ''}`;
}

export function WorkflowChip({ workflows = [], loading, error, onRetry, kind, workflow, onSelectWorkflow, onSelectAgent, triggerRef, disabled }: {
  workflows?: WorkflowDefinition[]; loading: boolean; error: string; onRetry: () => void;
  kind: string; workflow: string; onSelectWorkflow: (name: string) => void; onSelectAgent: () => void;
  triggerRef?: Ref<HTMLButtonElement>; disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [highlighted, setHighlighted] = useState<WorkflowDefinition | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const groups = workflowGroups(workflows, query);
  const items = [...(error ? [{ label: '', items: [RETRY] }] : []), ...groups, { label: '', items: [AGENT] }];
  const selected = kind === 'agent' ? AGENT : workflows.find(item => item.name === workflow && !item.internal) ?? null;
  const danger = Boolean(error && kind === 'workflow');
  const value = danger ? 'Workflows unavailable · Retry' : kind === 'agent' ? 'Single agent' : loading ? 'Loading…' : workflow;

  function moveToEdge(event: Parameters<NonNullable<ComponentProps<typeof ComboboxInput>['onKeyDown']>>[0]) {
    if (!open || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || (event.key !== 'Home' && event.key !== 'End')) return;
    event.preventDefault();
    event.preventBaseUIHandler();
    // Base UI 1.6 uses Home/End for the text caret. Navigate its list with
    // ordinary arrow events so its highlight and aria-activedescendant agree.
    const options = listRef.current?.querySelectorAll<HTMLElement>('[role="option"]');
    if (!options?.length) return;
    const target = event.key === 'Home' ? (options[error ? 1 : 0] ?? options[0]) : options[options.length - 1];
    const key = event.key === 'Home' ? 'ArrowUp' : 'ArrowDown';
    for (let count = 0; count <= options.length && !target.hasAttribute('data-highlighted'); count++) {
      flushSync(() => inputRef.current?.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })));
    }
  }

  return <Combobox<Item> items={items} filter={null} value={selected} open={open}
    inputValue={query} onInputValueChange={setQuery} disabled={disabled}
    itemToStringLabel={item => isWorkflow(item) ? item.name : item.label}
    isItemEqualToValue={(item, current) => itemKey(item) === itemKey(current)}
    onOpenChange={next => { setOpen(next); setHighlighted(null); if (next) setQuery(''); }}
    onItemHighlighted={item => setHighlighted(item && isWorkflow(item) ? item : null)}
    onValueChange={item => {
      if (!item) return;
      if (isWorkflow(item)) onSelectWorkflow(item.name);
      else if (item.value === RETRY.value) onRetry();
      else onSelectAgent();
      setOpen(false);
    }}>
    <ComboboxTrigger ref={triggerRef} aria-label={`Workflow: ${value}`}
      render={<Button variant="ghost" size="sm" className={`chip ${danger ? 'is-danger' : ''}`} />}>
      {kind === 'workflow' && <span className="chip-leading">using</span>}<span>{value}</span><ChevronDown aria-hidden="true" />
    </ComboboxTrigger>
    <ComboboxContent className="shell-menu-popup workflow-picker-popup" initialFocus={inputRef} finalFocus>
      <div className="workflow-picker-input"><ComboboxInput ref={inputRef} aria-label="Filter workflows" placeholder="Filter workflows" onKeyDown={moveToEdge} /></div>
      <ComboboxList ref={listRef} className="workflow-picker-list">
        {error && <ComboboxGroup items={[RETRY]}><ComboboxCollection>{() => <ComboboxItem key={RETRY.value} value={RETRY} className="shell-menu-item is-danger">Retry</ComboboxItem>}</ComboboxCollection></ComboboxGroup>}
        {loading && <div className="workflow-picker-empty">Loading workflows…</div>}
        {groups.map(group => <ComboboxGroup key={group.label} items={group.items}>
          <ComboboxGroupLabel className="shell-menu-label">{group.label}</ComboboxGroupLabel>
          <ComboboxCollection>{(item: WorkflowDefinition) => <ComboboxItem key={item.name} value={item} className="shell-menu-item" title={description(item)}>
            <span className="workflow-picker-name">{item.name}</span><span className="workflow-picker-description">{description(item)}</span>
          </ComboboxItem>}</ComboboxCollection>
        </ComboboxGroup>)}
        {!loading && groups.length === 0 && <div className="workflow-picker-empty">No matching workflows</div>}
        <ComboboxGroup items={[AGENT]} className="workflow-picker-footer">
          <ComboboxSeparator className="shell-menu-separator" />
          <ComboboxCollection>{() => <ComboboxItem key={AGENT.value} value={AGENT} className="shell-menu-item">Single agent</ComboboxItem>}</ComboboxCollection>
        </ComboboxGroup>
      </ComboboxList>
      <p className="workflow-picker-detail" aria-hidden="true" hidden={!highlighted}>{highlighted ? description(highlighted) : ''}</p>
    </ComboboxContent>
  </Combobox>;
}
