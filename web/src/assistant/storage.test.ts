import { describe, expect, it } from 'vitest';
import { prune, reconcile } from './storage';
import type { AssistantSession } from './types';
describe('assistant recovery', () => {
  it('preserves task identity and frozen payload after reload', () => {
    const session = { messages: [{ role: 'user', content: 'Why?' }], cards: [{ id: 'card', kind: 'start-task', status: 'running', idempotencyKey: 'same-key', payload: { prompt: 'same prompt' } }] } as unknown as AssistantSession;
    const recovered = reconcile(session);
    expect(recovered.cards[0].status).toBe('failed');
    expect(recovered.cards[0].idempotencyKey).toBe('same-key');
    expect(recovered.cards[0].payload).toEqual({ prompt: 'same prompt' });
    expect(recovered.error).toContain('reloaded');
  });
  it('keeps only the twenty most recent sessions', () => {
    const sessions = Object.fromEntries(Array.from({ length: 22 }, (_, i) => [`${i}`, { key: `${i}`, updatedAt: i, messages: [] } as unknown as AssistantSession]));
    expect(Object.keys(prune(sessions))).toHaveLength(20);
    expect(prune(sessions)['0']).toBeUndefined();
  });
});
