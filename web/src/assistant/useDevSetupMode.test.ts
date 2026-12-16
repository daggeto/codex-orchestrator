import { describe, expect, it } from 'vitest';
import { devSetupOffers } from './useDevSetupMode';

describe('Docker setup session entry', () => {
  it.each(['ready', 'running', 'stopped', 'building', 'starting', 'unavailable'])('keeps the existing Docker conversation reachable when %s', state => {
    expect(devSetupOffers('w', state)).toEqual([{ label: 'Docker setup', open: 'dev-setup:w', include: ['workspace'], icon: 'docker' }]);
    expect(devSetupOffers('w', state)[0].prompt).toBeUndefined();
  });
  it('does not offer an entry while initial state is loading', () => {
    expect(devSetupOffers('w', 'loading')).toEqual([]);
  });
  it.each(['missing', 'invalid'])('keeps one setup action when %s', state => {
    const offers = devSetupOffers('w', state);
    expect(offers).toHaveLength(1);
    expect(offers[0]).toMatchObject({ label: 'Set up Docker', open: 'dev-setup:w', include: ['workspace'] });
    expect(offers[0].prompt).toBeTruthy();
  });
  it('keeps one failure action with log context', () => {
    expect(devSetupOffers('w', 'failed')).toEqual([{ label: 'Ask the agent to fix', open: 'dev-setup:w', prompt: 'Read the failed instance log and propose the smallest Docker setup fix.', include: ['workspace', 'log'], icon: 'fix' }]);
  });
});
