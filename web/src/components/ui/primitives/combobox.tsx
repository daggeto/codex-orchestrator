import { Combobox as ComboboxPrimitive } from '@base-ui/react/combobox';
import { CheckIcon } from 'lucide-react';
import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

const Combobox = ComboboxPrimitive.Root;
const ComboboxCollection = ComboboxPrimitive.Collection;

function ComboboxTrigger(props: ComponentProps<typeof ComboboxPrimitive.Trigger>) {
  return <ComboboxPrimitive.Trigger data-slot="combobox-trigger" {...props} />;
}
function ComboboxInput({ className, ...props }: ComponentProps<typeof ComboboxPrimitive.Input>) {
  return <ComboboxPrimitive.Input data-slot="combobox-input" className={state => cn('cn-input w-full min-w-0 outline-none', typeof className === 'function' ? className(state) : className)} {...props} />;
}
function ComboboxContent({ className, ...props }: ComponentProps<typeof ComboboxPrimitive.Popup>) {
  return <ComboboxPrimitive.Portal>
    <ComboboxPrimitive.Positioner side="bottom" align="start" sideOffset={4} collisionPadding={8} className="shell-menu-positioner">
      <ComboboxPrimitive.Popup data-slot="combobox-content" className={state => cn(typeof className === 'function' ? className(state) : className)} {...props} />
    </ComboboxPrimitive.Positioner>
  </ComboboxPrimitive.Portal>;
}
function ComboboxList(props: ComponentProps<typeof ComboboxPrimitive.List>) {
  return <ComboboxPrimitive.List data-slot="combobox-list" {...props} />;
}
function ComboboxGroup(props: ComponentProps<typeof ComboboxPrimitive.Group>) {
  return <ComboboxPrimitive.Group data-slot="combobox-group" {...props} />;
}
function ComboboxGroupLabel({ className, ...props }: ComponentProps<typeof ComboboxPrimitive.GroupLabel>) {
  return <ComboboxPrimitive.GroupLabel data-slot="combobox-label" className={state => cn('cn-combobox-label', typeof className === 'function' ? className(state) : className)} {...props} />;
}
function ComboboxItem({ className, children, ...props }: ComponentProps<typeof ComboboxPrimitive.Item>) {
  return <ComboboxPrimitive.Item data-slot="combobox-item" className={state => cn('cn-combobox-item', typeof className === 'function' ? className(state) : className)} {...props}>
    {children}<ComboboxPrimitive.ItemIndicator className="cn-combobox-item-indicator"><CheckIcon aria-hidden="true" /></ComboboxPrimitive.ItemIndicator>
  </ComboboxPrimitive.Item>;
}
function ComboboxSeparator({ className, ...props }: ComponentProps<typeof ComboboxPrimitive.Separator>) {
  return <ComboboxPrimitive.Separator data-slot="combobox-separator" className={state => cn('cn-combobox-separator', typeof className === 'function' ? className(state) : className)} {...props} />;
}

export { Combobox, ComboboxTrigger, ComboboxInput, ComboboxContent, ComboboxList, ComboboxGroup, ComboboxGroupLabel, ComboboxCollection, ComboboxItem, ComboboxSeparator };
