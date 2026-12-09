import type { ReactNode, Ref } from 'react';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from './primitives/collapsible';
export function Disclosure({ title, children, defaultOpen = false, className = '', open, onOpenChange, contentRef }: { title: ReactNode; children: ReactNode; defaultOpen?: boolean; className?: string; open?: boolean; onOpenChange?: (open: boolean) => void; contentRef?: Ref<HTMLDivElement> }) {
  return <Collapsible defaultOpen={defaultOpen} open={open} onOpenChange={onOpenChange} className={`disclosure ${className}`}>
    <CollapsibleTrigger className="disclosure-trigger">{title}</CollapsibleTrigger>
    <CollapsibleContent keepMounted><div ref={contentRef} tabIndex={-1}>{children}</div></CollapsibleContent>
  </Collapsible>;
}
