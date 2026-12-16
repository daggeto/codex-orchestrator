import { useResource } from '../useResource';
import type { WorkspaceRecord } from '../types';
import { useGeneralChat } from './useWorkspaceChat';
export function useOrchWorkspace() {
  const resource = useResource<{ workspace: WorkspaceRecord | null; error?: string }>('/api/assistant/orch-workspace', 0);
  return { workspace: resource.data?.workspace, error: resource.data?.error || resource.error, loading: resource.loading };
}
export function OrchGeneralChat() {
  const { workspace } = useOrchWorkspace();
  useGeneralChat(workspace);
  return null;
}
