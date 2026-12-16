import { useLocation } from 'react-router';
import type { BuilderProposal } from '../types';
import type { ReactNode } from 'react';
import { builderAgent } from './agents';
import { useAssistantMode } from './useAssistantMode';
export function useBuilderMode({ kind, name, draft, onApply, renderPreview, suggestions, beforeClear, onClear }: {
  kind: 'workflow' | 'profile'; name?: string; draft: unknown; onApply: (p: BuilderProposal) => void | Promise<void>; renderPreview: (p: BuilderProposal) => ReactNode; suggestions: string[]; beforeClear?: () => boolean; onClear?: () => void;
}) {
  const location = useLocation();
  return useAssistantMode({ primary: true, key: `${kind}:${name || 'new'}`, title: kind === 'workflow' ? 'Workflow builder' : 'Profile builder', origin: { label: kind === 'workflow' ? 'Workflow builder' : 'Profile builder', path: location.pathname }, context: [{ id: 'draft', label: `${kind === 'workflow' ? 'Workflow' : 'Profile'} draft · ${name || 'new'}` }], agent: builderAgent(kind, draft, name), pageActions: { 'apply-proposal': onApply }, renderPreview, suggestions, beforeClear, onClear, placeholder: kind === 'workflow' ? 'e.g. Plan, implement, then review with a security pass' : 'e.g. A careful reviewer for our Python API that blocks on missing tests' });
}
