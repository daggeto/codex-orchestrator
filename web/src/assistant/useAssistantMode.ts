import { useEffect, useRef } from 'react';
import type { AssistantMode } from './types';
import { useAssistant } from './AssistantProvider';
export function useAssistantMode(mode: AssistantMode | null) {
  const assistant = useAssistant();
  const latest = useRef(mode); latest.current = mode;
  // Refresh callbacks on every render; registration lifetime depends only on the key.
  if (mode) { assistant.registry.current.set(mode.key, mode); assistant.retained.current.set(mode.key, mode); }
  useEffect(() => { if (!latest.current) return; return assistant.register(latest.current); }, [mode?.key]);
  return { open: () => { if (latest.current) assistant.open(latest.current.key); } };
}
