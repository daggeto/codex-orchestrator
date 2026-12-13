import { describe, expect, it } from 'vitest';
import { instanceView } from './WorktreeInstance';
import type { InstanceStatus } from '../types';

const ready: InstanceStatus = {runner: 'docker', state: 'stopped', setup: {state: 'ready', path: '/checkout/.orch/dev/compose.yaml'}, docker: {state: 'available'}};
describe('instance rail state priority', () => {
  it('keeps setup actionable before Docker is installed', () => {
    expect(instanceView({...ready, setup: {...ready.setup!, state: 'missing'}, docker: {state: 'unavailable'}}, {}).state).toBe('missing');
  });
  it('shows Docker recovery for an existing setup', () => {
    expect(instanceView({...ready, docker: {state: 'unavailable'}}, {}).state).toBe('unavailable');
  });
  it.each(['building', 'starting', 'running', 'failed'] as const)('keeps %s visible during setup validation', state => {
    expect(instanceView({...ready, state, setup: {...ready.setup!, state: 'checking'}}, {}).state).toBe(state);
  });
  it('only offers start after validation and Docker discovery', () => {
    expect(instanceView(ready, {}).state).toBe('ready');
    expect(instanceView({...ready, setup: {...ready.setup!, state: 'invalid'}}, {}).state).toBe('invalid');
    expect(instanceView(undefined, {}).state).toBe('loading');
  });
  it('preserves readiness failure context', () => {
    const view = instanceView({...ready, state: 'failed', failure: {kind: 'readiness', message: 'web did not respond on /health', log_tail: 'booting'}}, {});
    expect(view.notice).toContain('/health');
  });
});
