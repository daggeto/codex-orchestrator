import { post } from './api';
import type { DesignSystemResponse, DesignToken } from './types';

export type DesignSystemMode = 'extract' | 'scratch' | 'update';

export const designSystemPath = (repositoryId: string, workspaceId?: string) =>
  `/repositories/${encodeURIComponent(repositoryId)}/design-system${workspaceId ? `?workspace=${encodeURIComponent(workspaceId)}` : ''}`;

export const designSystemApi = (repositoryId: string, workspaceId?: string | null) =>
  `/api/repositories/${encodeURIComponent(repositoryId)}/design-system${workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : ''}`;

export const designSystemFileUrl = (repositoryId: string, workspaceId: string, path: string) =>
  `/api/repositories/${encodeURIComponent(repositoryId)}/design-system/workspaces/${encodeURIComponent(workspaceId)}/files/${path.split('/').map(encodeURIComponent).join('/')}`;

export const showsDesignSystemAction = (kind: string | undefined, response?: DesignSystemResponse): boolean =>
  (kind === 'worktree' || kind === 'main') && !!response?.available && !!response?.files_available && !!response?.design_system;

const FIRST_LINE: Record<DesignSystemMode, string> = {
  extract: 'Design system from the code (Mode: extract)',
  scratch: 'Design system from scratch (Mode: scratch)',
  update: 'Design system change (Mode: update)',
};

/** Starts a design-system workflow task in a new worktree. The first prompt line is the task title and names the mode. */
export async function startDesignSystemTask(workspaceId: string, mode: DesignSystemMode, request: string) {
  const text = request.trim();
  const first = mode === 'update' && text ? `${FIRST_LINE.update}: ${text.split('\n')[0].slice(0, 60)}` : FIRST_LINE[mode];
  const prompt = text ? `${first}\n\n${text}` : first;
  return post<{ task_id: string }>('/api/tasks', {
    workspace_id: workspaceId, prompt, kind: 'workflow', isolation: 'always',
    settings: { workflow: 'design-system', variables: { create_mr: false } },
    idempotency_key: crypto.randomUUID(),
  });
}

/** The update request that writes guidelines for planned inventory components. */
export function plannedComponentsRequest(names: string[]): string {
  return `Write guidelines for planned components: ${names.join(', ')}\n\n`
    + 'Write a component folder for each from its line in project/inventory.md, following the reference component, '
    + 'and remove those lines from the inventory. Where the app already has the component, document the real one and cite its path.';
}

/** A token value for one theme; single values apply to every theme. */
export function tokenValue(token: DesignToken, theme: string): string {
  const value = token.value;
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object') return value[theme] ?? Object.values(value)[0] ?? '';
  return '';
}

/** Only plain color literals become swatches; anything else renders as text. */
export const isColor = (value: string) => /^(#[0-9a-f]{3,8}|rgba?\([^)]*\)|hsla?\([^)]*\)|oklch\([^)]*\))$/i.test(value.trim());
