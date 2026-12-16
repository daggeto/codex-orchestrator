import { useLocation } from 'react-router';
import { get, send } from '../api';
import type { DevSetupListing, DevSetupSaveResult, WorkspaceRecord } from '../types';
import type { ModeSuggestion } from './types';
import { devSetupAgent } from './agents';
import { useAssistantMode } from './useAssistantMode';
export function devSetupOffers(workspaceId: string, state: string): ModeSuggestion[] {
  const key = `dev-setup:${workspaceId}`;
  return ['missing', 'invalid'].includes(state)
    ? [{ label: 'Set up Docker', open: key, prompt: state === 'missing' ? 'Prepare a Docker dev setup for this checkout.' : 'Review my Docker setup and propose improvements.', include: ['workspace'], icon: 'docker' }]
    : state === 'failed' ? [{ label: 'Ask the agent to fix', open: key, prompt: 'Read the failed instance log and propose the smallest Docker setup fix.', include: ['workspace', 'log'], icon: 'fix' }]
      : state !== 'loading' ? [{ label: 'Docker setup', open: key, include: ['workspace'], icon: 'docker' }] : [];
}
export function useDevSetupMode({ workspace, state, logPath, disabled, onApplied, openEditor }: {
  workspace: WorkspaceRecord; state: string; logPath?: string; disabled: boolean; onApplied: () => void; openEditor: () => void;
}) {
  const location = useLocation();
  const key = `dev-setup:${workspace.workspace_id}`;
  const offers = devSetupOffers(workspace.workspace_id, state);
  useAssistantMode(!disabled && workspace.status === 'active' && workspace.available !== false ? {
    key, title: 'Docker setup', origin: { label: 'Docker setup', path: location.pathname }, folder: workspace,
    context: [{ id: 'workspace', label: `Branch ${workspace.branch}`, prefix: 'Branch', value: workspace.branch, mono: true, title: workspace.path }, ...(state === 'failed' ? [{ id: 'log', label: 'Last instance log', title: logPath }] : [])],
    agent: devSetupAgent(workspace.workspace_id), agentLabel: 'Infrastructure agent', openEditor,
    suggestions: [...offers, 'Prepare a Docker dev setup for this checkout.', 'Review my Docker setup and propose improvements.'],
    placeholder: 'Describe your stack, services or what is failing…',
    footnote: 'The agent proposes files for .orch/dev. Nothing is written until you apply.',
    pageActions: { 'apply-dev-setup': async proposal => {
      if (proposal.problems.length) throw new Error('Ask the agent to correct the proposal problems before applying.');
      const base = `/api/workspaces/${encodeURIComponent(workspace.workspace_id)}/dev-setup`;
      const current = await get<DevSetupListing>(base);
      if (proposal.files.some(file => current.files.some(existing => existing.path === file.path)) && !window.confirm('Overwrite the existing Docker setup files in this checkout?')) return false;
      const result = await send<DevSetupSaveResult>('PUT', base, { files: proposal.files }, 30000);
      onApplied();
      return { text: result.validation && !result.validation.ok
        ? result.validation.unavailable ? 'Applied. Docker is unavailable, so the setup could not be validated.' : 'Applied, but compose validation found errors: ' + result.validation.errors
        : 'Applied. Start the test instance to try it.' };
    } },
  } : null);
}
