import { useEffect, useRef } from 'react';
import type { AssistantMode } from './types';
import { useAssistant } from './AssistantProvider';
export function useAssistantMode(mode: AssistantMode | null) {
  const assistant = useAssistant();
  const latest = useRef(mode); latest.current = mode;
  // Refresh callbacks on every render; notify the panel when visible context or offers change.
  if (mode) { assistant.registry.current.set(mode.key, mode); assistant.retained.current.set(mode.key, mode); }
  const registration = JSON.stringify([mode?.origin, mode?.context, mode?.suggestions, mode?.folder, mode?.folderError, mode?.unavailableReason]);
  useEffect(() => { if (!latest.current) return; return assistant.register(latest.current); }, [mode?.key, registration]);
  return { open: () => { if (latest.current) assistant.open(latest.current.key); } };
}
